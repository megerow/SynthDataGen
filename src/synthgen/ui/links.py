"""Keep a child column's setting in step with a declared link.

The engine raises if a column inside a foreign key has any generator other than ``foreign_key``,
and if a column is set to ``foreign_key`` but no key covers it. So when the UI adds a declared
link, the child columns are set to ``foreign_key`` with no nulls; when it removes one, the setting
is deleted so the column falls back to the generator chosen for it automatically.

Both functions are pure: they read the plain config data and the parsed schema, and return config
edit operations (see ``configedit.apply_ops``) for the caller to apply as one edit.
"""

from __future__ import annotations

from typing import Any

from synthgen.schema.model import Schema, Table

FOREIGN_KEY = "foreign_key"


class LinkError(ValueError):
    """The link names a table or column the schema does not have, or does not exist."""


def _table(schema: Schema, name: str) -> Table | None:
    """Find a table by its full name, ignoring case; ``None`` when the schema has none."""
    if name in schema.tables:
        return schema.tables[name]
    return next((t for key, t in schema.tables.items() if key.lower() == name.lower()), None)


def _declared(data: dict[str, Any]) -> list[Any]:
    """A copy of the config's declared links; empty when the setting is missing or malformed."""
    declared = (data.get("schema") or {}).get("declared_fks")
    return list(declared) if isinstance(declared, list) else []


def _columns_of(data: dict[str, Any], table: Table) -> dict[str, Any]:
    """The config's column settings for a table; empty when it has none."""
    tables = data.get("tables")
    entry = tables.get(table.full_name) if isinstance(tables, dict) else None
    columns = entry.get("columns") if isinstance(entry, dict) else None
    return columns if isinstance(columns, dict) else {}


def _key_for(columns: dict[str, Any], name: str) -> str | None:
    """The spelling of the column's key in the config, whatever its case."""
    return next((k for k in columns if isinstance(k, str) and k.lower() == name.lower()), None)


def _is_foreign_key(setting: Any) -> bool:
    """Whether a column setting uses the ``foreign_key`` generator."""
    return isinstance(setting, dict) and setting.get("generator") == FOREIGN_KEY


def _fill_empty_sections(data: dict[str, Any], table: Table) -> list[dict[str, Any]]:
    """Operations that turn a section written as an empty ``key:`` into a mapping, so a value can
    be set inside it."""
    ops: list[dict[str, Any]] = []
    path: list[str] = []
    node: Any = data
    for step in ("tables", table.full_name, "columns"):
        if not isinstance(node, dict) or step not in node:
            break
        path.append(step)
        node = node[step]
        if node is None:
            ops.append({"op": "set", "path": list(path), "value": {}})
            break
    return ops


def add_link_ops(data: dict[str, Any], schema: Schema,
                 entry: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Operations that add ``entry`` to ``schema.declared_fks`` and set its child columns.

    Args:
        data: The config as plain data.
        schema: The parsed DDL. Other declared links are not needed here.
        entry: The link: ``table``, ``columns`` and ``references`` (``table``, ``columns``).

    Returns:
        ``(ops, changes)``. ``ops`` are config edit operations to apply as one edit. ``changes``
        names each column that was set and the generator it had before (``None`` when it had
        no setting).

    Raises:
        LinkError: If the child table, the parent table or a child column is not in the schema.
    """
    table = _table(schema, str(entry["table"]))
    parent = _table(schema, str(entry["references"]["table"]))
    if table is None:
        raise LinkError(f"unknown table {entry['table']!r}")
    if parent is None:
        raise LinkError(f"unknown parent table {entry['references']['table']!r}")
    try:
        names = [table.column(c).name for c in entry["columns"]]
    except KeyError as exc:
        raise LinkError(str(exc.args[0])) from None

    ops: list[dict[str, Any]] = [
        {"op": "set", "path": ["schema", "declared_fks"], "value": [*_declared(data), entry]}]
    changes: list[dict[str, Any]] = []
    existing = _columns_of(data, table)
    # a table that points at itself needs rows with no parent, so it keeps the engine's null rate
    value: dict[str, Any] = {"generator": FOREIGN_KEY}
    if table is not parent:
        value["null_rate"] = 0
    column_ops: list[dict[str, Any]] = []
    for name in names:
        key = _key_for(existing, name)
        current = existing.get(key) if key is not None else None
        if _is_foreign_key(current):
            continue                       # keep its distribution, match and the like
        column_ops.append({"op": "set", "path": ["tables", table.full_name, "columns", key or name],
                           "value": dict(value)})
        changes.append({"table": table.full_name, "column": name,
                        "before": current.get("generator") if isinstance(current, dict) else None})
    if column_ops:
        ops.extend(_fill_empty_sections(data, table))
        ops.extend(column_ops)
    return ops, changes


def remove_link_ops(data: dict[str, Any], schema: Schema, index: int) -> list[dict[str, Any]]:
    """Operations that remove declared link number ``index`` and clear its child columns.

    Args:
        data: The config as plain data.
        schema: The parsed DDL **with every other declared link applied**, so a column that
            another key still covers is left alone.
        index: Position of the link in ``schema.declared_fks``, counting from 0.

    Returns:
        Config edit operations to apply as one edit.

    Raises:
        LinkError: If there is no declared link at ``index``.
    """
    declared = _declared(data)
    if not 0 <= index < len(declared):
        raise LinkError(f"there is no declared link number {index + 1}")
    gone = declared.pop(index)
    ops: list[dict[str, Any]] = (
        [{"op": "set", "path": ["schema", "declared_fks"], "value": declared}] if declared
        else [{"op": "delete", "path": ["schema", "declared_fks"]}])

    table = _table(schema, str(gone.get("table"))) if isinstance(gone, dict) else None
    if table is None:
        return ops
    covered = {c.lower() for fk in table.foreign_keys if fk.ref_table in schema.tables
               for c in fk.columns}
    existing = _columns_of(data, table)
    for name in gone.get("columns") or []:
        key = _key_for(existing, str(name))
        if key is not None and _is_foreign_key(existing[key]) and str(name).lower() not in covered:
            ops.append({"op": "delete", "path": ["tables", table.full_name, "columns", key]})
    return ops
