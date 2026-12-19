"""Column-level limits a generated value must respect (NOT NULL, length, precision)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from synthgen.schema.model import Column


def column_problem(column: Column, value: Any) -> str | None:
    if value is None:
        return None if column.nullable else f"{column.name} is NULL but NOT NULL"
    if isinstance(value, str) and column.length and column.length > 0 \
            and len(value) > column.length:
        return f"{column.name} longer than {column.length}"
    if isinstance(value, bytes) and column.length and column.length > 0 \
            and len(value) > column.length:
        return f"{column.name} longer than {column.length} bytes"
    if isinstance(value, Decimal) and column.precision is not None:
        scale = column.scale or 0
        limit = Decimal(10) ** (column.precision - scale)
        if abs(value) >= limit:
            return f"{column.name} does not fit DECIMAL({column.precision},{scale})"
    return None
