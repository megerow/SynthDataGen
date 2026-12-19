"""A fake SQL Server connection whose catalog views are built from a schema model.

Only answers the exact introspection queries, and records every statement it was asked to run.
Anything else raises, which is how the tests prove introspection reads nothing but the catalog.
"""

from synthgen.schema import introspect as intro
from synthgen.schema.model import MAX_LENGTH, Schema

_NATIONAL = {"NCHAR", "NVARCHAR"}
_SIZED = {"CHAR", "VARCHAR", "NCHAR", "NVARCHAR", "BINARY", "VARBINARY"}


def _s(table):
    return table.schema or "dbo"


def catalog_rows(schema: Schema, extra_columns=(), identity=()):
    """The rows each introspection query would return for ``schema``."""
    tables, columns, defaults, keys, fks, checks = [], [], [], [], [], []
    for t in schema.tables.values():
        tables.append((_s(t), t.name))
        for c in t.columns:
            if c.data_type in _SIZED and c.length is not None:
                size = -1 if c.length == MAX_LENGTH else (
                    c.length * 2 if c.data_type in _NATIONAL else c.length)
            else:
                size = 0
            columns.append((_s(t), t.name, c.name, c.data_type.lower(), size, c.precision or 0,
                            c.scale or 0, 1 if c.nullable else 0, 0,
                            1 if (t.name, c.name) in identity else 0))
            if c.default is not None:
                defaults.append((_s(t), t.name, c.name, c.default))
        for name, is_computed in extra_columns:
            columns.append((_s(t), t.name, name, "int", 0, 0, 0, 1, 1 if is_computed else 0, 0))
        for col in t.primary_key:
            keys.append((_s(t), t.name, f"PK_{t.name}", 1, col))
        for u in t.uniques:
            for col in u.columns:
                keys.append((_s(t), t.name, u.name or f"UQ_{t.name}", 0, col))
        for fk in t.foreign_keys:
            ref = schema.tables[fk.ref_table]
            for child, parent in zip(fk.columns, fk.ref_columns, strict=True):
                fks.append((fk.name, _s(t), t.name, child, _s(ref), ref.name, parent))
        for i, check in enumerate(t.checks):
            checks.append((_s(t), t.name, check.name or f"CK_{t.name}_{i}",
                           f"({check.expression})"))
    return {intro._TABLES: tables, intro._COLUMNS: columns, intro._DEFAULTS: defaults,
            intro._KEYS: keys, intro._FKS: fks, intro._CHECKS: checks}


class CatalogConnection:
    def __init__(self, schema: Schema, **kwargs):
        self.answers = catalog_rows(schema, **kwargs)
        self.statements: list[str] = []
        self.closed = False

    def cursor(self):
        return _Cursor(self)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        self.closed = True


class _Cursor:
    def __init__(self, conn):
        self.conn = conn
        self._rows = []

    def execute(self, sql, params=()):
        self.conn.statements.append(sql)
        if sql not in self.conn.answers:
            raise RuntimeError("this fake only answers the introspection queries")
        self._rows = self.conn.answers[sql]

    def fetchall(self):
        return list(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None
