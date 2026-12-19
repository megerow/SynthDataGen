"""SQL Server / Azure SQL loader.

Safety, in the order it is applied:

1. The server must be on the locked allowlist (exact names; the default list is empty).
2. The connection string always requires encryption and a valid certificate, and nothing can
   override that. After connecting, the session is checked to really be encrypted.
3. Authentication is a Microsoft Entra ID access token. No password, no stored token.
4. The target is inspected before anything is written. If tables this dataset defines already
   exist, the load is refused. ``replace`` is only honored for tables that carry the
   ``synthgen.created`` extended property (i.e. this tool created them); any other existing
   table, or any outside table that references one of ours, stops the load.
5. Everything runs in one transaction and is rolled back on any failure.

Tested here with a fake DB-API connection only; it has not been run against a real server.
"""

from __future__ import annotations

import hashlib
import re
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from synthgen.engine import Dataset
from synthgen.loaders.auth import (
    SQL_COPT_SS_ACCESS_TOKEN,
    AuthError,
    SqlLogin,
    WindowsLogin,
    token_struct,
)
from synthgen.loaders.base import Loader, LoadError, LoadResult
from synthgen.loadplan import InsertStep, plan_load
from synthgen.safety import SafetySettings, certificate_unverified, host_allowed, normalize_host
from synthgen.schema.azure import check_azure_sql_database, is_azure_sql_database_host
from synthgen.schema.ddl_parser import (
    classify_statement,
    statement_table,
    statements_of,
    strip_comments,
)
from synthgen.schema.model import Table
from synthgen.tableset import (
    EmptyPlan,
    TableSetError,
    build_empty_plan,
    require_empty_allowed,
    resolve_skip,
)

DRIVER = "ODBC Driver 18 for SQL Server"
FALLBACK_DRIVER = "ODBC Driver 17 for SQL Server"
CERTIFICATE_NOTE = ("note: the certificate of {host} is not verified (the server is on the locked "
                    "list of servers with an unverified certificate). The connection is still "
                    "encrypted.")
CREATED_PROPERTY = "synthgen.created"
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.\-]+$")


@dataclass(frozen=True)
class SqlServerTarget:
    server: str
    database: str
    port: int = 1433

    def __post_init__(self) -> None:
        host = normalize_host(self.server)
        if not host or not _SAFE_NAME.match(host):
            raise LoadError("server name must be a plain host name (letters, digits, '.', '-')")
        if not self.database or not _SAFE_NAME.match(self.database):
            raise LoadError("database name may only contain letters, digits, '_', '.', '-'")

    @property
    def host(self) -> str:
        return normalize_host(self.server)


def _odbc_value(value: str) -> str:
    """An ODBC attribute value in braces, so ';' and '=' are literal; '}' is doubled."""
    if any(ch in value for ch in "\r\n\0"):
        raise LoadError("the SQL login contains a character that cannot be used")
    return "{" + value.replace("}", "}}") + "}"


def connection_string(target: SqlServerTarget, login: SqlLogin | None = None, *,
                      windows: bool = False, trust_certificate: bool = False) -> str:
    """Connection string with encryption required. There is intentionally no way to relax it."""
    who = f"UID={_odbc_value(login.uid)};PWD={_odbc_value(login.pwd)};" if login else ""
    if windows:
        who = "Trusted_Connection=yes;"
    trust = "yes" if trust_certificate else "no"   # encryption itself is never optional
    return (f"Driver={{{DRIVER}}};Server=tcp:{target.host},{target.port};"
            f"Database={target.database};{who}Encrypt=yes;TrustServerCertificate={trust};"
            "Connection Timeout=30;")


def _sign_in(target: SqlServerTarget, safety: SafetySettings, credential: Any
             ) -> tuple[str, dict[int, bytes], str]:
    """Connection string, driver attributes and a description of how we sign in.

    A SQL login is only accepted when the locked safety settings allow it.
    """
    trust = certificate_unverified(target.server, safety)
    if isinstance(credential, WindowsLogin):
        if not safety.windows_authentication:
            raise LoadError("Windows sign-in is not enabled. It is switched on only in the "
                            "locked safety settings (windows_authentication: true); ask the "
                            "owner.")
        return (connection_string(target, windows=True, trust_certificate=trust), {},
                "signing in as the logged-on Windows user")
    if isinstance(credential, SqlLogin):
        if not safety.sql_authentication:
            raise LoadError("SQL login is not enabled. It is switched on only in the locked "
                            "safety settings (sql_authentication: true); use Entra ID sign-in "
                            "or ask the owner.")
        return (connection_string(target, credential, trust_certificate=trust), {},
                "a SQL login was supplied")
    try:
        token = token_struct(credential)
    except AuthError as exc:
        raise LoadError(str(exc)) from None
    return (connection_string(target, trust_certificate=trust),
            {SQL_COPT_SS_ACCESS_TOKEN: token}, "an Entra ID token was obtained")


