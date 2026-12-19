"""Distribution-tolerance validator: do observed shares and quantiles match the config?

These are statistical checks, so they raise *warnings*, not errors, and are skipped for small
tables. Tolerances allow for sampling noise, rows redrawn by rules, and edge-case injection.
Foreign-key skew (a distribution on a ``foreign_key``) is not checked: only its shape is
defined, so there is no absolute target to compare with.
"""

from __future__ import annotations

import math
from collections import Counter
from decimal import Decimal
from typing import Any

from synthgen.distributions import build_distributions
from synthgen.engine import Dataset
from synthgen.lists import configured_values
from synthgen.validators.base import Collector, Finding

NAME = "distribution"
MIN_ROWS_SHARES = 100
MIN_ROWS_QUANTILES = 200
QUANTILE_REL_TOLERANCE = 0.25


def validate_distributions(dataset: Dataset) -> list[Finding]:
    config = dataset.config
    dists = build_distributions(config.distributions)
    edge_rate = float(config.edge_cases.get("rate", 0))
    found = Collector(NAME)

    for table_name, columns in config.tables.items():
        data = dataset.tables.get(table_name)
        if data is None:
            continue
        table = config.schema.tables[table_name]
        n = len(data.rows)
        for cname, gen in columns.items():
            column = table.column(cname)
            values = [row[column.name] for row in data.rows]
            if n >= MIN_ROWS_SHARES:
                _check_null_rate(found, table_name, column.name, values, gen, edge_rate)
                if gen["generator"] == "choice":
                    _check_choice(found, table_name, column.name, values, gen, edge_rate,
                                  config.lists)
            if n >= MIN_ROWS_QUANTILES and gen["generator"] in {"int_range", "decimal_range"}:
                name = gen.get("distribution")
                if name is not None:
                    _check_quantiles(found, table_name, column, values, gen, dists[name])
    return found.findings()


def _check_null_rate(found: Collector, table: str, column: str, values: list[Any],
                     gen: dict, edge_rate: float) -> None:
    expected = float(gen.get("null_rate", 0))
    n = len(values)
    observed = sum(v is None for v in values) / n
    tolerance = 4 * math.sqrt(expected * (1 - expected) / n) + 0.01 + edge_rate
    # A `match` condition leaves a nullable key NULL when no parent qualifies, so such a column
    # can have more NULLs than configured, never fewer: only a shortfall is a problem.
    # A `sample_file` that follows a file-name column is NULL wherever that name is NULL, so the
    # same applies.
    follows = gen.get("generator") == "sample_file" and gen.get("follow")
    drift = expected - observed if gen.get("match") or follows else abs(observed - expected)
    if drift > tolerance:
        found.add("warning", f"NULL share is {observed:.1%}, configured null_rate is "
                  f"{expected:.1%}", table, column)


def _check_choice(found: Collector, table: str, column: str, values: list[Any],
                  gen: dict, edge_rate: float, loaded: dict[str, Any]) -> None:
    configured = configured_values(gen, loaded)
    if isinstance(configured, dict):
        total = sum(float(w) for w in configured.values())
        expected = {str(k): float(w) / total for k, w in configured.items()}
    else:
        expected = {str(v): 1 / len(configured) for v in configured}
    present = [str(v) for v in values if v is not None]
    if not present:
        return
    m = len(present)
    counts = Counter(present)
    for value, p in expected.items():
        observed = counts.get(value, 0) / m
        tolerance = 4 * math.sqrt(p * (1 - p) / m) + 0.03 + edge_rate
        if abs(observed - p) > tolerance:
            found.add("warning", f"value {value!r} is {observed:.1%} of rows, configured weight "
                      f"is {p:.1%}", table, column)


def _check_quantiles(found: Collector, table: str, column, values: list[Any], gen: dict,
                     dist) -> None:
    numbers = sorted(float(v) for v in values if isinstance(v, int | float | Decimal))
    if len(numbers) < MIN_ROWS_QUANTILES:
        return
    lo, hi = float(gen["min"]), float(gen["max"])
    resolution = 1.0 if gen["generator"] == "int_range" else 10 ** -int(
        gen.get("scale", column.scale if column.scale is not None else 2))
    for label, p in (("median", 0.5), ("p90", 0.9)):
        expected = min(hi, max(lo, dist.quantile(p)))
        observed = numbers[min(len(numbers) - 1, int(p * len(numbers)))]
        tolerance = max(QUANTILE_REL_TOLERANCE * abs(expected), resolution)
        if abs(observed - expected) > tolerance:
            found.add("warning", f"observed {label} is {observed:g}, distribution expects "
                      f"{expected:g}", table, column.name)
