"""Edge-case injection: replace a share of values with awkward but valid ones.

Runs after generation. For each eligible cell (never a key column) the injector draws against
``edge_cases.rate``, picks an applicable kind, and applies it only if the row still satisfies
NOT NULL, length, precision, DDL CHECKs, and config rules; otherwise the change is reverted.
So edge cases stress application code (nulls, maximum lengths, Unicode, boundary dates and
numbers) without producing data the database would reject.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from decimal import Decimal
from typing import Any

from synthgen.config import Config
from synthgen.config.generators import type_category
from synthgen.constraints import column_problem
from synthgen.parents import ParentLookup
from synthgen.rules import RuleSet
from synthgen.schema.model import Column, Table
from synthgen.seeding import rng_for

ALL_KINDS = ("null_value", "long_string", "unicode", "boundary_date", "boundary_number")
_NATIONAL_TYPES = {"NCHAR", "NVARCHAR", "NTEXT"}
_MAX_TEXT = 4000
_INT_LIMITS = {"TINYINT": (0, 255), "SMALLINT": (-32768, 32767),
               "INT": (-2147483648, 2147483647), "BIGINT": (-(2**63), 2**63 - 1)}
_UNICODE_SAMPLES = ("Zoë Müller-Åström", "Łukasz Żółć", "李雷 and 韩梅梅", "Ольга Иванова",
                    "naïve café – “quoted” text", "Ünïcödé Tëst Ñame")
_DATE_SAMPLES = (dt.date(1900, 1, 1), dt.date(1999, 12, 31), dt.date(2024, 2, 29),
                 dt.date(2099, 12, 31))

EdgeCaseCounts = dict[tuple[str, str, str], int]


def inject_edge_cases(config: Config, tables: dict[str, Any], rules: RuleSet,
                      parents: ParentLookup | None = None) -> EdgeCaseCounts:
    """Mutate rows in ``tables`` in place; return counts keyed by (table, column, kind)."""
    settings = config.edge_cases
    rate = float(settings.get("rate", 0))
    kinds = tuple(settings.get("kinds") or ALL_KINDS)
    if rate <= 0:
        return {}

    counts: Counter[tuple[str, str, str]] = Counter()
    for name, data in tables.items():
        if name in config.fixed_rows:      # hand-written rows stay exactly as written
            continue
        table = config.schema.tables[name]
        eligible = [c for c in _eligible_columns(table)
                    if (name, c.name.lower()) not in rules.protected]
        rng = rng_for(config.seed, name, "edge-cases")
        for row in data.rows:
            for column in eligible:
                if rng.random() >= rate:
                    continue
                options = [k for k in kinds if _applies(k, column)]
                if not options:
                    continue
                kind = rng.choice(options)
                candidate = _make_value(kind, column, row[column.name], rng)
                if candidate is _SKIP:
                    continue
                original = row[column.name]
                row[column.name] = candidate
                if column_problem(column, candidate) or rules.failures(name, row, parents):
                    row[column.name] = original
                    continue
                counts[(name, column.name, kind)] += 1
    return dict(counts)


def _eligible_columns(table: Table) -> list[Column]:
    protected: set[str] = {c.lower() for c in table.primary_key}
    for unique in table.uniques:
        protected.update(c.lower() for c in unique.columns)
    for fk in table.foreign_keys:
        protected.update(c.lower() for c in fk.columns)
    return [c for c in table.columns if c.name.lower() not in protected]


def _applies(kind: str, column: Column) -> bool:
    category = type_category(column.data_type)
    if kind == "null_value":
        return column.nullable
    if kind == "long_string":
        return category == "text"
    if kind == "unicode":
        return category == "text" and column.data_type in _NATIONAL_TYPES
    if kind == "boundary_date":
        return category in {"date", "datetime"}
    if kind == "boundary_number":
        return category in {"integer", "decimal"}
    return False


_SKIP = object()


def _make_value(kind: str, column: Column, current: Any, rng) -> Any:
    if kind == "null_value":
        return None
    if kind == "long_string":
        length = column.length if column.length and column.length > 0 else _MAX_TEXT
        base = (str(current) if current else "Long text").strip()
        if "@" in base and " " not in base:
            # An address: lengthen the part before the @ so the (reserved) domain stays whole.
            local, _, domain = base.rpartition("@")
            room = length - len(domain) - 1
            if room >= 1:
                return (local + "x" * length)[:room] + "@" + domain
        filler = (base + " ") * (length // (len(base) + 1) + 1)
        return filler[:length].rstrip() if length > 1 else filler[:length]
    if kind == "unicode":
        text = rng.choice(_UNICODE_SAMPLES)
        return text[: column.length] if column.length and column.length > 0 else text
    if kind == "boundary_date":
        day = rng.choice(_DATE_SAMPLES)
        if type_category(column.data_type) == "datetime":
            return dt.datetime.combine(day, rng.choice([dt.time(0, 0), dt.time(23, 59, 59)]))
        return day
    if kind == "boundary_number":
        return _boundary_number(column, rng)
    return _SKIP


def _boundary_number(column: Column, rng) -> Any:
    if type_category(column.data_type) == "integer":
        low, high = _INT_LIMITS.get(column.data_type, _INT_LIMITS["INT"])
        return rng.choice([0, 1, low, high])
    precision = column.precision or 18
    scale = column.scale or 0
    quantum = Decimal(1).scaleb(-scale)
    top = Decimal(10) ** (precision - scale) - quantum
    return rng.choice([Decimal(0).quantize(quantum), quantum, top, -top])