def require_allowed(target: SqlServerTarget, safety: SafetySettings) -> None:
    if not host_allowed(target.server, safety):
        raise LoadError(
            f"server {target.host!r} is not on the allowlist of permitted targets. Loading is "
            "refused. (The allowlist is part of the locked safety settings and lists exact "
            "server names; it is empty by default.)"
        )


def _default_connect(conn_str: str, attrs_before: dict[int, bytes]) -> Any:
    try:
        import pyodbc
    except ImportError:
        raise LoadError("the pyodbc package is not installed (pip install 'synthgen[sqlserver]')"
                        ) from None
    # Prefer Driver 18; Driver 17 also supports required encryption and access tokens, so use it
    # when 18 is not installed rather than failing. Nothing else about the string changes.
    installed = pyodbc.drivers()
    if DRIVER not in installed and FALLBACK_DRIVER in installed:
        conn_str = conn_str.replace(f"Driver={{{DRIVER}}}", f"Driver={{{FALLBACK_DRIVER}}}", 1)
    return pyodbc.connect(conn_str, attrs_before=attrs_before, autocommit=False)


ConnectFn = Callable[[str, dict[int, bytes]], Any]


def open_connection(target: SqlServerTarget, safety: SafetySettings, credential: Any,
                    connect: ConnectFn | None = None) -> Any:
    """Allowlist check, token sign-in, connect, then verify the session is encrypted."""
    require_allowed(target, safety)
    conn_str, attrs, _ = _sign_in(target, safety, credential)
    if certificate_unverified(target.server, safety):
        print(CERTIFICATE_NOTE.format(host=target.host), file=sys.stderr, flush=True)
    try:
        conn = (connect or _default_connect)(conn_str, attrs)
    except LoadError:
        raise
    except Exception as exc:  # noqa: BLE001  (driver errors vary; never echo the token)
        raise LoadError(f"cannot connect to {target.host}: {type(exc).__name__}: "
                        f"{_driver_message(exc, credential)}") from None
    encrypted = _session_encrypted(conn)
    if encrypted is False:
        conn.close()
        raise LoadError("the connection is not encrypted; refusing to continue")
    return conn


def _driver_message(exc: Exception, credential: Any = None) -> str:
    """A short driver message with any SQL login scrubbed out (a driver may echo it back)."""
    text = str(exc).replace("\n", " ")
    if isinstance(credential, SqlLogin):
        for secret in (credential.pwd, credential.uid):
            if secret:
                text = text.replace(secret, "***")
    return text[:200]


def _session_encrypted(conn: Any) -> bool | None:
    """True/False from the server's view of this session; None if it cannot be determined."""
    try:
        cur = conn.cursor()
        cur.execute("SELECT encrypt_option FROM sys.dm_exec_connections WHERE session_id = @@SPID")
        row = cur.fetchone()
    except Exception:  # noqa: BLE001  (needs VIEW DATABASE STATE; absence is not fatal)
        return None
    if not row:
        return None
    return str(row[0]).upper() in {"TRUE", "1"}


# --- inspecting the target -------------------------------------------------


def _schema_of(table: Table) -> str:
    return table.schema or "dbo"


def _q(schema: str, name: str) -> str:
    return f"[{schema}].[{name}]"


def existing_tables(conn: Any) -> set[tuple[str, str]]:
    cur = conn.cursor()
    cur.execute("SELECT TABLE_SCHEMA, TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
                "WHERE TABLE_TYPE = 'BASE TABLE'")
    return {(r[0].lower(), r[1].lower()) for r in cur.fetchall()}


def tool_created_tables(conn: Any) -> set[tuple[str, str]]:
    cur = conn.cursor()
    cur.execute("SELECT OBJECT_SCHEMA_NAME(major_id), OBJECT_NAME(major_id) "
                "FROM sys.extended_properties WHERE class = 1 AND minor_id = 0 AND name = ?",
                (CREATED_PROPERTY,))
    return {(r[0].lower(), r[1].lower()) for r in cur.fetchall() if r[0] and r[1]}


