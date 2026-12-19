import datetime as dt
import textwrap
from decimal import Decimal

import pytest

from synthgen.config import load_config
from synthgen.constraints import column_problem
from synthgen.engine import generate_dataset
from synthgen.rules import RuleSet

DDL = """
CREATE TABLE t (
    id INT NOT NULL PRIMARY KEY,
    code VARCHAR(12) NOT NULL UNIQUE,
    label NVARCHAR(40) NULL,
    plain VARCHAR(20) NULL,
    born DATE NULL,
    stamp DATETIME2 NULL,
    qty INT NOT NULL,
    amount DECIMAL(8, 2) NULL,
    CONSTRAINT ck_qty CHECK (qty >= 0)
);
"""


def make(tmp_path, edge_cases, volume=400, extra=""):
    (tmp_path / "s.sql").write_text(DDL, encoding="utf-8")
    cfg = tmp_path / "c.yaml"
    cfg.write_text(textwrap.dedent(f"""\
        version: 1
        seed: 11
        schema: {{ddl: s.sql}}
        volumes: {{t: {volume}}}
        tables:
          t:
            columns:
              code: {{generator: pattern, pattern: "K{{n:05d}}"}}
              label: {{generator: person_name}}
              plain: {{generator: person_name}}
              born: {{generator: date_range, start: "2000-01-01", end: "2001-01-01"}}
              stamp: {{generator: date_range, start: "2000-01-01", end: "2001-01-01"}}
              qty: {{generator: int_range, min: 1, max: 50}}
              amount: {{generator: decimal_range, min: 1, max: 99}}
        edge_cases: {edge_cases}
        {extra}
        """), encoding="utf-8")
    return load_config(cfg)


def counts_by_kind(ds):
    out = {}
    for (_, _, kind), n in ds.edge_cases.items():
        out[kind] = out.get(kind, 0) + n
    return out


def test_no_injection_when_rate_is_zero_or_section_missing(tmp_path):
    assert generate_dataset(make(tmp_path, "{rate: 0}")).edge_cases == {}
    assert generate_dataset(make(tmp_path, "{kinds: [unicode]}")).edge_cases == {}


def test_each_kind_is_applied_when_enabled(tmp_path):
    ds = generate_dataset(make(tmp_path, "{rate: 0.3}"))
    assert set(counts_by_kind(ds)) == {
        "null_value", "long_string", "unicode", "boundary_date", "boundary_number"}


def test_key_columns_are_never_touched(tmp_path):
    ds = generate_dataset(make(tmp_path, "{rate: 1.0}"))
    touched = {col for (_, col, _) in ds.edge_cases}
    assert "id" not in touched and "code" not in touched
    rows = ds.tables["t"].rows
    assert [r["id"] for r in rows] == list(range(1, len(rows) + 1))
    assert all(r["code"].startswith("K") for r in rows)


def test_kinds_setting_limits_what_is_injected(tmp_path):
    ds = generate_dataset(make(tmp_path, "{rate: 0.5, kinds: [unicode]}"))
    assert set(counts_by_kind(ds)) == {"unicode"}


def test_unicode_only_goes_into_national_character_columns(tmp_path):
    ds = generate_dataset(make(tmp_path, "{rate: 1.0, kinds: [unicode]}"))
    touched = {col for (_, col, _) in ds.edge_cases}
    assert touched == {"label"}
    assert any(not v["label"].isascii() for v in ds.tables["t"].rows if v["label"])


def test_long_strings_fill_the_column_exactly(tmp_path):
    ds = generate_dataset(make(tmp_path, "{rate: 1.0, kinds: [long_string]}"))
    labels = [r["label"] for r in ds.tables["t"].rows]
    assert all(len(v) <= 40 for v in labels)
    assert any(len(v) >= 38 for v in labels)


def test_boundary_dates_are_valid_and_extreme(tmp_path):
    ds = generate_dataset(make(tmp_path, "{rate: 1.0, kinds: [boundary_date]}"))
    born = {r["born"] for r in ds.tables["t"].rows}
    assert born <= {dt.date(1900, 1, 1), dt.date(1999, 12, 31), dt.date(2024, 2, 29),
                    dt.date(2099, 12, 31)}
    assert all(isinstance(r["stamp"], dt.datetime) for r in ds.tables["t"].rows)


