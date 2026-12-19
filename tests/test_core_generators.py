import datetime as dt
import random
import uuid
from decimal import Decimal

import pytest

from synthgen.distributions import Lognormal
from synthgen.generators import Env, GeneratorError, create_generator, default_generator
from synthgen.schema.model import Column


def make(name, params, column=None, env=None):
    column = column or Column("c", "INT", nullable=False)
    return create_generator(name, params, column, env or Env())


def run(gen, n=200, seed=1):
    rng = random.Random(seed)
    return [gen.generate(rng, i, {}) for i in range(n)]


def test_sequence_follows_row_index():
    assert run(make("sequence", {"start": 10, "step": 5}), n=4) == [10, 15, 20, 25]


def test_constant():
    assert set(run(make("constant", {"value": "x"}), n=5)) == {"x"}


def test_int_range_inclusive_and_deterministic():
    values = run(make("int_range", {"min": 3, "max": 6}), n=500)
    assert set(values) == {3, 4, 5, 6}
    assert values == run(make("int_range", {"min": 3, "max": 6}), n=500)


def test_int_range_with_distribution_is_clamped():
    env = Env(distributions={"d": Lognormal(2, 9)})
    values = run(make("int_range", {"min": 1, "max": 5, "distribution": "d"}, env=env), n=500)
    assert min(values) >= 1 and max(values) <= 5
    assert values.count(1) + values.count(2) > values.count(5)  # skewed toward small


def test_decimal_range_is_exact_with_scale():
    col = Column("c", "DECIMAL", nullable=False, precision=10, scale=2)
    values = run(make("decimal_range", {"min": 1, "max": 2}, column=col), n=300)
    assert all(isinstance(v, Decimal) for v in values)
    assert all(Decimal("1.00") <= v <= Decimal("2.00") for v in values)
    assert all(v == v.quantize(Decimal("0.01")) for v in values)
    assert all(v.as_tuple().exponent == -2 for v in values)


def test_decimal_range_scale_param_and_distribution():
    env = Env(distributions={"d": Lognormal(1.2, 4.5)})
    gen = make("decimal_range", {"min": 0.1, "max": 10, "scale": 1, "distribution": "d"},
               column=Column("c", "DECIMAL", nullable=False), env=env)
    values = run(gen, n=300)
    assert all(Decimal("0.1") <= v <= Decimal("10.0") for v in values)
    assert all(v.as_tuple().exponent == -1 for v in values)


def test_date_range_for_date_and_datetime():
    d = run(make("date_range", {"start": "2020-01-01", "end": "2020-01-10"},
                 Column("c", "DATE", nullable=False)))
    assert all(dt.date(2020, 1, 1) <= x <= dt.date(2020, 1, 10) for x in d)
    assert all(type(x) is dt.date for x in d)
    t = run(make("date_range", {"start": "2020-01-01", "end": "2020-01-10"},
                 Column("c", "DATETIME2", nullable=False)))
    assert all(isinstance(x, dt.datetime) for x in t)
    assert len({x.time() for x in t}) > 1


def test_choice_list_and_weights():
    text = Column("c", "VARCHAR", nullable=False, length=10)
    plain = run(make("choice", {"values": ["a", "b"]}, text), n=400)
    assert set(plain) == {"a", "b"}
    weighted = run(make("choice", {"values": {"a": 9, "b": 1}}, text), n=2000)
    assert weighted.count("a") > 4 * weighted.count("b")


def test_choice_on_a_number_column_turns_text_keys_into_numbers():
    weighted = run(make("choice", {"values": {"0": 9, "4": 1}}), n=500)   # an INT column
    assert set(weighted) == {0, 4} and all(isinstance(v, int) for v in weighted)
    with pytest.raises(GeneratorError, match="is not a number"):
        make("choice", {"values": ["low", "high"]})


def test_boolean_probability():
    values = run(make("boolean", {"true_probability": 0.9}), n=1000)
    assert set(values) == {0, 1}
    assert sum(values) > 800


def test_pattern_uses_one_based_counter():
    assert run(make("pattern", {"pattern": "C-{n:04d}"}), n=3) == ["C-0001", "C-0002", "C-0003"]


def test_invalid_pattern_rejected():
    with pytest.raises(GeneratorError):
        make("pattern", {"pattern": "{oops}"})


def test_uuid_is_valid_and_deterministic():
    values = run(make("uuid", {}), n=5)
    assert all(str(uuid.UUID(v)) == v.lower() for v in values)
    assert values == run(make("uuid", {}), n=5)
    assert len(set(values)) == 5


def test_null_rate_wraps_generator():
    col = Column("c", "INT", nullable=True)
    values = run(make("sequence", {"null_rate": 0.5}, column=col), n=1000)
    nulls = values.count(None)
    assert 400 < nulls < 600


def test_unknown_distribution_and_unregistered_generator():
    with pytest.raises(GeneratorError, match="unknown distribution"):
        make("int_range", {"min": 1, "max": 2, "distribution": "nope"})
    with pytest.raises(GeneratorError, match="no implementation"):
        make("does_not_exist", {})


@pytest.mark.parametrize(
    ("data_type", "expected"),
    [("INT", "int_range"), ("DECIMAL", "decimal_range"), ("DATE", "date_range"),
     ("BIT", "boolean"), ("UNIQUEIDENTIFIER", "uuid"), ("NVARCHAR", "pattern")],
)
def test_default_generators_by_type(data_type, expected):
    name, params = default_generator(Column("thing", data_type, nullable=False))
    assert name == expected
    # every default must actually build and run
    run(make(name, params, Column("thing", data_type, nullable=False)), n=3)


def test_default_for_unsupported_type_raises():
    with pytest.raises(GeneratorError, match="configure a generator"):
        default_generator(Column("blob", "VARBINARY", nullable=True))
