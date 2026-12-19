"""Derived aggregate columns: a parent's value computed from its child rows.

    total_amount: {generator: aggregate, function: sum, table: invoice_lines,
                   fk: fk_invoice_lines_invoice, expression: amount}

While rows are drawn an aggregate column holds a placeholder (0). After every table exists the
engine fills each one in, in dependency order (an aggregate may read another aggregate), then
re-checks the affected tables against NOT NULL, precision, uniqueness, CHECKs, and rules.

Aggregates follow SQL: NULL values are ignored; a parent with no children gets 0 (or NULL with
``empty: null_value`` on a nullable column).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

from synthgen.config import Config
from synthgen.config.generators import type_category
from synthgen.predicates import compile_value
from synthgen.schema.model import Column, ForeignKey

FUNCTIONS = ("sum", "count", "min", "max", "avg")


class AggregateError(ValueError):
    """An aggregate is misconfigured or cannot be computed."""


@dataclass(frozen=True)
class AggregateSpec:
    table: str  # the parent table that holds the derived column
    column: str
    function: str
    child_table: str
    fk: ForeignKey  # on the child table, pointing at ``table``
    expression: str | None
    empty: str  # "zero" or "null_value"

    @property
    def key(self) -> tuple[str, str]:
        return (self.table, self.column.lower())


def collect_aggregates(config: Config) -> list[AggregateSpec]:
    schema = config.schema
    specs: list[AggregateSpec] = []
    for table_name, columns in config.tables.items():
        table = schema.tables[table_name]
        for column_name, gen in columns.items():
            if gen["generator"] != "aggregate":
                continue
            column = table.column(column_name)
            child = schema.tables.get(gen["table"])
            if child is None:
                raise AggregateError(f"{table_name}.{column.name}: unknown table {gen['table']!r}")
            fk = next((f for f in child.foreign_keys if f.name == gen["fk"]), None)
            if fk is None or fk.ref_table != table_name:
                raise AggregateError(
                    f"{table_name}.{column.name}: {gen['fk']!r} is not a foreign key of "
                    f"{child.full_name} pointing at {table_name}")
            function = gen["function"]
            if function != "count" and not gen.get("expression"):
                raise AggregateError(f"{table_name}.{column.name}: {function} needs an expression")
            specs.append(AggregateSpec(table_name, column.name, function, child.full_name, fk,
                                       gen.get("expression"), gen.get("empty", "zero")))
    return specs


def order_aggregates(config: Config, specs: list[AggregateSpec]) -> list[AggregateSpec]:
    """Compute an aggregate after any aggregate column its expression reads."""
    by_key = {s.key: s for s in specs}
    schema = config.schema

    def reads(spec: AggregateSpec) -> set[tuple[str, str]]:
        if not spec.expression:
            return set()
        import sqlglot
        from sqlglot import exp

        tree = sqlglot.parse_one(spec.expression, read="tsql")
        child = schema.tables[spec.child_table]
        out = set()
        for c in tree.find_all(exp.Column):
            try:
                out.add((spec.child_table, child.column(c.name).name.lower()))
            except KeyError:
                pass
        return out & set(by_key)

    ordered: list[AggregateSpec] = []
    done: set[tuple[str, str]] = set()
    pending = list(specs)
    while pending:
        ready = [s for s in pending if reads(s) <= done]
        if not ready:
            names = ", ".join(f"{s.table}.{s.column}" for s in pending)
            raise AggregateError(f"aggregates depend on each other in a cycle: {names}")
        for spec in ready:
            ordered.append(spec)
            done.add(spec.key)
            pending.remove(spec)
    return ordered


def _to_decimal(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        return Decimal(int(value))
    return Decimal(str(value))


def compute_aggregate(spec: AggregateSpec, config: Config,
                      tables: Mapping[str, Any]) -> dict[tuple, Any]:
    """The aggregate value for every parent key that has at least one child row."""
    schema = config.schema
    child = schema.tables[spec.child_table]
    fk_cols = [child.column(c).name for c in spec.fk.columns]
    evaluate = (compile_value(spec.expression, child.column_names)
                if spec.expression else None)

    groups: dict[tuple, list[Any]] = {}
    for row in tables[spec.child_table].rows:
        key = tuple(row[c] for c in fk_cols)
        if any(v is None for v in key):
            continue
        bucket = groups.setdefault(key, [])
        if evaluate is None:
            bucket.append(1)
            continue
        value = evaluate(row)
        if value is not None:
            bucket.append(value)

    parent = schema.tables[spec.table]
    column = parent.column(spec.column)
    return {key: _finish(spec.function, values, column) for key, values in groups.items()}


def _finish(function: str, values: list[Any], column: Column) -> Any:
    if function == "count":
        return len(values)
    if not values:
        return None
    if function == "min":
        result: Any = min(values)
    elif function == "max":
        result = max(values)
    elif function == "sum":
        result = sum((_to_decimal(v) for v in values), Decimal(0))
    else:  # avg
        result = sum((_to_decimal(v) for v in values), Decimal(0)) / len(values)
    return _fit(result, column)


def _fit(value: Any, column: Column) -> Any:
    category = type_category(column.data_type)
    if category == "integer":
        return int(_to_decimal(value).to_integral_value(rounding=ROUND_HALF_EVEN))
    if category in {"decimal", "float"}:
        scale = column.scale if column.scale is not None else 2
        return _to_decimal(value).quantize(Decimal(1).scaleb(-scale), rounding=ROUND_HALF_EVEN)
    return value


def empty_value(spec: AggregateSpec, column: Column) -> Any:
    if spec.empty == "null_value" and column.nullable:
        return None
    return _fit(0, column)


def apply_aggregates(config: Config, tables: Mapping[str, Any]) -> list[AggregateSpec]:
    """Fill every derived column. Returns the specs applied, in the order they ran."""
    specs = order_aggregates(config, collect_aggregates(config))
    schema = config.schema
    for spec in specs:
        parent = schema.tables[spec.table]
        column = parent.column(spec.column)
        values = compute_aggregate(spec, config, tables)
        key_cols = [parent.column(c).name for c in spec.fk.ref_columns]
        empty = empty_value(spec, column)
        for row in tables[spec.table].rows:
            key = tuple(row[c] for c in key_cols)
            row[column.name] = values.get(key, empty)
    return specs


def derived_columns(config: Config) -> set[tuple[str, str]]:
    """(table, lower-case column) pairs that hold aggregates."""
    return {(t, c.lower()) for t, cols in config.tables.items() for c, g in cols.items()
            if g["generator"] == "aggregate"}


def tables_with_aggregates(specs: Iterable[AggregateSpec]) -> set[str]:
    return {s.table for s in specs}