def test_boundary_numbers_never_break_checks_or_precision(tmp_path):
    ds = generate_dataset(make(tmp_path, "{rate: 1.0, kinds: [boundary_number]}"))
    rows = ds.tables["t"].rows
    assert all(r["qty"] >= 0 for r in rows)  # negative boundary was reverted by ck_qty
    boundaries = {Decimal("0.00"), Decimal("0.01"), Decimal("999999.99")}
    assert boundaries & {r["amount"] for r in rows}
    assert all(abs(r["amount"]) < Decimal(10) ** 6 for r in rows)


def test_nulls_only_in_nullable_columns(tmp_path):
    ds = generate_dataset(make(tmp_path, "{rate: 1.0, kinds: [null_value]}"))
    rows = ds.tables["t"].rows
    assert all(r["qty"] is not None and r["code"] is not None for r in rows)
    assert all(r["label"] is None for r in rows)


def test_injected_data_still_satisfies_every_constraint_and_rule(tmp_path):
    rule = '{name: amt, table: t, expression: "amount IS NULL OR amount >= -999999"}'
    config = make(tmp_path, "{rate: 0.5}", extra=f"rules: [{rule}]")
    ds = generate_dataset(config)
    rules = RuleSet.from_config(config)
    table = config.schema.tables["t"]
    for row in ds.tables["t"].rows:
        assert rules.failures("t", row) == []
        for col in table.columns:
            assert column_problem(col, row[col.name]) is None


def test_a_rule_blocks_an_edge_case_that_would_break_it(tmp_path):
    config = make(tmp_path, "{rate: 1.0, kinds: [null_value]}",
                  extra='rules: [{name: need, table: t, expression: "label IS NOT NULL"}]')
    ds = generate_dataset(config)
    assert all(r["label"] is not None for r in ds.tables["t"].rows)
    assert "label" not in {col for (_, col, _) in ds.edge_cases}


def test_injection_is_deterministic(tmp_path):
    a = generate_dataset(make(tmp_path, "{rate: 0.2}"))
    b = generate_dataset(make(tmp_path, "{rate: 0.2}"))
    assert a.tables["t"].rows == b.tables["t"].rows
    assert a.edge_cases == b.edge_cases


def test_rate_roughly_controls_share_of_changed_cells(tmp_path):
    low = sum(generate_dataset(make(tmp_path, "{rate: 0.02}", volume=1000)).edge_cases.values())
    high = sum(generate_dataset(make(tmp_path, "{rate: 0.2}", volume=1000)).edge_cases.values())
    assert 0 < low < high


@pytest.mark.parametrize("bad", ["{rate: 2}", "{kinds: [made_up]}"])
def test_invalid_settings_rejected_by_config_validation(tmp_path, bad):
    from synthgen.config import ConfigError

    with pytest.raises(ConfigError):
        make(tmp_path, bad)


def test_long_emails_keep_a_reserved_domain_so_the_leak_check_still_passes():
    from synthgen.edgecases import _make_value
    from synthgen.schema.model import Column

    column = Column(name="email", data_type="VARCHAR", length=120, nullable=True)
    value = _make_value("long_string", column, "ana.test12@example.com", None)
    assert len(value) == 120 and value.endswith("@example.com") and value.count("@") == 1
    short = Column(name="e", data_type="VARCHAR", length=8, nullable=True)   # too small to pad
    assert len(_make_value("long_string", short, "ana.test12@example.com", None)) <= 8


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_heavy_edge_injection_on_the_example_never_trips_the_leak_check(seed):
    from pathlib import Path

    from synthgen.config.presets import apply_preset
    from synthgen.safety import safety_for
    from synthgen.validators import run_validators

    config = load_config(Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml")
    config, _ = apply_preset(config, "demo")
    config.seed = seed
    config.edge_cases = {"rate": 0.5}          # every kind, on half the eligible values
    dataset = generate_dataset(config, safety_for(config))
    report = run_validators(dataset, safety_for(config))
    assert not [f for f in report.findings if f.validator == "leak"], report.findings[:3]


def test_running_out_of_distinct_values_says_how_to_fix_it():
    from pathlib import Path

    from synthgen.engine import GenerationError
    from synthgen.safety import safety_for

    config = load_config(Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml")
    config.volumes["practice_groups"] = 500          # far more than the word list holds
    with pytest.raises(GenerationError) as caught:
        generate_dataset(config, safety_for(config))
    assert "cannot make 500 different values" in str(caught.value)
    assert "row count" in str(caught.value)
