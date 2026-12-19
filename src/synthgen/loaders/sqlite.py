"""SQLite loader: a local file (or ``:memory:``), foreign keys enforced, all-or-nothing."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from pathlib import Path

from synthgen.engine import Dataset
from synthgen.loaders.base import Loader, LoadError, LoadResult, to_db_value
from synthgen.loadplan import InsertStep, plan_load
from synthgen.safety import SafetySettings
from synthgen.schema.sqlite import emit_sqlite, sqlite_table_name
from synthgen.tableset import (
    EmptyPlan,
    TableSetError,
    build_empty_plan,
    require_empty_allowed,
    resolve_skip,
    without_skipped,
)


def _ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def check_local_path(path: str) -> None:
    """Refuse anything that could be a network target or a URI."""
    if path == ":memory:":
        return
    lowered = path.lower()
    if lowered.startswith(("\\\\", "//")) or "://" in path or lowered.startswith("file:"):
        raise LoadError("SQLite targets must be a local file path (no network shares or URIs)")


class SqliteLoader(Loader):
    """Load a dataset into a local SQLite file.

    By default the tables are created (``replace`` drops and recreates the ones this dataset
    defines). ``existing_schema`` loads into tables already in the file instead, and
    ``empty_first`` (which needs the locked ``allow_empty_tables`` setting, passed as ``safety``)
    deletes their rows first, in the same transaction. ``skip_tables`` leaves tables out entirely.
    """

    def __init__(self, path: str | Path, *, replace: bool = False,
                 skip_tables: Iterable[str] = (), existing_schema: bool = False,
                 empty_first: bool = False, safety: SafetySettings | None = None):
        self.path = str(path)
        self.replace = replace
        self.skip_tables = tuple(skip_tables)
        self.existing_schema = existing_schema
        self.empty_first = empty_first
        self.safety = safety
        check_local_path(self.path)

    def _guard(self, dataset: Dataset) -> frozenset[str]:
        """Check the options before touching the file; the skip list as schema table names."""
        try:
            skip = resolve_skip(dataset.config.schema, self.skip_tables)
            if self.empty_first:
                if self.safety is None:
                    raise TableSetError("emptying tables needs the locked safety settings")
                require_empty_allowed(self.safety)
        except TableSetError as exc:
            raise LoadError(str(exc)) from None
        if self.existing_schema and self.replace:
            raise LoadError("choose either replace (drop and recreate the tables) or existing "
                            "schema (load into the tables that are there), not both")
        if self.empty_first and not self.existing_schema:
            raise LoadError("emptying tables first is for loading into tables that already "
                            "exist (use existing schema); when this tool creates the tables "
                            "there is nothing to empty. Nothing was changed.")
        return skip

    def _current_rows(self, conn: sqlite3.Connection, dataset: Dataset, skip: frozenset[str],
                      present: set[str]) -> dict[str, int]:
        counts: dict[str, int] = {}
        for table in dataset.config.schema.tables.values():
            if table.full_name in skip:
                continue
            name = sqlite_table_name(table)
            if name not in present:
                raise LoadError(f"table {name} does not exist in {self.path}, and existing "
                                "schema was chosen")
            counts[table.full_name] = conn.execute(
                f"SELECT COUNT(*) FROM {_ident(name)}").fetchone()[0]
        return counts

    def _check_outside_references(self, conn: sqlite3.Connection, dataset: Dataset,
                                  emptying: set[str]) -> None:
        """A table that is not being emptied must not hold rows that point at one that is."""
        schema = dataset.config.schema
        names = {sqlite_table_name(schema.tables[n]) for n in emptying}
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                     "AND name NOT LIKE 'sqlite_%'").fetchall():
            if table in names:
                continue
            refers = {r[2] for r in conn.execute(f"PRAGMA foreign_key_list({_ident(table)})")}
            hit = sorted(refers & names)
            if hit and conn.execute(f"SELECT 1 FROM {_ident(table)} LIMIT 1").fetchone():
                raise LoadError(
                    f"{table} holds rows that refer to {hit[0]}, so {hit[0]} cannot be emptied "
                    f"without breaking them. Skip {hit[0]} (and the tables that point to it), "
                    "or clear the referring table yourself. Nothing was changed.")

    def plan(self, dataset: Dataset) -> EmptyPlan:
        """What an empty-first load would delete, with the current row counts. Changes nothing."""
        skip = self._guard(dataset)
        if not self.empty_first:
            return EmptyPlan(self.path, skipped=sorted(skip))
        if self.path == ":memory:" or not Path(self.path).exists():
            raise LoadError(f"{self.path} does not exist, so there is nothing to empty")
        conn = sqlite3.connect(f"file:{Path(self.path).as_posix()}?mode=ro", uri=True)
        try:
            present = {r[0] for r in conn.execute("SELECT name FROM sqlite_master "
                                                  "WHERE type='table'")}
            counts = self._current_rows(conn, dataset, skip, present)
            try:
                plan = build_empty_plan(dataset, skip, self.safety, counts, self.path)
            except TableSetError as exc:
                raise LoadError(str(exc)) from None
            self._check_outside_references(conn, dataset, {n for n, _ in plan.to_empty})
            return plan
        finally:
            conn.close()

    def load(self, dataset: Dataset) -> LoadResult:
        skip = self._guard(dataset)
        schema = without_skipped(dataset.config.schema, skip)
        ddl = emit_sqlite(schema)
        names = [sqlite_table_name(t) for t in schema.tables.values()]
        in_memory = self.path == ":memory:"
        existed = not in_memory and Path(self.path).exists()
        if self.existing_schema and not existed:
            raise LoadError(f"{self.path} does not exist, and existing schema was chosen")

        if not in_memory:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            present = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            emptied: dict[str, int] = {}
            if self.existing_schema:
                clash: list[str] = []
                counts = self._current_rows(conn, dataset, skip, present)
                if self.empty_first:
                    try:
                        plan = build_empty_plan(dataset, skip, self.safety, counts, self.path)
                    except TableSetError as exc:
                        raise LoadError(str(exc)) from None
                    self._check_outside_references(conn, dataset, {n for n, _ in plan.to_empty})
                else:
                    full = [n for n, held in counts.items() if held]
                    if full:
                        raise LoadError(
                            f"table {', '.join(sorted(full))} is not empty; refusing to load. With "
                            "an existing schema this tool deletes nothing unless you choose "
                            "'empty these tables first'.")
            else:
                clash = sorted(present & set(names))
                if clash and not self.replace:
                    raise LoadError(
                        f"{self.path} already has table(s) {', '.join(clash)}; use replace to "
                        "drop and recreate the tables this dataset defines (other tables are "
                        "untouched)"
                    )
            conn.execute("BEGIN")
            # Parent and child tables are dropped and recreated together, so check foreign keys
            # at commit, not per statement. A table outside this dataset that still references
            # one of ours makes the commit (and so the whole replace) fail.
            conn.execute("PRAGMA defer_foreign_keys=ON")
            for name in clash:  # replace: only tables this dataset would create
                conn.execute(f"DROP TABLE {_ident(name)}")
            if self.empty_first:
                for table_name, held in plan.to_empty:
                    conn.execute(f"DELETE FROM "
                                 f"{_ident(sqlite_table_name(dataset.config.schema.tables[table_name]))}")
                    emptied[table_name] = held
            result = self._load_in_transaction(conn, dataset, ddl.sql, names, skip,
                                               create=not self.existing_schema)
            if skip:
                result.details["skipped_tables"] = sorted(skip)
            if self.empty_first:
                result.details["emptied_rows"] = emptied
            violations = conn.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise LoadError(f"{len(violations)} foreign-key violation(s) after loading")
            conn.execute("COMMIT")
            conn.close()
            return result
        except Exception as exc:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass  # no transaction was open
            conn.close()
            if not in_memory and not existed:
                Path(self.path).unlink(missing_ok=True)
            if isinstance(exc, LoadError):
                raise
            raise LoadError(f"load failed and was rolled back: {exc}") from exc

    def _load_in_transaction(self, conn: sqlite3.Connection, dataset: Dataset, ddl: str,
                             names: list[str], skip: frozenset[str] = frozenset(),
                             create: bool = True) -> LoadResult:
        schema = dataset.config.schema
        if create:
            for statement in _split_statements(ddl):
                conn.execute(statement)
        result = LoadResult("sqlite", created_tables=sorted(names) if create else [],
                            details={"file": Path(self.path).name if self.path != ":memory:"
                                     else ":memory:"})
        for step in plan_load(dataset, skip=skip):
            table = sqlite_table_name(schema.tables[step.table])
            if isinstance(step, InsertStep):
                cols = ", ".join(_ident(c) for c in step.columns)
                marks = ", ".join("?" for _ in step.columns)
                conn.executemany(
                    f"INSERT INTO {_ident(table)} ({cols}) VALUES ({marks})",
                    [tuple(to_db_value(v) for v in row) for row in step.rows])
                result.rows[step.table] = result.rows.get(step.table, 0) + len(step.rows)
            else:
                sets = ", ".join(f"{_ident(c)} = ?" for c in step.set_columns)
                where = " AND ".join(f"{_ident(c)} = ?" for c in step.key_columns)
                nkey = len(step.key_columns)
                conn.executemany(
                    f"UPDATE {_ident(table)} SET {sets} WHERE {where}",
                    [tuple(to_db_value(v) for v in (*row[nkey:], *row[:nkey]))
                     for row in step.rows])
                result.updates += len(step.rows)
        expected = dataset.row_counts()
        for name, count in expected.items():
            if name in skip:
                continue
            if result.rows.get(name, 0) != count:
                raise LoadError(f"{name}: loaded {result.rows.get(name, 0)} of {count} rows")
        return result


def _split_statements(sql: str) -> list[str]:
    return [s.strip() + ";" for s in sql.split(";\n") if s.strip().rstrip(";").strip()]
