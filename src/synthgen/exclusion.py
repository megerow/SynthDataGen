"""Leave tables and columns out of a project without touching its DDL.

A config can list ``exclude_tables`` and, per table, ``exclude_columns``. This module works out
which of those are allowed, filters the schema, and prunes the settings that refer to what was left
out, so that one definition of "what is in the project" feeds the generator, the checks and every
screen.

The rules are chosen so that the database can always fill in what was left out:

* a table other included tables point to (directly or through others) cannot be left out alone;
* a column cannot be left out if it is part of the primary key, a foreign key (either side), a
  unique constraint, is NOT NULL with no default, is named in a CHECK constraint, is used by a rule,
  or is named by another column's generator setting.

Settings kept for an excluded item stay in the file and are ignored, so including it again loses
nothing.
"""

from __future__ import annotations

import copy
import dataclasses
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from synthgen.schema.model import Schema, Table
from synthgen.tableset import TableSetError, must_also_skip, resolve_tables

NOT_NULL_REASON = "NOT NULL with no default, so the database would refuse the rows"


@dataclass(frozen=True)
class Problem:
    """A setting that cannot be honoured: where it is (a config path) and what is wrong."""
    path: tuple[Any, ...]
    message: str


@dataclass(frozen=True)
class Exclusions:
    """What is left out: schema keys of tables, columns per table, and anything refused."""
    tables: frozenset[str] = frozenset()
    columns: dict[str, frozenset[str]] = field(default_factory=dict)
    problems: tuple[Problem, ...] = ()

    @property
    def any(self) -> bool:
        return bool(self.tables or self.columns)

    def column_names(self) -> list[str]:
        """``Table.Column`` for every excluded column, sorted."""
        return sorted(f"{t}.{c}" for t, cols in self.columns.items() for c in cols)


