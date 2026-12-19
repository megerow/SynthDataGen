"""Fixed rows: converting hand-written values to what a column holds.

Used by the `listed` generator (at build time) and by the config loader (to report a bad value
with a line number before anything is generated), so both say the same thing.
"""

from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from typing import Any

from synthgen.config.generators import type_category
from synthgen.schema.model import Column

_TRUE = {"true", "yes", "y", "1"}
_FALSE = {"false", "no", "n", "0"}


class FixedValueError(ValueError):
    """A hand-written value does not fit its column."""


def coerce_value(value: Any, column: Column) -> Any:
    """``value`` as the column holds it, or FixedValueError saying what is wrong."""
    category = type_category(column.data_type)
    where = f"column {column.name!r} ({column.data_type})"
    if value is None:
        if not column.nullable:
            raise FixedValueError(f"{where} is NOT NULL but a row has no value for it")
        return None
    try:
        if category == "integer":
            return _integer(value)
        if category == "decimal":
            return _decimal(value, column)
        if category == "float":
            return float(value)
        if category == "bool":
            return _bool(value)
        if category == "date":
            return _date(value)
        if category == "datetime":
            return _datetime(value)
        if category in {"text", "guid"}:
            return _text(value, column)
    except FixedValueError:
        raise
    except (ValueError, TypeError, InvalidOperation, ArithmeticError):
        raise FixedValueError(f"{value!r} does not fit {where}") from None
    raise FixedValueError(f"{where} cannot be filled with fixed values")


def _integer(value: Any) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, float):
        if value != int(value):
            raise ValueError
        return int(value)
    return int(value)


def _decimal(value: Any, column: Column) -> Decimal:
    number = Decimal(str(value))
    if column.scale is not None:
        number = number.quantize(Decimal(1).scaleb(-column.scale), rounding=ROUND_HALF_EVEN)
    if column.precision is not None and column.scale is not None:
        if abs(number) >= Decimal(10) ** (column.precision - column.scale):
            raise FixedValueError(f"{value!r} is too large for column {column.name!r} "
                                  f"({column.data_type}({column.precision},{column.scale}))")
    return number


def _bool(value: Any) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int) and value in (0, 1):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in _TRUE:
            return 1
        if text in _FALSE:
            return 0
    raise ValueError


def _date(value: Any) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(str(value).strip())


def _datetime(value: Any) -> dt.datetime:
    if isinstance(value, dt.datetime):
        return value
    if isinstance(value, dt.date):
        return dt.datetime(value.year, value.month, value.day)
    return dt.datetime.fromisoformat(str(value).strip())


def _text(value: Any, column: Column) -> str:
    text = value if isinstance(value, str) else str(value)
    if column.length and column.length > 0 and len(text) > column.length:
        raise FixedValueError(f"a value of {len(text)} characters is too long for "
                              f"column {column.name!r} (length {column.length}): {text[:30]!r}...")
    return text
