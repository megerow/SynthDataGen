"""Loader interface shared by the SQLite and SQL Server loaders."""

from __future__ import annotations

import datetime as dt
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from synthgen.engine import Dataset


class LoadError(RuntimeError):
    """A dataset could not be loaded (and the target was left as it was found)."""


@dataclass
class LoadResult:
    target_type: str
    rows: dict[str, int] = field(default_factory=dict)
    updates: int = 0
    created_tables: list[str] = field(default_factory=list)  # tables this load created
    details: dict[str, Any] = field(default_factory=dict)  # non-sensitive, for the manifest


class Loader(ABC):
    @abstractmethod
    def load(self, dataset: Dataset) -> LoadResult:
        """Create the schema, insert every row in dependency order, and verify the result."""


def to_db_value(value: Any) -> Any:
    """Convert a generated value to something a DB-API driver accepts."""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, dt.date):
        return value.isoformat()
    return value
