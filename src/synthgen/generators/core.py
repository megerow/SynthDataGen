"""Type-level generators: sequences, ranges, choices, patterns, booleans, dates, GUIDs."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping
from decimal import ROUND_HALF_EVEN, Decimal
from itertools import accumulate
from typing import Any

from synthgen.config.fixedrows import FixedValueError, coerce_value
from synthgen.config.generators import type_category
from synthgen.generators.base import Env, Generator, GeneratorError, fit, register
from synthgen.schema.model import Column


def _distribution(params: Mapping[str, Any], env: Env):
    name = params.get("distribution")
    if name is None:
        return None
    try:
        return env.distributions[name]
    except KeyError:
        raise GeneratorError(f"unknown distribution {name!r}") from None


@register("sequence")
class Sequence(Generator):
    def generate(self, rng, index, row):
        return self.params.get("start", 1) + self.params.get("step", 1) * index


@register("constant")
class Constant(Generator):
    def generate(self, rng, index, row):
        return self.params["value"]


@register("int_range")
class IntRange(Generator):
    def __init__(self, params, column, env):
        super().__init__(params, column, env)
        self.lo, self.hi = int(params["min"]), int(params["max"])
        self.dist = _distribution(params, env)

    def generate(self, rng, index, row):
        if self.dist is None:
            return rng.randint(self.lo, self.hi)
        return min(self.hi, max(self.lo, round(self.dist.sample(rng))))


@register("decimal_range")
class DecimalRange(Generator):
    def __init__(self, params, column, env):
        super().__init__(params, column, env)
        self.lo, self.hi = float(params["min"]), float(params["max"])
        default_scale = column.scale if column.scale is not None else 2
        self.scale = int(params.get("scale", default_scale))
        self.quantum = Decimal(1).scaleb(-self.scale)
        self.dist = _distribution(params, env)

    def generate(self, rng, index, row):
        if self.dist is None:
            # integer arithmetic keeps results exact and reproducible
            steps_lo = int(Decimal(str(self.lo)).scaleb(self.scale).to_integral_value())
            steps_hi = int(Decimal(str(self.hi)).scaleb(self.scale).to_integral_value())
            return Decimal(rng.randint(steps_lo, steps_hi)).scaleb(-self.scale)
        x = min(self.hi, max(self.lo, self.dist.sample(rng)))
        return Decimal(repr(x)).quantize(self.quantum, rounding=ROUND_HALF_EVEN)


@register("date_range")
class DateRange(Generator):
    def __init__(self, params, column, env):
        super().__init__(params, column, env)
        self.start = dt.date.fromisoformat(params["start"])
        self.end = dt.date.fromisoformat(params["end"])
        self.days = (self.end - self.start).days
        self.with_time = type_category(column.data_type) == "datetime"

    def generate(self, rng, index, row):
        day = self.start + dt.timedelta(days=rng.randint(0, self.days))
        if not self.with_time:
            return day
        return dt.datetime.combine(day, dt.time()) + dt.timedelta(seconds=rng.randrange(86400))


@register("choice")
class Choice(Generator):
    def __init__(self, params, column, env):
        super().__init__(params, column, env)
        values = self._source(params, env)
        self.values = [self._for_column(v, column) for v in values]
        if not self.values:
            raise GeneratorError("choice needs at least one value")
        if isinstance(values, Mapping):
            self.cum_weights = list(accumulate(float(w) for w in values.values()))
        else:
            self.cum_weights = None

    @staticmethod
    def _source(params, env):
        """The inline values, or the project list `values_file` names (loaded with the config)."""
        if "values_file" not in params:
            return params["values"]
        parsed = env.lists.get(params["values_file"])
        if parsed is None:
            raise GeneratorError(f"list {params['values_file']!r} was not loaded")
        return parsed.choice_values()

    @staticmethod
    def _for_column(value, column):
        """Weights typed in a form arrive as text keys ("4"); a number column needs numbers."""
        category = type_category(column.data_type)
        if category not in {"integer", "decimal"} or not isinstance(value, str):
            return value
        try:
            return int(value) if category == "integer" else Decimal(value)
        except (ValueError, ArithmeticError):
            raise GeneratorError(
                f"{value!r} is not a number, but column {column.name!r} is {column.data_type}"
            ) from None

    def generate(self, rng, index, row):
        return rng.choices(self.values, cum_weights=self.cum_weights)[0]


@register("listed")
class Listed(Generator):
    """Fixed values: row i gets the i-th value of the list (see docs/specs/fixed-rows)."""

    def __init__(self, params, column, env):
        super().__init__(params, column, env)
        values = params.get("values")
        if not isinstance(values, list) or not values:
            raise GeneratorError("listed needs a non-empty list of values")
        try:
            self.values = [coerce_value(v, column) for v in values]
        except FixedValueError as exc:
            raise GeneratorError(str(exc)) from None

    def generate(self, rng, index, row):
        if index >= len(self.values):
            raise GeneratorError(
                f"the list has {len(self.values)} values, but row {index + 1} needs one: give "
                f"the table {len(self.values)} rows, or add values")
        return self.values[index]


@register("boolean")
class Boolean(Generator):
    def generate(self, rng, index, row):
        return 1 if rng.random() < self.params.get("true_probability", 0.5) else 0


@register("pattern")
class Pattern(Generator):
    def __init__(self, params, column, env):
        super().__init__(params, column, env)
        if "ref" in params:
            if params["ref"] not in env.patterns:
                raise GeneratorError(f"unknown pattern {params['ref']!r}; defined by packs: "
                                     f"{', '.join(sorted(env.patterns)) or 'none'}")
            self.pattern = env.patterns[params["ref"]]
        elif "pattern" in params:
            self.pattern = params["pattern"]
        else:
            raise GeneratorError("pattern needs `pattern` or `ref`")
        try:
            self.pattern.format(n=1)
        except (KeyError, IndexError, ValueError) as exc:
            raise GeneratorError(f"invalid pattern {self.pattern!r}: {exc!r}") from None

    def generate(self, rng, index, row):
        return fit(self.pattern.format(n=index + 1), self.column)


@register("uuid")
class Uuid(Generator):
    def generate(self, rng, index, row):
        return str(uuid.UUID(int=rng.getrandbits(128), version=4)).upper()


# The default range must fit the column: TINYINT holds only 0-255, DECIMAL(5,2) only up to 999.99.
_INTEGER_LIMITS = {"TINYINT": (0, 255), "SMALLINT": (-32768, 32767)}


def _decimal_ceiling(column: Column) -> float:
    if column.precision is None:
        return 1000
    scale = column.scale or 0
    return 10 ** (column.precision - scale) - 10 ** -scale


def default_generator(column: Column) -> tuple[str, dict[str, Any]]:
    """Generator for a column with none configured (foreign keys are handled by the engine)."""
    category = type_category(column.data_type)
    if category == "integer":
        low, high = _INTEGER_LIMITS.get(column.data_type.upper(), (0, 1000))
        return "int_range", {"min": max(0, low), "max": min(1000, high)}
    if category in {"decimal", "float"}:
        return "decimal_range", {"min": 0, "max": min(1000, _decimal_ceiling(column))}
    if category in {"date", "datetime"}:
        return "date_range", {"start": "2015-01-01", "end": "2024-12-31"}
    if category == "bool":
        return "boolean", {}
    if category == "guid":
        return "uuid", {}
    if category == "text":
        return "pattern", {"pattern": f"{column.name}-{{n}}"}
    hint = (" (for a file column use the sample_file generator)" if category == "binary" else "")
    raise GeneratorError(
        f"column {column.name!r} has type {column.data_type}; configure a generator for it{hint}"
    )
