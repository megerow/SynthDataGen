"""Emit SQLite DDL from the dialect-neutral schema model.

SQLite has few real types, so SQL Server types collapse onto its type affinities:

* integers and BIT            -> INTEGER
* DECIMAL/NUMERIC/MONEY       -> NUMERIC (SQLite may store these as binary floating point;
                                 exports are produced by the engine, not read back from SQLite)
* FLOAT/REAL                  -> REAL
* character types, XML, GUID  -> TEXT
* date/time types             -> TEXT (ISO 8601 strings)
* binary types                -> BLOB

SQLite has no schemas, so ``billing.invoices`` becomes ``billing__invoices``. Length limits,
CHECK constraints, and foreign keys are preserved where SQLite can express them; foreign keys
are only enforced when the loader runs ``PRAGMA foreign_keys=ON``.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field

import sqlglot
from sqlglot.errors import SqlglotError

from synthgen.planner import PlanError, plan_order
from synthgen.schema.model import Column, Schema, Table

_AFFINITY = {
    "INT": "INTEGER", "BIGINT": "INTEGER", "SMALLINT": "INTEGER", "TINYINT": "INTEGER",
    "BIT": "INTEGER", "BOOLEAN": "INTEGER",
    "DECIMAL": "NUMERIC", "NUMERIC": "NUMERIC", "MONEY": "NUMERIC", "SMALLMONEY": "NUMERIC",
    "FLOAT": "REAL", "DOUBLE": "REAL", "REAL": "REAL",
    "CHAR": "TEXT", "VARCHAR": "TEXT", "NCHAR": "TEXT", "NVARCHAR": "TEXT", "TEXT": "TEXT",
    "NTEXT": "TEXT", "XML": "TEXT", "UNIQUEIDENTIFIER": "TEXT", "UUID": "TEXT",
    "DATE": "TEXT", "TIME": "TEXT", "DATETIME": "TEXT", "DATETIME2": "TEXT",
    "SMALLDATETIME": "TEXT", "DATETIMEOFFSET": "TEXT", "TIMESTAMP": "TEXT",
    "TIMESTAMPTZ": "TEXT",
    "BINARY": "BLOB", "VARBINARY": "BLOB", "IMAGE": "BLOB", "BLOB": "BLOB",
}


@dataclass
class SqliteDdl:
    sql: str
    warnings: list[str] = field(default_factory=list)


def sqlite_type(column: Column) -> str | None:
    """SQLite type for a column, or None when the source type is not recognized."""
    return _AFFINITY.get(column.data_type)


def sqlite_table_name(table: Table) -> str:
    return table.full_name.replace(".", "__")


def emit_sqlite(schema: Schema) -> SqliteDdl:
    warnings: list[str] = []
    try:
        order = [p.table for p in plan_order(schema)]
    except PlanError:
        order = list(schema.tables)  # SQLite accepts forward references; order is cosmetic
    statements = [_create_table(schema.tables[name], warnings) for name in order]
    return SqliteDdl("\n\n".join(statements) + "\n", warnings)


def _create_table(table: Table, warnings: list[str]) -> str:
    lines: list[str] = []
    for col in table.columns:
        lines.append(_column_sql(table, col, warnings))
    if table.primary_key:
        lines.append(f"PRIMARY KEY ({_cols(table.primary_key)})")
    for unique in table.uniques:
        lines.append(_named(unique.name) + f"UNIQUE ({_cols(unique.columns)})")
    for fk in table.foreign_keys:
        if fk.declared:
            continue          # steers generation only; not part of the real DDL
        ref = _ident(fk.ref_table.replace(".", "__"))
        ref_cols = f" ({_cols(fk.ref_columns)})" if fk.ref_columns else ""
        lines.append(
            _named(fk.name) + f"FOREIGN KEY ({_cols(fk.columns)}) REFERENCES {ref}{ref_cols}"
        )
    for check in table.checks:
        expr = _transpile(check.expression, f"check {check.name or ''}".strip(), table, warnings)
        if expr is not None:
            lines.append(_named(check.name) + f"CHECK ({expr})")
    body = ",\n    ".join(lines)
    return f"CREATE TABLE {_ident(sqlite_table_name(table))} (\n    {body}\n);"


def _column_sql(table: Table, col: Column, warnings: list[str]) -> str:
    affinity = sqlite_type(col)
    if affinity is None:
        warnings.append(
            f"[{table.full_name}] column {col.name!r} has unmapped type {col.data_type}; "
            "using TEXT"
        )
        affinity = "TEXT"
    parts = [_ident(col.name), affinity]
    if not col.nullable:
        parts.append("NOT NULL")
    if col.default is not None:
        default = _transpile(col.default, f"default of {col.name}", table, warnings,
                             standalone=True)
        if default is not None:
            parts.append(f"DEFAULT ({default})")
    return " ".join(parts)


_N_LITERAL = re.compile(r"(?<![\w'])N'", re.IGNORECASE)          # N'text' is T-SQL only
_UTC_NOW = re.compile(r"\b(SYSUTCDATETIME|SYSDATETIME|SYSDATETIMEOFFSET|GETUTCDATE)\s*\(\s*\)",
                      re.IGNORECASE)


def _sqlite_accepts(expression: str) -> bool:
    """Does SQLite itself parse and evaluate this expression? (A default it rejects would stop
    the whole table from being created.)"""
    try:
        with sqlite3.connect(":memory:") as probe:
            probe.execute(f"SELECT {expression}")
    except sqlite3.Error:
        return False
    return True


def _transpile(expression: str, what: str, table: Table, warnings: list[str], *,
               standalone: bool = False) -> str | None:
    """Convert a T-SQL expression to SQLite, or drop it with a warning if that fails.

    Defaults only apply to columns left out of an INSERT, and the loader always supplies every
    value, so dropping one never changes the data.
    """
    try:
        text = _UTC_NOW.sub("CURRENT_TIMESTAMP", _N_LITERAL.sub("'", expression))
        converted = sqlglot.transpile(text, read="tsql", write="sqlite")[0]
    except (SqlglotError, IndexError):
        converted = None
    # Only a default (a constant expression) can be checked by itself; a CHECK names columns.
    if converted is None or (standalone and not _sqlite_accepts(converted)):
        warnings.append(f"[{table.full_name}] {what} could not be converted to SQLite; dropped")
        return None
    return converted


def _named(name: str | None) -> str:
    return f"CONSTRAINT {_ident(name)} " if name else ""


def _cols(names: tuple[str, ...]) -> str:
    return ", ".join(_ident(n) for n in names)


def _ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'
