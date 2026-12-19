"""Generators whose value depends on other columns or on a parent row."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from synthgen.config.generators import type_category
from synthgen.generators.base import Generator, GeneratorError, register


@register("date_offset")
class DateOffset(Generator):
    """A date a number of days after (or before) another date.

    ``from`` is a column of this table (``opened_on``) or a parent column through a ``via``
    alias (``client.opened_on``). If the source is NULL the result is NULL.
    """

    def __init__(self, params, column, env):
        super().__init__(params, column, env)
        self.source = str(params["from"])
        self.min_days = int(params.get("min_days", 0))
        self.max_days = int(params.get("max_days", 365))
        if self.min_days > self.max_days:
            raise GeneratorError("min_days must not exceed max_days")
        self.not_after = (dt.date.fromisoformat(params["not_after"])
                          if params.get("not_after") else None)
        name = params.get("distribution")
        self.dist = None
        if name is not None:
            try:
                self.dist = env.distributions[name]
            except KeyError:
                raise GeneratorError(f"unknown distribution {name!r}") from None
        self.with_time = type_category(column.data_type) == "datetime"
        self._key: str | None = None

    def _lookup(self, row) -> str:
        if self._key is None:
            lowered = {k.lower(): k for k in row}
            key = lowered.get(self.source.lower())
            if key is None:
                raise GeneratorError(
                    f"date_offset source {self.source!r} is not available; it must be a column "
                    "of this table or alias.column from `via`"
                )
            self._key = key
        return self._key

    def generate(self, rng, index, row):
        base = row.get(self._lookup(row))
        if base is None:
            return None
        base_day = base.date() if isinstance(base, dt.datetime) else base
        high = self.max_days
        if self.not_after is not None:
            # shrink the range instead of clamping, so dates do not pile up on the limit
            high = min(high, (self.not_after - base_day).days)
            if high < self.min_days:
                return None  # no valid date; the row is redrawn (or stays NULL if nullable)
        if self.dist is None:
            days = rng.randint(self.min_days, high)
        else:
            days = min(high, max(self.min_days, round(self.dist.sample(rng))))
        day = base_day + dt.timedelta(days=days)
        if not self.with_time:
            return day
        return dt.datetime.combine(day, dt.time()) + dt.timedelta(seconds=rng.randrange(86400))


@register("aggregate")
class Aggregate(Generator):
    """Placeholder while rows are drawn; the engine computes the real value afterwards."""

    def __init__(self, params, column, env):
        super().__init__(params, column, env)
        category = type_category(column.data_type)
        if category == "integer":
            self.placeholder = 0
        else:
            scale = column.scale if column.scale is not None else 2
            self.placeholder = Decimal(0).quantize(Decimal(1).scaleb(-scale))

    def generate(self, rng, index, row):
        return self.placeholder
