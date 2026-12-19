"""Generator interface and registry."""

from __future__ import annotations

import random
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from synthgen.distributions import Distribution
from synthgen.schema.model import Column


@dataclass(frozen=True)
class Env:
    """Shared, read-only resources a generator may need."""

    distributions: Mapping[str, Distribution] = field(default_factory=dict)
    pools: Mapping[str, Any] = field(default_factory=dict)  # approved text pools by name
    grammars: Mapping[str, Any] = field(default_factory=dict)  # text templates from packs
    patterns: Mapping[str, str] = field(default_factory=dict)  # identifier patterns from packs
    lists: Mapping[str, Any] = field(default_factory=dict)  # project lists, by values_file path
    samples: Any = None  # the sample-file library (see synthgen.samples), for binary columns


def fit(value: str, column: Column) -> str:
    """Truncate to the column's declared length, if it has a finite one."""
    if column.length and column.length > 0 and len(value) > column.length:
        return value[: column.length].rstrip()
    return value


class GeneratorError(ValueError):
    """A generator cannot be built or cannot produce a value."""


class Generator(ABC):
    """Produces one value per row for one column. Must be deterministic given ``rng``."""

    def __init__(self, params: Mapping[str, Any], column: Column, env: Env):
        self.params = params
        self.column = column
        self.env = env

    @abstractmethod
    def generate(self, rng: random.Random, index: int, row: Mapping[str, Any]) -> Any:
        """Value for row number ``index`` (0-based). ``row`` holds earlier columns of this row."""


class NullableGenerator(Generator):
    """Wraps another generator, returning NULL for a share of rows."""

    def __init__(self, inner: Generator, null_rate: float):
        super().__init__(inner.params, inner.column, inner.env)
        self.inner = inner
        self.null_rate = null_rate

    def generate(self, rng: random.Random, index: int, row: Mapping[str, Any]) -> Any:
        if rng.random() < self.null_rate:
            return None
        return self.inner.generate(rng, index, row)


_REGISTRY: dict[str, type[Generator]] = {}


def register(name: str) -> Callable[[type[Generator]], type[Generator]]:
    def wrap(cls: type[Generator]) -> type[Generator]:
        _REGISTRY[name] = cls
        return cls

    return wrap


def registered_names() -> set[str]:
    return set(_REGISTRY)


def create_generator(name: str, params: Mapping[str, Any], column: Column, env: Env,
                     wrap_nulls: bool = True) -> Generator:
    try:
        cls = _REGISTRY[name]
    except KeyError:
        raise GeneratorError(f"no implementation for generator {name!r}") from None
    inner = cls(params, column, env)
    null_rate = float(params.get("null_rate", 0) or 0)
    return NullableGenerator(inner, null_rate) if wrap_nulls and null_rate > 0 else inner
