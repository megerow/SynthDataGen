"""Integrity validator: row counts, types, NOT NULL, lengths, keys, foreign keys, DDL checks."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from synthgen.config.generators import type_category
from synthgen.constraints import column_problem
from synthgen.engine import Dataset
from synthgen.predicates import PredicateError, compile_predicate
from synthgen.schema.model import Column
from synthgen.validators.base import Collector, Finding

NAME = "integrity"
_INT_LIMITS = {"TINYINT": (0, 255), "SMALLINT": (-32768, 32767),
               "INT": (-2147483648, 2147483647), "BIGINT": (-(2**63), 2**63 - 1)}


def validate_integrity(dataset: Dataset) -> list[Finding]:
    config = dataset.config
    schema = config.schema
    found = Collector(NAME)

    for name, table in schema.tables.items():
        data = dataset.tables.get(name)
        if data is None:
            found.add("error", "table was not generated", name)
            continue
        expected = config.volume_for(name)
        if len(data.rows) != expected:
            found.add("error", f"has {len(data.rows)} rows, expected {expected}", name)

        pk = tuple(table.column(c).name for c in table.primary_key)
        keys: list[tuple[str, ...]] = [pk] if pk else []
        skip_empty: set[tuple[str, ...]] = set()    # filtered unique indexes: NULL rows are outside
        for unique in table.uniques:
            cols = tuple(table.column(c).name for c in unique.columns)
            if cols not in keys:
                keys.append(cols)
                if unique.ignore_nulls:
                    skip_empty.add(cols)
        seen: dict[tuple[str, ...], set[tuple]] = {k: set() for k in keys}

        checks = []
        for check in table.checks:
            try:
                checks.append((check.name or "check", compile_predicate(check.expression,
                                                                          table.column_names)))
            except PredicateError:
                found.add("warning", f"CHECK {check.name or check.expression!r} cannot be "
                          "evaluated by the validator", name)

        for i, row in enumerate(data.rows, start=1):
            for column in table.columns:
                value = row.get(column.name)
                problem = column_problem(column, value) or _type_problem(column, value)
                if problem:
                    found.add("error", problem, name, column.name, i)
            for cols in keys:
                key = tuple(row.get(c) for c in cols)
                if cols in skip_empty and None in key:
                    continue
                if key in seen[cols]:
                    found.add("error", f"duplicate key ({', '.join(cols)})", name, None, i)
                seen[cols].add(key)
            for label, predicate in checks:
                if predicate(row) is False:
                    found.add("error", f"violates CHECK {label}", name, None, i)

        for fk in table.foreign_keys:
            parent = dataset.tables.get(fk.ref_table)
            if parent is None:
                continue
            ptable = schema.tables[fk.ref_table]
            parent_cols = [ptable.column(c).name for c in fk.ref_columns]
            child_cols = [table.column(c).name for c in fk.columns]
            parent_keys = {tuple(r.get(c) for c in parent_cols) for r in parent.rows}
            for i, row in enumerate(data.rows, start=1):
                key = tuple(row.get(c) for c in child_cols)
                if any(v is None for v in key):
                    continue  # SQL: a NULL in a foreign key means "no reference"
                if key not in parent_keys:
                    found.add("error", f"foreign key {fk.name or child_cols} has no matching "
                              f"row in {fk.ref_table}", name, ", ".join(child_cols), i)
    return found.findings()


def _type_problem(column: Column, value: Any) -> str | None:
    if value is None:
        return None
    category = type_category(column.data_type)
    ok = True
    if category == "integer":
        ok = isinstance(value, int) and not isinstance(value, bool)
        if ok:
            low, high = _INT_LIMITS.get(column.data_type, _INT_LIMITS["INT"])
            if not low <= value <= high:
                return f"{column.name} outside the range of {column.data_type}"
    elif category == "decimal":
        ok = isinstance(value, Decimal)
    elif category == "float":
        ok = isinstance(value, int | float | Decimal) and not isinstance(value, bool)
    elif category == "text":
        ok = isinstance(value, str)
    elif category == "date":
        ok = isinstance(value, dt.date) and not isinstance(value, dt.datetime)
    elif category == "datetime":
        ok = isinstance(value, dt.datetime)
    elif category == "bool":
        ok = value in (0, 1, True, False)
    elif category == "binary":
        ok = isinstance(value, bytes)
    if ok:
        return None
    return f"{column.name} holds a {type(value).__name__}, wrong for {column.data_type}"
