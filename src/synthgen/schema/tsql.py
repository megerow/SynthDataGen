"""Write the dialect-neutral schema model back out as T-SQL DDL.

Used to turn an introspected schema into a DDL file a config can point at. Constraint names are
kept where the model has them; the primary key is emitted unnamed (the model does not record
its name). Non-default schemas get a ``CREATE SCHEMA`` batch.
"""

from __future__ import annotations

from synthgen.planner import PlanError, plan_order
from synthgen.schema.model import MAX_LENGTH, Column, Schema, Table

_LENGTH_TYPES = {"CHAR", "VARCHAR", "NCHAR", "NVARCHAR", "BINARY", "VARBINARY"}
_PRECISION_TYPES = {"DECIMAL", "NUMERIC"}


def _q(name: str) -> str:
    return "[" + name.replace("]", "]]") + "]"


def _qualified(table: Table) -> str:
    return f"{_q(table.schema)}.{_q(table.name)}" if table.schema else _q(table.name)


def type_sql(column: Column) -> str:
    base = column.data_type
    if base in _LENGTH_TYPES and column.length is not None:
        size = "MAX" if column.length == MAX_LENGTH else str(column.length)
        return f"{base}({size})"
    if base in _PRECISION_TYPES and column.precision is not None:
        return f"{base}({column.precision}, {column.scale or 0})"
    return base


def _column_sql(column: Column) -> str:
    parts = [_q(column.name), type_sql(column)]
    if column.identity:
        parts.append("IDENTITY(1,1)")
    parts.append("NOT NULL" if not column.nullable else "NULL")
    if column.default is not None:
        parts.append(f"DEFAULT {column.default}")
    return " ".join(parts)


def _table_sql(table: Table) -> str:
    lines = [_column_sql(c) for c in table.columns]
    if table.primary_key:
        lines.append("PRIMARY KEY (" + ", ".join(_q(c) for c in table.primary_key) + ")")
    for unique in table.uniques:
        if unique.ignore_nulls:
            continue          # a filtered unique index, not an inline constraint
        name = f"CONSTRAINT {_q(unique.name)} " if unique.name else ""
        lines.append(f"{name}UNIQUE (" + ", ".join(_q(c) for c in unique.columns) + ")")
    for fk in table.foreign_keys:
        if fk.declared:
            continue          # steers generation only; not part of the real DDL
        name = f"CONSTRAINT {_q(fk.name)} " if fk.name else ""
        ref_table = ".".join(_q(p) for p in fk.ref_table.split("."))
        lines.append(f"{name}FOREIGN KEY (" + ", ".join(_q(c) for c in fk.columns) + ") "
                     f"REFERENCES {ref_table} (" + ", ".join(_q(c) for c in fk.ref_columns) + ")")
    for check in table.checks:
        name = f"CONSTRAINT {_q(check.name)} " if check.name else ""
        lines.append(f"{name}CHECK ({check.expression})")
    body = ",\n    ".join(lines)
    return f"CREATE TABLE {_qualified(table)} (\n    {body}\n);"


def emit_tsql(schema: Schema) -> str:
    """T-SQL DDL for every table, parents first where an order exists."""
    try:
        order = [p.table for p in plan_order(schema)]
    except PlanError:
        order = list(schema.tables)
    blocks: list[str] = []
    schemas = sorted({t.schema for t in schema.tables.values() if t.schema})
    for name in schemas:
        blocks.append(f"CREATE SCHEMA {_q(name)};\nGO")
    blocks.extend(_table_sql(schema.tables[name]) for name in order)
    return "\n\n".join(blocks) + "\n"
