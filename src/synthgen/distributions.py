"""Named distributions from config, parameterized by cleared aggregates.

* ``lognormal``: given a median and a 90th percentile (the figures usually available as
  aggregates), derives the underlying parameters. Long right tail, never negative.
* ``uniform``: between min and max.
* ``normal``: mean and standard deviation.

Only the *shape* matters when a distribution weights foreign-key choices (the absolute counts
follow from table volumes), so a lognormal with median 2 and p90 9 means "a few parents get
most of the children", not "the average parent has 2".
"""

from __future__ import annotations

import math
import random
import statistics
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

_Z90 = 1.2815515655446004  # standard-normal 90th percentile


class Distribution(ABC):
    @abstractmethod
    def sample(self, rng: random.Random) -> float: ...

    @abstractmethod
    def quantile(self, p: float) -> float:
        """Value below which a share ``p`` (0 < p < 1) of draws fall."""


@dataclass(frozen=True)
class Lognormal(Distribution):
    median: float
    p90: float

    def __post_init__(self) -> None:
        if self.median <= 0 or self.p90 <= self.median:
            raise ValueError("lognormal needs 0 < median < p90")

    @property
    def mu(self) -> float:
        return math.log(self.median)

    @property
    def sigma(self) -> float:
        return (math.log(self.p90) - math.log(self.median)) / _Z90

    def sample(self, rng: random.Random) -> float:
        return rng.lognormvariate(self.mu, self.sigma)

    def quantile(self, p: float) -> float:
        return math.exp(self.mu + self.sigma * statistics.NormalDist().inv_cdf(p))


@dataclass(frozen=True)
class Uniform(Distribution):
    min: float
    max: float

    def __post_init__(self) -> None:
        if self.min > self.max:
            raise ValueError("uniform needs min <= max")

    def sample(self, rng: random.Random) -> float:
        return rng.uniform(self.min, self.max)

    def quantile(self, p: float) -> float:
        return self.min + (self.max - self.min) * p


@dataclass(frozen=True)
class Normal(Distribution):
    mean: float
    stddev: float

    def __post_init__(self) -> None:
        if self.stddev <= 0:
            raise ValueError("normal needs stddev > 0")

    def sample(self, rng: random.Random) -> float:
        return rng.gauss(self.mean, self.stddev)

    def quantile(self, p: float) -> float:
        return statistics.NormalDist(self.mean, self.stddev).inv_cdf(p)


def build_distribution(spec: Mapping[str, Any]) -> Distribution:
    kind = spec["type"]
    if kind == "lognormal":
        return Lognormal(float(spec["median"]), float(spec["p90"]))
    if kind == "uniform":
        return Uniform(float(spec["min"]), float(spec["max"]))
    if kind == "normal":
        return Normal(float(spec["mean"]), float(spec["stddev"]))
    raise ValueError(f"unknown distribution type {kind!r}")


def build_distributions(specs: Mapping[str, Mapping[str, Any]]) -> dict[str, Distribution]:
    return {name: build_distribution(spec) for name, spec in specs.items()}
