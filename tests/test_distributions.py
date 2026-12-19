import random
import statistics

import pytest

from synthgen.distributions import (
    Lognormal,
    Normal,
    Uniform,
    build_distribution,
    build_distributions,
)


def draws(dist, n=20000, seed=1):
    rng = random.Random(seed)
    return sorted(dist.sample(rng) for _ in range(n))


def test_lognormal_matches_requested_median_and_p90():
    xs = draws(Lognormal(median=2, p90=9))
    assert statistics.median(xs) == pytest.approx(2, rel=0.05)
    assert xs[int(0.9 * len(xs))] == pytest.approx(9, rel=0.08)
    assert xs[0] > 0


def test_uniform_stays_in_bounds():
    xs = draws(Uniform(3, 7), n=2000)
    assert 3 <= xs[0] and xs[-1] <= 7


def test_normal_mean_and_spread():
    xs = draws(Normal(10, 2))
    assert statistics.mean(xs) == pytest.approx(10, abs=0.1)
    assert statistics.stdev(xs) == pytest.approx(2, rel=0.05)


def test_same_seed_same_samples():
    assert draws(Lognormal(2, 9), n=50, seed=3) == draws(Lognormal(2, 9), n=50, seed=3)


@pytest.mark.parametrize(
    "make",
    [lambda: Lognormal(0, 5), lambda: Lognormal(5, 5), lambda: Uniform(2, 1),
     lambda: Normal(0, 0)],
)
def test_invalid_parameters_rejected(make):
    with pytest.raises(ValueError):
        make()


def test_build_from_config_specs():
    built = build_distributions({
        "a": {"type": "lognormal", "median": 1.2, "p90": 4.5},
        "b": {"type": "uniform", "min": 1, "max": 2},
        "c": {"type": "normal", "mean": 0, "stddev": 1},
    })
    assert isinstance(built["a"], Lognormal)
    assert isinstance(built["b"], Uniform)
    assert isinstance(built["c"], Normal)


def test_unknown_type_rejected():
    with pytest.raises(ValueError, match="unknown distribution"):
        build_distribution({"type": "zipf"})


def test_quantiles_match_definition_and_samples():
    ln = Lognormal(median=2, p90=9)
    assert ln.quantile(0.5) == pytest.approx(2)
    assert ln.quantile(0.9) == pytest.approx(9)
    assert Uniform(10, 20).quantile(0.25) == pytest.approx(12.5)
    assert Normal(10, 2).quantile(0.5) == pytest.approx(10)
    xs = draws(Normal(10, 2))
    assert xs[int(0.9 * len(xs))] == pytest.approx(Normal(10, 2).quantile(0.9), rel=0.02)
