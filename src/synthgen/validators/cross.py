"""Cross-table validator: re-derives aggregates and re-checks date offsets on the finished data.

(Cross-table rules and ``match`` conditions are checked by the rule validator.) Nothing here
trusts the generation step: every aggregate is recomputed from the child rows, and every offset
date is compared with its source.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from synthgen.aggregates import (
    AggregateError,
    collect_aggregates,
    compute_aggregate,
    empty_value,
)
from synthgen.engine import Dataset
from synthgen.parents import ParentLookup
from synthgen.validators.base import Collector, Finding

NAME = "cross-table"


def validate_cross_table(dataset: Dataset) -> list[Finding]:
    found = Collector(NAME)
    _check_aggregates(dataset, found)
    _check_date_offsets(dataset, found)
    return found.findings()


def _check_aggregates(dataset: Dataset, found: Collector) -> None:
    config = dataset.config
    try:
        specs = collect_aggregates(config)
    except AggregateError as exc:
        found.add("error", str(exc))
        return
    schema = config.schema
    for spec in specs:
        parent = schema.tables[spec.table]
        column = parent.column(spec.column)
        key_cols = [parent.column(c).name for c in spec.fk.ref_columns]
        expected = compute_aggregate(spec, config, dataset.tables)
        empty = empty_value(spec, column)
        label = f"{spec.function}({spec.expression or '*'}) over {spec.child_table}"
        for i, row in enumerate(dataset.tables[spec.table].rows, start=1):
            want = expected.get(tuple(row[c] for c in key_cols), empty)
            if row[column.name] != want:
                found.add("error", f"does not equal {label} (expected {want}, found "
                          f"{row[column.name]})", spec.table, column.name, i)


def _check_date_offsets(dataset: Dataset, found: Collector) -> None:
    config = dataset.config
    schema = config.schema
    parents = ParentLookup(schema, dataset.tables)
    for table_name, columns in config.tables.items():
        table = schema.tables[table_name]
        by_name = {fk.name: fk for fk in table.foreign_keys if fk.name}
        for column_name, gen in columns.items():
            if gen["generator"] != "date_offset":
                continue
            column = table.column(column_name)
            low, high = gen.get("min_days", 0), gen.get("max_days", 365)
            limit = dt.date.fromisoformat(gen["not_after"]) if gen.get("not_after") else None
            source = gen["from"]
            fk = None
            if "." in source:
                alias, source_column = source.split(".", 1)
                fk = by_name[gen["via"][alias]]
                source_name = schema.tables[fk.ref_table].column(source_column).name
            else:
                source_name = table.column(source).name
            for i, row in enumerate(dataset.tables[table_name].rows, start=1):
                value = row[column.name]
                if fk is not None:
                    parent = parents.find(table_name, fk, row)
                    base = parent[source_name] if parent is not None else None
                else:
                    base = row[source_name]
                problem = _offset_problem(value, base, low, high, limit)
                if problem:
                    found.add("error", f"{problem} (date_offset from {source})",
                              table_name, column.name, i)


def _as_date(value: Any) -> dt.date:
    return value.date() if isinstance(value, dt.datetime) else value


def _offset_problem(value: Any, base: Any, low: int, high: int,
                    limit: dt.date | None) -> str | None:
    if value is None:
        return None  # NULL by null_rate, or no valid date existed; both are allowed
    if base is None:
        return "has a date but its source is NULL"
    days = (_as_date(value) - _as_date(base)).days
    if not low <= days <= high:
        return f"is {days} days from its source, outside {low}..{high}"
    if limit is not None and _as_date(value) > limit:
        return f"is after the limit {limit}"
    return None