def _mapping(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _word(name: str) -> re.Pattern[str]:
    """A pattern that finds ``name`` as a whole identifier, ignoring case."""
    return re.compile(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", re.IGNORECASE)


def _strings(value: Any) -> Iterable[str]:
    """Every string inside nested settings."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _fk_columns(schema: Schema, table: Table, included: set[str]) -> dict[str, str]:
    """Columns of ``table`` that a foreign key of an included table uses, on either side."""
    found: dict[str, str] = {}
    for fk in table.foreign_keys:
        for col in fk.columns:
            found.setdefault(col.lower(), "part of a foreign key (the link to another table)")
    for other in schema.tables.values():
        if other.full_name not in included:
            continue
        for fk in other.foreign_keys:
            if fk.ref_table == table.full_name:
                for col in fk.ref_columns:
                    found.setdefault(col.lower(),
                                     f"referenced by a foreign key of {other.full_name}")
    return found


def _setting_uses(data: dict, table: Table, column: str) -> str | None:
    """A reason when another column's generator setting names ``column`` of ``table``."""
    own = column.lower()
    qualified = {f"{table.name}.{column}".lower(), f"{table.full_name}.{column}".lower()}
    for tname, overlay in _mapping(data.get("tables")).items():
        for cname, gen in _mapping(_mapping(overlay).get("columns")).items():
            if tname == table.full_name and cname.lower() == own:
                continue                 # the column's own setting goes away with it
            for text in _strings(gen):
                lowered = text.strip().lower()
                if lowered in qualified or (tname == table.full_name and lowered == own):
                    return f"named by the setting of column {tname}.{cname}"
    return None


def protected_columns(schema: Schema, data: dict, excluded_tables: Iterable[str] = ()
                      ) -> dict[str, dict[str, str]]:
    """Per table key, the columns that may not be left out, each with the reason (plain words).

    ``excluded_tables`` are schema keys already left out: their keys do not protect anything."""
    gone = set(excluded_tables)
    included = {key for key in schema.tables if key not in gone}
    rules = [r for r in data.get("rules", []) if isinstance(r, dict)]
    result: dict[str, dict[str, str]] = {}
    for key, table in schema.tables.items():
        if key in gone:
            continue
        fk_cols = _fk_columns(schema, table, included)
        unique_cols = {c.lower() for u in table.uniques for c in u.columns}
        pk_cols = {c.lower() for c in table.primary_key}
        reasons: dict[str, str] = {}
        for col in table.columns:
            low = col.name.lower()
            pattern = _word(col.name)
            reason = None
            if low in pk_cols:
                reason = "part of the primary key"
            elif low in fk_cols:
                reason = fk_cols[low]
            elif not col.nullable and col.default is None and not col.identity:
                reason = NOT_NULL_REASON
            elif low in unique_cols:
                reason = "part of a unique constraint"
            else:
                rule = next((r for r in rules if r.get("table") == key
                             and pattern.search(repr(r))), None)
                if rule is not None:
                    reason = f"used by the rule {rule.get('name', '(unnamed)')!r}"
                elif any(pattern.search(c.expression) for c in table.checks):
                    reason = "named in a CHECK constraint of the table"
                else:
                    reason = _setting_uses(data, table, col.name)
            if reason:
                reasons[col.name] = reason
        result[key] = reasons
    return result


def _resolve_tables(schema: Schema, names: Iterable[Any]) -> tuple[set[str], list[Problem]]:
    """The table keys named in ``exclude_tables`` that may be left out, and why others may not."""
    problems: list[Problem] = []
    keys: set[str] = set()
    for index, name in enumerate(names):
        try:
            keys |= resolve_tables(schema, [name])
        except TableSetError as exc:
            problems.append(Problem(("exclude_tables", index), str(exc)))
    # A table other included tables point to cannot go alone: drop it from the set and say who.
    while True:
        extra = must_also_skip(schema, frozenset(keys))
        if not extra:
            break
        blocked = {fk.ref_table for key in extra for fk in schema.tables[key].foreign_keys
                   if fk.ref_table in keys}
        if not blocked:
            break
        for key in sorted(blocked):
            who = sorted(k for k in extra if any(fk.ref_table == key
                                                 for fk in schema.tables[k].foreign_keys))
            problems.append(Problem(
                ("exclude_tables",),
                f"{key} cannot be left out while {', '.join(who)} "
                f"point{'s' if len(who) == 1 else ''} to it: leave those out too, or keep {key}"))
        keys -= blocked
    return keys, problems


def resolve(schema: Schema, data: dict) -> Exclusions:
    """What the settings leave out, checked against the full schema (with declared links applied).

    Items that are not allowed are not included in the result; each is listed in ``problems``."""
    names = data.get("exclude_tables")
    tables, problems = _resolve_tables(schema, names if isinstance(names, list) else [])
    protected = protected_columns(schema, data, tables)
    columns: dict[str, frozenset[str]] = {}
    for tname, overlay in _mapping(data.get("tables")).items():
        wanted = _mapping(overlay).get("exclude_columns")
        if not isinstance(wanted, list) or tname not in schema.tables or tname in tables:
            continue
        table = schema.tables[tname]
        kept: set[str] = set()
        for index, cname in enumerate(wanted):
            where = ("tables", tname, "exclude_columns", index)
            try:
                column = table.column(str(cname))
            except KeyError:
                problems.append(Problem(where, f"table {tname!r} has no column {cname!r}"))
                continue
            reason = protected.get(tname, {}).get(column.name)
            if reason:
                problems.append(Problem(
                    where, f"column {tname}.{column.name} cannot be left out: it is {reason}"))
                continue
            kept.add(column.name)
        if kept:
            columns[tname] = frozenset(kept)
    return Exclusions(tables=frozenset(tables), columns=columns, problems=tuple(problems))


def apply(schema: Schema, ex: Exclusions) -> Schema:
    """A copy of ``schema`` without the excluded tables and columns."""
    tables: dict[str, Table] = {}
    for key, table in schema.tables.items():
        if key in ex.tables:
            continue
        gone = {c.lower() for c in ex.columns.get(key, ())}
        if gone:
            table = dataclasses.replace(
                table, columns=[c for c in table.columns if c.name.lower() not in gone])
        tables[key] = table
    return Schema(tables=tables, warnings=list(schema.warnings))


def prune(data: dict, schema: Schema, ex: Exclusions) -> tuple[dict, int]:
    """A copy of the settings without the entries that refer to what was left out, and how many
    entries that was. The file itself is not changed, so including an item again restores them."""
    if not ex.any:
        return data, 0
    out = copy.deepcopy(data)
    dropped = 0

    def table_gone(name: Any) -> bool:
        return name in ex.tables

    def drop_keys(mapping: Any, keys: Iterable[Any]) -> int:
        count = 0
        if isinstance(mapping, dict):
            for key in list(keys):
                if key in mapping:
                    del mapping[key]
                    count += 1
        return count

    dropped += drop_keys(out.get("volumes"), [t for t in _mapping(out.get("volumes"))
                                              if table_gone(t)])
    for tname in list(_mapping(out.get("tables"))):
        overlay = out["tables"][tname]
        if table_gone(tname):
            if overlay:
                dropped += 1
            del out["tables"][tname]
            continue
        gone = {c.lower() for c in ex.columns.get(tname, ())}
        if not gone or not isinstance(overlay, dict):
            continue
        for section in ("columns", "column_docs"):
            dropped += drop_keys(overlay.get(section), [c for c in _mapping(overlay.get(section))
                                                        if c.lower() in gone])
        for row in overlay.get("rows") or []:
            dropped += drop_keys(row, [c for c in _mapping(row) if c.lower() in gone])
    if isinstance(out.get("rules"), list):
        kept = [r for r in out["rules"] if not (isinstance(r, dict) and table_gone(r.get("table")))]
        dropped += len(out["rules"]) - len(kept)
        out["rules"] = kept
    for preset in _mapping(out.get("presets")).values():
        vols = _mapping(_mapping(preset).get("volumes"))
        dropped += drop_keys(vols, [t for t in vols if table_gone(t)])
    declared = _mapping(out.get("schema")).get("declared_fks")
    if isinstance(declared, list):
        def touches(entry: Any) -> bool:
            entry = _mapping(entry)
            return table_gone(entry.get("table")) or table_gone(
                _mapping(entry.get("references")).get("table"))
        kept = [d for d in declared if not touches(d)]
        dropped += len(declared) - len(kept)
        out["schema"]["declared_fks"] = kept
    removed_fk_names = {fk.name for key in ex.tables for fk in schema.tables[key].foreign_keys
                        if fk.name}
    breaks = _mapping(out.get("schema")).get("break_fks")
    if isinstance(breaks, list) and removed_fk_names:
        kept = [b for b in breaks if b not in removed_fk_names]
        dropped += len(breaks) - len(kept)
        out["schema"]["break_fks"] = kept
    skip = _mapping(out.get("load")).get("skip_tables")
    if isinstance(skip, list):
        kept = []
        for name in skip:
            try:
                resolved = resolve_tables(schema, [name])
            except TableSetError:
                kept.append(name)
                continue
            if resolved & ex.tables:
                dropped += 1
            else:
                kept.append(name)
        out["load"]["skip_tables"] = kept
    return out, dropped


def for_screens(schema: Schema, data: dict) -> Schema:
    """The schema as screens should show it: items the settings leave out are removed, and anything
    not allowed is quietly ignored (the config check is what reports it)."""
    return apply(schema, resolve(schema, data))
