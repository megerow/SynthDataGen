"""Order of operations for writing a dataset anywhere (SQL script, SQLite, SQL Server).

Tables are inserted parents-first. Cross-table foreign keys named in ``schema.break_fks`` are
inserted as NULL and filled in by UPDATE statements at the end (keyed by primary key), so a
cycle between tables loads without violating constraints. Self-referencing keys need no second
pass: the engine only points them at earlier rows, and rows are inserted in order.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from synthgen.engine import Dataset

DEFAULT_BATCH = 500


class LoadPlanError(ValueError):
    """The dataset cannot be loaded as planned (for example a deferred key with no primary key)."""


@dataclass(frozen=True)
class InsertStep:
    table: str
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]  # values in column order; deferred keys are None


@dataclass(frozen=True)
class UpdateStep:
    table: str
    key_columns: tuple[str, ...]
    set_columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]  # (*key values, *new values)


def _deferred_columns(dataset: Dataset, table_name: str) -> list[str]:
    schema = dataset.config.schema
    table = schema.tables[table_name]
    plan = next(p for p in dataset.plan if p.table == table_name)
    columns: list[str] = []
    for fk in plan.deferred:
        if fk.ref_table == table_name:
            continue  # self-reference: loaded in row order
        columns.extend(table.column(c).name for c in fk.columns)
    return columns


def plan_load(dataset: Dataset, batch_size: int = DEFAULT_BATCH,
              skip: frozenset[str] = frozenset()) -> Iterator[InsertStep | UpdateStep]:
    """Yield insert batches in dependency order, then the updates for deferred keys.
    Tables in ``skip`` are left out."""
    schema = dataset.config.schema
    updates: list[UpdateStep] = []

    for table_plan in dataset.plan:
        name = table_plan.table
        if name in skip:
            continue
        table = schema.tables[name]
        data = dataset.tables[name]
        columns = tuple(data.columns)
        deferred = _deferred_columns(dataset, name)
        deferred_set = set(deferred)

        for start in range(0, len(data.rows), batch_size):
            chunk = data.rows[start:start + batch_size]
            yield InsertStep(name, columns, tuple(
                tuple(None if c in deferred_set else row[c] for c in columns) for row in chunk
            ))

        if deferred:
            if not table.primary_key:
                raise LoadPlanError(
                    f"{name} has deferred foreign-key columns but no primary key to update by"
                )
            key = tuple(table.column(c).name for c in table.primary_key)
            changed = [
                tuple(row[c] for c in key) + tuple(row[c] for c in deferred)
                for row in data.rows if any(row[c] is not None for c in deferred)
            ]
            for start in range(0, len(changed), batch_size):
                updates.append(UpdateStep(name, key, tuple(deferred),
                                          tuple(changed[start:start + batch_size])))
    yield from updates


def count_rows(steps: Sequence[InsertStep | UpdateStep]) -> int:
    return sum(len(s.rows) for s in steps if isinstance(s, InsertStep))
