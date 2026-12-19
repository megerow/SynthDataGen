"""Find the parent row a child row points at, through a named foreign key.

Used while generating (the engine tells it about each accepted row, so self-referencing keys can
find their parents) and by the validators on the finished dataset.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from synthgen.schema.model import ForeignKey, Schema


class ParentLookup:
    def __init__(self, schema: Schema, tables: Mapping[str, Any]):
        self.schema = schema
        self.tables = tables  # table name -> object with a ``rows`` list
        self._index: dict[tuple[str, tuple[str, ...]], dict[tuple, dict[str, Any]]] = {}

    def _canonical(self, table_name: str, columns: tuple[str, ...]) -> tuple[str, ...]:
        table = self.schema.tables[table_name]
        return tuple(table.column(c).name for c in columns)

    def _index_for(self, ref_table: str, ref_columns: tuple[str, ...]
                   ) -> dict[tuple, dict[str, Any]]:
        cols = self._canonical(ref_table, ref_columns)
        key = (ref_table, cols)
        if key not in self._index:
            data = self.tables.get(ref_table)
            rows = data.rows if data is not None else []
            self._index[key] = {tuple(r[c] for c in cols): r for r in rows}
        return self._index[key]

    def note_row(self, table_name: str, row: dict[str, Any]) -> None:
        """Make a newly accepted row findable (needed for self-referencing keys)."""
        for (ref_table, cols), index in self._index.items():
            if ref_table == table_name:
                index[tuple(row[c] for c in cols)] = row

    def find(self, child_table: str, fk: ForeignKey, row: Mapping[str, Any]
             ) -> dict[str, Any] | None:
        """The parent row for ``row`` under ``fk``, or None if the key is NULL or has no match."""
        child_cols = self._canonical(child_table, fk.columns)
        key = tuple(row.get(c) for c in child_cols)
        if any(v is None for v in key):
            return None
        return self._index_for(fk.ref_table, fk.ref_columns).get(key)
