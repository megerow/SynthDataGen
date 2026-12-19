import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from synthgen.config import load_config
from synthgen.predicates import PredicateError, compile_predicate
from synthgen.rules import RuleSet

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"
COLS = ["a", "b", "s", "d", "e", "n"]


def ev(sql, **row):
    full = {c: None for c in COLS}
    full.update(row)
    return compile_predicate(sql, COLS)(full)


def test_comparisons_and_logic():
    assert ev("a > 1 AND b <= 5", a=2, b=5) is True
    assert ev("a > 1 AND b <= 5", a=1, b=5) is False
    assert ev("a > 1 OR b < 0", a=0, b=-1) is True
    assert ev("NOT (a = 1)", a=2) is True
    assert ev("a <> 3", a=3) is False


def test_three_valued_logic_with_null():
    assert ev("a > 1", a=None) is None
    assert ev("a > 1 AND b > 1", a=None, b=0) is False   # false AND unknown = false
    assert ev("a > 1 AND b > 1", a=None, b=5) is None
    assert ev("a > 1 OR b > 1", a=None, b=5) is True     # true OR unknown = true
    assert ev("a > 1 OR b > 1", a=None, b=0) is None
    assert ev("NOT (a > 1)", a=None) is None


def test_is_null_and_is_not_null():
    assert ev("a IS NULL", a=None) is True
    assert ev("a IS NOT NULL", a=None) is False
    assert ev("a IS NOT NULL", a=1) is True


def test_in_between_like():
    assert ev("s IN ('x', 'y')", s="y") is True
    assert ev("s IN ('x', 'y')", s="z") is False
    assert ev("s IN ('x', 'y')", s=None) is None
    assert ev("a BETWEEN 1 AND 3", a=3) is True
    assert ev("a BETWEEN 1 AND 3", a=4) is False
    assert ev("s LIKE 'AB%'", s="ABCD") is True
    assert ev("s LIKE 'A_C'", s="ABC") is True
    assert ev("s LIKE 'A_C'", s="ABBC") is False


def test_dates_compare_with_each_other_and_with_string_literals():
    early, late = dt.date(2020, 1, 1), dt.date(2021, 1, 1)
    assert ev("d IS NULL OR d >= e", d=late, e=early) is True
    assert ev("d IS NULL OR d >= e", d=early, e=late) is False
    assert ev("d IS NULL OR d >= e", d=None, e=late) is True
    assert ev("d > '2020-06-01'", d=late) is True
    assert ev("d > '2020-06-01'", d=early) is False
    assert ev("d >= e", d=dt.datetime(2020, 1, 1, 5), e=dt.date(2020, 1, 1)) is True


def test_numbers_mix_int_and_decimal():
    assert ev("a > 0 AND a <= 24", a=Decimal("1.50")) is True
    assert ev("a > 0", a=Decimal("0.00")) is False
    assert ev("a * 2 > b", a=Decimal("1.5"), b=2) is True
    assert ev("a + b = 3", a=1, b=2) is True
    assert ev("-a < 0", a=Decimal("2")) is True
    assert ev("a / 2 = 2", a=5) is True    # integer division, as in T-SQL: 5 / 2 = 2
    assert ev("a / 2.0 > 2", a=5) is True  # a decimal operand gives a decimal result
    assert ev("a / b > 1", a=1, b=0) is None


def test_functions():
    assert ev("LEN(s) <= 3", s="abc") is True
    assert ev("LEN(s) <= 3", s="abcd") is False
    assert ev("ABS(a) = 2", a=-2) is True
    assert ev("UPPER(s) = 'X'", s="x") is True
    assert ev("LOWER(s) = 'x'", s="X") is True
    assert ev("COALESCE(a, b) = 7", a=None, b=7) is True
    assert ev("CAST(a AS VARCHAR(10)) = '5'", a=5) is True


def test_unknown_column_unsupported_and_unparseable_fail_loudly():
    with pytest.raises(PredicateError, match="unknown column"):
        compile_predicate("zzz > 1", COLS)
    with pytest.raises(PredicateError, match="unsupported"):
        compile_predicate("DATEDIFF(day, d, e) > 1", COLS)
    with pytest.raises(PredicateError, match="cannot parse"):
        compile_predicate("a >>> (", COLS)
    with pytest.raises(PredicateError, match="not a true/false"):
        compile_predicate("a + 1", COLS)({"a": 1})


def test_case_insensitive_column_names():
    assert compile_predicate("A > 1", ["a"])({"a": 5}) is True


def test_ruleset_combines_ddl_checks_and_config_rules():
    rules = RuleSet.from_config(load_config(EXAMPLE))
    assert rules.warnings == []
    names = {r.name for r in rules.for_table("matters")}
    assert "matters.ck_matters_dates" in names
    assert "matter_closed_after_opened" in names

    good = {"status": "open", "fee_arrangement": "hourly", "opened_on": dt.date(2020, 1, 1),
            "closed_on": None}
    assert rules.failures("matters", good) == []
    bad = {**good, "status": "weird", "closed_on": dt.date(2019, 1, 1)}
    assert set(rules.failures("matters", bad)) == {
        "matters.ck_matters_status", "matters.ck_matters_dates", "matter_closed_after_opened",
    }
    assert rules.failures("no_such_table", bad) == []


def test_unenforceable_ddl_check_is_a_warning_not_an_error(tmp_path):
    (tmp_path / "s.sql").write_text(
        "CREATE TABLE t (id INT NOT NULL PRIMARY KEY, d DATE NULL, e DATE NULL,"
        " CONSTRAINT ck CHECK (DATEDIFF(day, d, e) > 0));")
    cfg = tmp_path / "c.yaml"
    cfg.write_text("version: 1\nseed: 1\nschema: {ddl: s.sql}\nvolumes: {t: 1}\n")
    rules = RuleSet.from_config(load_config(cfg))
    assert any("not enforced during generation" in w for w in rules.warnings)
    assert rules.for_table("t") == []