def foreign_keys_on(conn: Any,
                    tables: set[tuple[str, str]]) -> list[tuple[str, str, str, str, str]]:
    """(fk, child schema, child table, parent schema, parent table) for FKs touching ``tables``."""
    cur = conn.cursor()
    cur.execute(
        "SELECT fk.name, OBJECT_SCHEMA_NAME(fk.parent_object_id), "
        "OBJECT_NAME(fk.parent_object_id), "
        "OBJECT_SCHEMA_NAME(fk.referenced_object_id), OBJECT_NAME(fk.referenced_object_id) "
        "FROM sys.foreign_keys fk")
    out = []
    for name, cs, ct, ps, pt in cur.fetchall():
        if (cs.lower(), ct.lower()) in tables or (ps.lower(), pt.lower()) in tables:
            out.append((name, cs, ct, ps, pt))
    return out


def plan_ddl(dataset: Dataset, skip: frozenset[str] = frozenset()) -> tuple[list[str], list[str]]:
    """The DDL statements the loader may run, and a note for each one it skipped.

    Only table, constraint, index, and schema statements run. ``USE``/``SET`` lines and views,
    triggers, procedures, and functions are skipped, as are database and user setup statements
    (CREATE/ALTER DATABASE, CREATE/ALTER USER, ALTER ROLE). Anything else (DROP, TRUNCATE, GRANT,
    data changes, cross-database names, ...) refuses the whole load, as does a table
    this tool could not read, so a script can never change more than the tables it describes.
    Statements about a table in ``skip`` are left out with a note.
    """
    unreadable = [w for w in dataset.warnings if "LEFT OUT" in w]
    if unreadable:
        raise LoadError("the DDL has table(s) this tool could not read, so the schema would be "
                        f"incomplete: {unreadable[0]}")
    run: list[str] = []
    skipped: list[str] = []
    forbidden: list[str] = []
    # tables the settings leave out of the project are not created either
    skip_lower = {s.lower() for s in (*skip, *dataset.config.excluded_tables)}
    for statement in statements_of(dataset.config.ddl_text()):
        kind = classify_statement(statement)
        first = " ".join(strip_comments(statement).split())[:70]
        if kind in {"create_table", "alter_add", "index"} and skip_lower \
                and (statement_table(statement) or "").lower() in skip_lower:
            skipped.append(f"{first} (the table is on the skip list)")
        elif kind in {"create_table", "alter_add", "index", "schema"}:
            run.append(statement)
        elif kind == "forbidden":
            forbidden.append(first)
        elif kind == "setup":
            skipped.append(f"{first} (database and user setup is not run; the data goes into "
                           "the database you chose)")
        elif kind == "programmable":
            skipped.append(f"{first} (views, triggers, procedures, and functions are not created)")
        # "noise" (SET, USE, ...) is dropped without comment
    if forbidden:
        raise LoadError(
            "the DDL has statements the loader will not run: " + "; ".join(forbidden[:5])
            + ". Only CREATE TABLE, ALTER TABLE ... ADD, CREATE INDEX, and CREATE SCHEMA are "
            "run. Nothing was changed.")
    return run, skipped


# --- the loader ------------------------------------------------------------


