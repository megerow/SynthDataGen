"""Read a database's *structure* into the schema model, never its rows.

SQL Server / Azure SQL: only catalog views (``sys.*`` and ``INFORMATION_SCHEMA.*``) are queried.
A guard checks every statement before it runs and refuses anything that reads another table.
SQLite: only ``sqlite_master`` and PRAGMAs.

Computed columns are left out (with a warning); identity columns are kept (with a warning, as when
parsing DDL).
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from typing import Any

from synthgen.schema.model import (
    MAX_LENGTH,
    CheckConstraint,
    Column,
    ForeignKey,
    Schema,
    Table,
    UniqueConstraint,
)

_NATIONAL = {"NCHAR", "NVARCHAR"}
_SIZED = {"CHAR", "VARCHAR", "NCHAR", "NVARCHAR", "BINARY", "VARBINARY"}
_PRECISE = {"DECIMAL", "NUMERIC"}

_TABLES = (
    "SELECT s.name, t.name FROM sys.tables t "
    "JOIN sys.schemas s ON s.schema_id = t.schema_id "
    "WHERE t.is_ms_shipped = 0 ORDER BY s.name, t.name")
_COLUMNS = (
    "SELECT s.name, t.name, c.name, ty.name, c.max_length, c.precision, c.scale, "
    "c.is_nullable, c.is_computed, c.is_identity "
    "FROM sys.columns c JOIN sys.tables t ON t.object_id = c.object_id "
    "JOIN sys.schemas s ON s.schema_id = t.schema_id "
    "JOIN sys.types ty ON ty.user_type_id = c.user_type_id "
    "WHERE t.is_ms_shipped = 0 ORDER BY s.name, t.name, c.column_id")
_DEFAULTS = (
    "SELECT s.name, t.name, c.name, d.definition FROM sys.default_constraints d "
    "JOIN sys.columns c ON c.object_id = d.parent_object_id "
    "AND c.column_id = d.parent_column_id "
    "JOIN sys.tables t ON t.object_id = d.parent_object_id "
    "JOIN sys.schemas s ON s.schema_id = t.schema_id")
_KEYS = (
    "SELECT s.name, t.name, i.name, i.is_primary_key, c.name "
    "FROM sys.indexes i JOIN sys.index_columns ic ON ic.object_id = i.object_id "
    "AND ic.index_id = i.index_id "
    "JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id "
    "JOIN sys.tables t ON t.object_id = i.object_id "
    "JOIN sys.schemas s ON s.schema_id = t.schema_id "
    "WHERE (i.is_primary_key = 1 OR i.is_unique_constraint = 1) AND ic.is_included_column = 0 "
    "ORDER BY s.name, t.name, i.name, ic.key_ordinal")
_FKS = (
    "SELECT fk.name, ps.name, pt.name, pc.name, rs.name, rt.name, rc.name "
    "FROM sys.foreign_keys fk "
    "JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id = fk.object_id "
    "JOIN sys.tables pt ON pt.object_id = fk.parent_object_id "
    "JOIN sys.schemas ps ON ps.schema_id = pt.schema_id "
    "JOIN sys.columns pc ON pc.object_id = fkc.parent_object_id "
    "AND pc.column_id = fkc.parent_column_id "
    "JOIN sys.tables rt ON rt.object_id = fk.referenced_object_id "
    "JOIN sys.schemas rs ON rs.schema_id = rt.schema_id "
    "JOIN sys.columns rc ON rc.object_id = fkc.referenced_object_id "
    "AND rc.column_id = fkc.referenced_column_id "
    "ORDER BY fk.name, fkc.constraint_column_id")
_CHECKS = (
    "SELECT s.name, t.name, cc.name, cc.definition FROM sys.check_constraints cc "
    "JOIN sys.tables t ON t.object_id = cc.parent_object_id "
    "JOIN sys.schemas s ON s.schema_id = t.schema_id")

QUERIES = (_TABLES, _COLUMNS, _DEFAULTS, _KEYS, _FKS, _CHECKS)

_SOURCES = re.compile(r"\b(?:FROM|JOIN)\s+([\w.\[\]]+)", re.IGNORECASE)


class IntrospectionError(RuntimeError):
    """The schema could not be read."""


def assert_catalog_query(sql: str) -> None:
    """Refuse any statement that is not a SELECT over catalog views only."""
    text = sql.strip()
    if not text.upper().startswith("SELECT"):
        raise IntrospectionError("only SELECT statements may be run during introspection")
    if ";" in text.rstrip(";"):
        raise IntrospectionError("only a single statement may be run during introspection")
    sources = _SOURCES.findall(text)
    if not sources:
        raise IntrospectionError("introspection query reads no catalog view")
    for source in sources:
        lowered = source.lower().replace("[", "").replace("]", "")
        if not (lowered.startswith("sys.") or lowered.startswith("information_schema.")):
            raise IntrospectionError(
                f"introspection may only read catalog views, not {source!r}")


def _qualified(schema_name: str | None, table_name: str) -> str:
    return table_name if not schema_name or schema_name.lower() == "dbo" \
        else f"{schema_name}.{table_name}"


def introspect_sqlserver(conn: Any) -> Schema:
    """Build the schema model from a SQL Server / Azure SQL connection (catalog views only)."""

    def run(sql: str) -> list[tuple]:
        assert_catalog_query(sql)
        cur = conn.cursor()
        cur.execute(sql)
        return cur.fetchall()

    schema = Schema()
    tables: dict[str, Table] = {}
    for s_name, t_name in run(_TABLES):
        full = _qualified(s_name, t_name)
        tables[full] = Table(name=t_name, schema=None if full == t_name else s_name)

    defaults = {(_qualified(s, t), c.lower()): d for s, t, c, d in run(_DEFAULTS)}
    for s_name, t_name, c_name, type_name, max_len, prec, scale, nullable, computed, ident \
            in run(_COLUMNS):
        full = _qualified(s_name, t_name)
        table = tables.get(full)
        if table is None:
            continue
        if computed:
            schema.warn(f"column {c_name!r} is a computed column; left out, the database "
                        "derives its value", full)
            continue
        if ident:
            schema.warn(f"column {c_name!r} is IDENTITY; explicit key values are supplied "
                        "(loading uses IDENTITY_INSERT)", full)
        base = str(type_name).upper()
        length = None
        if base in _SIZED:
            length = MAX_LENGTH if max_len == -1 else (int(max_len) // 2 if base in _NATIONAL
                                                       else int(max_len))
        table.columns.append(Column(
            name=c_name, data_type=base, nullable=bool(nullable), length=length,
            precision=int(prec) if base in _PRECISE else None,
            scale=int(scale) if base in _PRECISE else None,
            default=defaults.get((full, c_name.lower())), identity=bool(ident)))

    keys: dict[tuple[str, str], tuple[bool, list[str]]] = {}
    for s_name, t_name, key_name, is_pk, c_name in run(_KEYS):
        full = _qualified(s_name, t_name)
        keys.setdefault((full, key_name), (bool(is_pk), []))[1].append(c_name)
    for (full, key_name), (is_pk, columns) in keys.items():
        table = tables.get(full)
        if table is None:
            continue
        if is_pk:
            table.primary_key = tuple(columns)
        else:
            table.uniques.append(UniqueConstraint(key_name, tuple(columns)))
    for table in tables.values():  # primary-key columns are never nullable
        pk = {c.lower() for c in table.primary_key}
        table.columns = [Column(**{**c.__dict__, "nullable": False}) if c.name.lower() in pk
                         else c for c in table.columns]

    fks: dict[tuple[str, str], tuple[str, list[str], list[str]]] = {}
    for fk_name, ps, pt, pc, rs, rt, rc in run(_FKS):
        full = _qualified(ps, pt)
        entry = fks.setdefault((full, fk_name), (_qualified(rs, rt), [], []))
        entry[1].append(pc)
        entry[2].append(rc)
    for (full, fk_name), (ref_table, cols, ref_cols) in fks.items():
        if full in tables:
            tables[full].foreign_keys.append(
                ForeignKey(fk_name, tuple(cols), ref_table, tuple(ref_cols)))

    for s_name, t_name, check_name, definition in run(_CHECKS):
        table = tables.get(_qualified(s_name, t_name))
        if table is not None:
            table.checks.append(CheckConstraint(check_name, _strip_outer(definition)))

    schema.tables = tables
    return schema


def _strip_outer(definition: str) -> str:
    """SQL Server stores CHECK text wrapped in an extra pair of parentheses."""
    text = definition.strip()
    if text.startswith("(") and text.endswith(")"):
        depth = 0
        for i, ch in enumerate(text):
            depth += (ch == "(") - (ch == ")")
            if depth == 0 and i < len(text) - 1:
                return text
        return text[1:-1].strip()
    return text


def introspect_sqlite(path: str) -> Schema:
    """Build the model from a SQLite file (declared types are SQLite's, not T-SQL's)."""
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        schema = Schema()
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
            "ORDER BY name")]
        for name in names:
            table = Table(name=name)
            pk: list[tuple[int, str]] = []
            for _, col, ctype, notnull, default, pk_pos in conn.execute(
                    f'PRAGMA table_info("{name}")'):
                table.columns.append(Column(col, (ctype or "TEXT").upper(),
                                            nullable=not notnull and not pk_pos, default=default))
                if pk_pos:
                    pk.append((pk_pos, col))
            table.primary_key = tuple(c for _, c in sorted(pk))
            fks: dict[int, tuple[str, list[str], list[str]]] = {}
            for fid, _, ref, from_col, to_col, *_ in conn.execute(
                    f'PRAGMA foreign_key_list("{name}")'):
                entry = fks.setdefault(fid, (ref, [], []))
                entry[1].append(from_col)
                entry[2].append(to_col)
            for ref, cols, ref_cols in fks.values():
                table.foreign_keys.append(ForeignKey(None, tuple(cols), ref, tuple(ref_cols)))
            for _, idx_name, unique, origin, _ in conn.execute(f'PRAGMA index_list("{name}")'):
                if unique and origin == "u":
                    cols = tuple(r[2] for r in conn.execute(f'PRAGMA index_info("{idx_name}")'))
                    table.uniques.append(UniqueConstraint(None, cols))
            schema.tables[name] = table
        return schema
    finally:
        conn.close()


Runner = Callable[[str], list[tuple]]
