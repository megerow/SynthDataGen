"""Foreign keys declared in a project config because the DDL does not state them.

Many real schemas have no FOREIGN KEY constraints: the link exists only in the application.
A declared key is added to the parsed schema as an ordinary :class:`ForeignKey` flagged
``declared=True``, so generation order, the ``foreign_key`` generator, rules and the validators
treat it like a DDL key. It is never written to a CREATE TABLE and never assumed to exist in a
database.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from synthgen.schema.model import ForeignKey, Schema, Table

_NAME_UNSAFE = re.compile(r"[^A-Za-z0-9_]+")


@dataclass(frozen=True)
class DeclaredProblem:
    index: int            # position in schema.declared_fks
    message: str
    severity: str = "error"


def declared_shape_ok(entry: Any) -> bool:
    """Whether a declared-key entry has the shape the loader expects (bad ones are shown by the
    config check, not here)."""
    return (isinstance(entry, dict) and isinstance(entry.get("table"), str)
            and isinstance(entry.get("columns"), list)
            and isinstance(entry.get("references"), dict)
            and isinstance(entry["references"].get("table"), str)
            and isinstance(entry["references"].get("columns"), list)
            and len(entry["columns"]) == len(entry["references"]["columns"])
            and all(isinstance(c, str) for c in entry["columns"] + entry["references"]["columns"]))


def declared_name(table: str, columns: Iterable[str]) -> str:
    """The generated name of a declared key with no name of its own."""
    return "declared_" + _NAME_UNSAFE.sub("_", f"{table}_{'_'.join(columns)}").strip("_")


def _find_table(schema: Schema, name: str) -> Table | None:
    if name in schema.tables:
        return schema.tables[name]
    lowered = name.lower()
    exact = [t for key, t in schema.tables.items() if key.lower() == lowered]
    if len(exact) == 1:
        return exact[0]
    bare = [t for t in schema.tables.values() if t.name.lower() == lowered]
    return bare[0] if len(bare) == 1 else None


def _column_name(table: Table, name: str) -> str | None:
    for col in table.columns:
        if col.name.lower() == name.lower():
            return col.name
    return None


def _is_key(parent: Table, columns: tuple[str, ...]) -> bool:
    wanted = {c.lower() for c in columns}
    keys = [parent.primary_key] + [u.columns for u in parent.uniques if not u.ignore_nulls]
    return any(k and {c.lower() for c in k} == wanted for k in keys)


def apply_declared_fks(schema: Schema, entries: list[dict[str, Any]]) -> list[DeclaredProblem]:
    """Append each valid declared key to its child table; return every problem found.

    An entry with an error is skipped (the config is then rejected by the caller). A warning
    does not stop the entry from being applied, except a duplicate of a key that already exists,
    which is ignored.
    """
    from synthgen.config.generators import type_category  # here: config imports this module

    problems: list[DeclaredProblem] = []
    for i, entry in enumerate(entries):
        def err(message: str, i: int = i) -> None:
            problems.append(DeclaredProblem(i, message))

        def warn(message: str, i: int = i) -> None:
            problems.append(DeclaredProblem(i, message, "warning"))

        child = _find_table(schema, str(entry["table"]))
        parent_ref = entry["references"]
        parent = _find_table(schema, str(parent_ref["table"]))
        if child is None:
            err(f"declared key: unknown table {entry['table']!r}")
        if parent is None:
            err(f"declared key: unknown parent table {parent_ref['table']!r}")
        if child is None or parent is None:
            continue

        child_cols = [_column_name(child, c) for c in entry["columns"]]
        parent_cols = [_column_name(parent, c) for c in parent_ref["columns"]]
        for want, got in zip(entry["columns"], child_cols, strict=True):
            if got is None:
                err(f"declared key: {child.full_name} has no column {want!r}")
        for want, got in zip(parent_ref["columns"], parent_cols, strict=True):
            if got is None:
                err(f"declared key: {parent.full_name} has no column {want!r}")
        if None in child_cols or None in parent_cols:
            continue
        if len(child_cols) != len(parent_cols):
            err(f"declared key on {child.full_name}: {len(child_cols)} column(s) "
                f"reference {len(parent_cols)} column(s) of {parent.full_name}")
            continue
        if len({c.lower() for c in child_cols}) != len(child_cols):
            err(f"declared key on {child.full_name} lists a column twice")
            continue

        columns = tuple(c for c in child_cols if c)
        ref_columns = tuple(c for c in parent_cols if c)
        name = entry.get("name") or declared_name(child.full_name, columns)
        if any(fk.name and fk.name.lower() == name.lower()
               for t in schema.tables.values() for fk in t.foreign_keys):
            err(f"declared key name {name!r} is already used by another foreign key")
            continue
        same = [fk for fk in child.foreign_keys
                if tuple(c.lower() for c in fk.columns) == tuple(c.lower() for c in columns)
                and fk.ref_table == parent.full_name]
        if same:
            warn(f"{child.full_name}({', '.join(columns)}) already has a foreign key to "
                 f"{parent.full_name} in the DDL; the declaration is ignored")
            continue

        for cc, pc in zip(columns, ref_columns, strict=True):
            kind_c = type_category(child.column(cc).data_type)
            kind_p = type_category(parent.column(pc).data_type)
            if kind_c and kind_p and kind_c != kind_p:
                warn(f"{child.full_name}.{cc} ({child.column(cc).data_type}) and "
                     f"{parent.full_name}.{pc} ({parent.column(pc).data_type}) are different "
                     "kinds of type")
        if not _is_key(parent, ref_columns):
            warn(f"{parent.full_name}({', '.join(ref_columns)}) is not a primary key or unique "
                 "constraint: several parent rows may share a value, but every child still "
                 "points at a row that exists")

        child.foreign_keys.append(ForeignKey(name, columns, parent.full_name, ref_columns,
                                             declared=True))
    return problems