class SqlServerLoader(Loader):
    def __init__(self, target: SqlServerTarget, safety: SafetySettings, credential: Any, *,
                 replace: bool = False, create_schema: bool = True,
                 skip_tables: Iterable[str] = (), empty_first: bool = False,
                 connect: ConnectFn | None = None):
        self.skip_tables = tuple(skip_tables)
        self.empty_first = empty_first
        self.target = target
        self.safety = safety
        self.credential = credential
        self.replace = replace
        self.create_schema = create_schema
        self._connect = connect

    def _guard(self, dataset: Dataset) -> frozenset[str]:
        """Check the options before connecting; the skip list as schema table names."""
        try:
            skip = resolve_skip(dataset.config.schema, self.skip_tables)
            if self.empty_first:
                require_empty_allowed(self.safety)
        except TableSetError as exc:
            raise LoadError(str(exc)) from None
        if self.empty_first and self.create_schema:
            raise LoadError("emptying tables first is for loading into tables that already "
                            "exist (choose 'the tables already exist'); when this tool creates "
                            "the tables there is nothing to empty. Nothing was changed.")
        return skip

    def plan(self, dataset: Dataset) -> EmptyPlan:
        """What an empty-first load would delete, with the current row counts. Changes nothing."""
        skip = self._guard(dataset)
        where = f"{self.target.host}/{self.target.database}"
        if not self.empty_first or self.create_schema:
            return EmptyPlan(where, skipped=sorted(skip))
        conn = open_connection(self.target, self.safety, self.credential, self._connect)
        try:
            present = existing_tables(conn)
            counts = self._current_rows(conn, dataset, skip, present)
            try:
                plan = build_empty_plan(dataset, skip, self.safety, counts, where)
            except TableSetError as exc:
                raise LoadError(str(exc)) from None
            self._check_outside_references(conn, dataset, {n for n, _ in plan.to_empty})
            return plan
        except LoadError:
            raise
        except Exception as exc:  # noqa: BLE001  (driver errors vary)
            raise LoadError(f"cannot read the target: {type(exc).__name__}: "
                            f"{_driver_message(exc, self.credential)}") from None
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001, S110
                pass

    def load(self, dataset: Dataset) -> LoadResult:
        skip = self._guard(dataset)
        conn = open_connection(self.target, self.safety, self.credential, self._connect)
        try:
            result = self._load(conn, dataset, skip)
            conn.commit()
            return result
        except Exception as exc:
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001, S110  (the connection may already be gone)
                pass
            if isinstance(exc, LoadError):
                raise
            raise LoadError(f"load failed and was rolled back: {type(exc).__name__}: "
                            f"{_driver_message(exc, self.credential)}") from None
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001, S110
                pass

    def _load(self, conn: Any, dataset: Dataset, skip: frozenset[str]) -> LoadResult:
        schema = dataset.config.schema
        loaded = [t for t in schema.tables.values() if t.full_name not in skip]
        compat_warnings: list[str] = []
        ddl_to_run: list[str] = []
        emptied: dict[str, int] = {}
        if self.create_schema:
            ddl_to_run, skipped = plan_ddl(dataset, skip)
            if skipped:
                compat_warnings.append(
                    f"{len(skipped)} DDL statement(s) were not run: " + "; ".join(skipped[:5]))
        if self.create_schema and is_azure_sql_database_host(self.target.host):
            found = check_azure_sql_database(dataset.config.ddl_text())
            errors = [i for i in found if i.severity == "error"]
            if errors:
                raise LoadError(
                    "the DDL has constructs Azure SQL Database does not accept: "
                    + "; ".join(str(i) for i in errors) + ". Nothing was changed.")
            compat_warnings = [str(i) for i in found]
        keys = {t.full_name: (_schema_of(t).lower(), t.name.lower()) for t in loaded}
        ours = set(keys.values())
        present = existing_tables(conn) & ours
        cur = conn.cursor()

        if self.create_schema:
            self._prepare_creation(conn, present, ours)
        elif self.empty_first:
            emptied = self._empty_tables(conn, dataset, skip, present)
        else:
            self._require_empty(conn, loaded, present)

        created: list[str] = []
        if self.create_schema:
            for statement in ddl_to_run:
                cur.execute(statement)
            marker = hashlib.sha256(repr(sorted(keys.values())).encode()).hexdigest()[:16]
            for table in loaded:
                cur.execute(
                    "EXEC sys.sp_addextendedproperty @name = N'synthgen.created', @value = ?, "
                    "@level0type = N'SCHEMA', @level0name = ?, @level1type = N'TABLE', "
                    "@level1name = ?", (marker, _schema_of(table), table.name))
                created.append(table.full_name)

        details: dict[str, Any] = {"server": self.target.host, "database": self.target.database}
        if compat_warnings:
            details["compatibility_warnings"] = compat_warnings
        if skip:
            details["skipped_tables"] = sorted(skip)
        if self.empty_first:
            details["emptied_rows"] = emptied
        result = LoadResult("sqlserver", created_tables=sorted(created), details=details)
        cur.fast_executemany = True
        identity_on: str | None = None  # only one table may have IDENTITY_INSERT ON at a time
        for step in plan_load(dataset, skip=skip):
            table = schema.tables[step.table]
            qualified = _q(_schema_of(table), table.name)
            wanted = qualified if isinstance(step, InsertStep) and table.has_identity else None
            if identity_on != wanted:
                if identity_on is not None:
                    cur.execute(f"SET IDENTITY_INSERT {identity_on} OFF")
                if wanted is not None:
                    cur.execute(f"SET IDENTITY_INSERT {wanted} ON")
                identity_on = wanted
            if isinstance(step, InsertStep):
                cols = ", ".join(f"[{c}]" for c in step.columns)
                marks = ", ".join("?" for _ in step.columns)
                cur.executemany(f"INSERT INTO {qualified} ({cols}) VALUES ({marks})",
                                [tuple(row) for row in step.rows])
                result.rows[step.table] = result.rows.get(step.table, 0) + len(step.rows)
            else:
                sets = ", ".join(f"[{c}] = ?" for c in step.set_columns)
                where = " AND ".join(f"[{c}] = ?" for c in step.key_columns)
                nkey = len(step.key_columns)
                cur.executemany(f"UPDATE {qualified} SET {sets} WHERE {where}",
                                [(*row[nkey:], *row[:nkey]) for row in step.rows])
                result.updates += len(step.rows)

        if identity_on is not None:
            cur.execute(f"SET IDENTITY_INSERT {identity_on} OFF")
        self._verify_counts(conn, dataset, result, skip)
        return result

    # -- target state ---------------------------------------------------

    def _prepare_creation(self, conn: Any, present: set[tuple[str, str]],
                          ours: set[tuple[str, str]]) -> None:
        if not present:
            return
        names = ", ".join(f"{s}.{t}" for s, t in sorted(present))
        if not self.replace:
            raise LoadError(f"the target already has table(s) {names}; refusing to load. "
                            "Use replace to recreate tables this tool created earlier.")
        foreign = present - tool_created_tables(conn)
        if foreign:
            raise LoadError(
                "replace only applies to tables this tool created, but "
                + ", ".join(f"{s}.{t}" for s, t in sorted(foreign))
                + " were not (no synthgen.created marker); nothing was changed"
            )
        constraints = foreign_keys_on(conn, present)
        outside = [c for c in constraints
                   if (c[1].lower(), c[2].lower()) not in present]
        if outside:
            raise LoadError("a table outside this dataset references one being replaced "
                            f"({outside[0][2]} -> {outside[0][4]}); nothing was changed")
        cur = conn.cursor()
        for fk, cs, ct, _, _ in constraints:
            cur.execute(f"ALTER TABLE {_q(cs, ct)} DROP CONSTRAINT [{fk}]")
        for schema_name, table_name in sorted(present):
            cur.execute(f"DROP TABLE {_q(schema_name, table_name)}")

    def _require_empty(self, conn: Any, tables: Any, present: set[tuple[str, str]]) -> None:
        cur = conn.cursor()
        for table in tables:
            key = (_schema_of(table).lower(), table.name.lower())
            if key not in present:
                raise LoadError(f"table {table.full_name} does not exist in the target and "
                                "schema creation is turned off")
            cur.execute(f"SELECT TOP 1 1 FROM {_q(_schema_of(table), table.name)}")
            if cur.fetchone():
                raise LoadError(
                    f"table {table.full_name} is not empty; refusing to load. With an existing "
                    "schema this tool never deletes rows (replace does not apply): empty the "
                    "tables yourself first, or load without 'existing schema' so it can "
                    "recreate tables it made earlier.")

    def _current_rows(self, conn: Any, dataset: Dataset, skip: frozenset[str],
                      present: set[tuple[str, str]]) -> dict[str, int]:
        """Rows each loaded table holds now; every one must already exist."""
        cur = conn.cursor()
        counts: dict[str, int] = {}
        for table in dataset.config.schema.tables.values():
            if table.full_name in skip:
                continue
            if (_schema_of(table).lower(), table.name.lower()) not in present:
                raise LoadError(f"table {table.full_name} does not exist in the target and "
                                "schema creation is turned off")
            cur.execute(f"SELECT COUNT_BIG(*) FROM {_q(_schema_of(table), table.name)}")
            counts[table.full_name] = int(cur.fetchone()[0])
        return counts

    def _check_outside_references(self, conn: Any, dataset: Dataset, emptying: set[str]) -> None:
        """A table that is not being emptied must not hold rows that point at one that is."""
        schema = dataset.config.schema
        keys = {(_schema_of(schema.tables[n]).lower(), schema.tables[n].name.lower())
                for n in emptying}
        cur = conn.cursor()
        for fk, cs, ct, ps, pt in foreign_keys_on(conn, keys):
            child, parent = (cs.lower(), ct.lower()), (ps.lower(), pt.lower())
            if parent not in keys or child in keys:
                continue
            cur.execute(f"SELECT TOP 1 1 FROM {_q(cs, ct)}")
            if cur.fetchone():
                raise LoadError(
                    f"{cs}.{ct} holds rows that refer to {ps}.{pt} (foreign key {fk}), so "
                    f"{ps}.{pt} cannot be emptied without breaking them. Skip {ps}.{pt} "
                    "(and the tables that point to it), or clear the referring table "
                    "yourself. Nothing was changed.")

    def _empty_tables(self, conn: Any, dataset: Dataset, skip: frozenset[str],
                      present: set[tuple[str, str]]) -> dict[str, int]:
        """Delete the rows of the tables about to be filled, children first. Part of the
        load's transaction, so a failed load puts them back."""
        counts = self._current_rows(conn, dataset, skip, present)
        where = f"{self.target.host}/{self.target.database}"
        try:
            plan = build_empty_plan(dataset, skip, self.safety, counts, where)
        except TableSetError as exc:
            raise LoadError(str(exc)) from None
        self._check_outside_references(conn, dataset, {n for n, _ in plan.to_empty})
        schema = dataset.config.schema
        cur = conn.cursor()
        emptied: dict[str, int] = {}
        for name, held in plan.to_empty:
            table = schema.tables[name]
            cur.execute(f"DELETE FROM {_q(_schema_of(table), table.name)}")
            emptied[name] = held
        return emptied

    def _verify_counts(self, conn: Any, dataset: Dataset, result: LoadResult,
                       skip: frozenset[str] = frozenset()) -> None:
        cur = conn.cursor()
        for table in dataset.config.schema.tables.values():
            if table.full_name in skip:
                continue
            expected = dataset.row_counts()[table.full_name]
            if self.empty_first and expected == 0:
                continue                      # a table nothing is loaded into is left alone
            cur.execute(f"SELECT COUNT_BIG(*) FROM {_q(_schema_of(table), table.name)}")
            actual = int(cur.fetchone()[0])
            if actual != expected:
                raise LoadError(f"{table.full_name}: found {actual} rows after loading, "
                                f"expected {expected}")


# --- check-target ----------------------------------------------------------


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str


def check_target(target: SqlServerTarget, safety: SafetySettings, credential: Any, *,
                 needs_create: bool = True, connect: ConnectFn | None = None) -> list[CheckResult]:
    """Verify every prerequisite without writing anything. Stops at the first hard failure."""
    results: list[CheckResult] = []

    if not host_allowed(target.server, safety):
        return [CheckResult("allowlist", False,
                            f"{target.host} is not on the locked allowlist of permitted targets")]
    results.append(CheckResult("allowlist", True, f"{target.host} is permitted"))
    results.append(CheckResult("tls-policy", True,
                               "connections require encryption and a valid certificate"))

    try:
        conn_str, attrs, how = _sign_in(target, safety, credential)
    except LoadError as exc:
        return [*results, CheckResult("sign-in", False, str(exc))]
    results.append(CheckResult("sign-in", True, how))
    if certificate_unverified(target.server, safety):
        results.append(CheckResult("certificate", True,
                                   CERTIFICATE_NOTE.format(host=target.host)))

    try:
        conn = (connect or _default_connect)(conn_str, attrs)
    except LoadError as exc:
        return [*results, CheckResult("connect", False, str(exc))]
    except Exception as exc:  # noqa: BLE001
        return [*results, CheckResult("connect", False,
                                      f"{type(exc).__name__}: {_driver_message(exc, credential)}")]
    try:
        results.append(CheckResult("connect", True, f"connected to {target.database}"))
        enc = _session_encrypted(conn)
        results.append(CheckResult(
            "encrypted-session", enc is not False,
            {True: "the server reports the session is encrypted",
             False: "the session is NOT encrypted",
             None: "could not be verified (needs VIEW DATABASE STATE); TLS was still required"
             }[enc]))
        results.extend(_permission_checks(conn, needs_create))
    finally:
        conn.close()
    return results


def _permission_checks(conn: Any, needs_create: bool) -> list[CheckResult]:
    wanted = [("INSERT", "insert rows"), ("SELECT", "read row counts")]
    if needs_create:
        wanted = [("CREATE TABLE", "create tables"), *wanted, ("ALTER", "alter tables")]
    out: list[CheckResult] = []
    cur = conn.cursor()
    for permission, meaning in wanted:
        try:
            cur.execute("SELECT HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', ?)", (permission,))
            granted = bool(cur.fetchone()[0])
        except Exception as exc:  # noqa: BLE001
            out.append(CheckResult(f"permission:{permission}", False,
                                   f"could not check ({type(exc).__name__})"))
            continue
        out.append(CheckResult(f"permission:{permission}", granted,
                               f"can {meaning}" if granted else f"cannot {meaning}"))
    return out
