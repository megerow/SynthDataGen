import copy
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from synthgen.config import load_config
from synthgen.engine import generate_dataset
from synthgen.validators import validate_distributions, validate_rules

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"


@pytest.fixture(scope="module")
def clean():
    return generate_dataset(load_config(EXAMPLE))


@pytest.fixture()
def ds(clean):
    return copy.deepcopy(clean)


def text(findings):
    return " | ".join(str(f) for f in findings)


def test_clean_dataset_passes_rules(clean):
    assert validate_rules(clean) == []


def test_rule_violation_is_reported_with_rows(ds):
    ds.tables["matters"].rows[2]["opened_on"] = dt.date(2020, 1, 1)
    ds.tables["matters"].rows[2]["closed_on"] = dt.date(2019, 1, 1)
    findings = [f for f in validate_rules(ds) if "matter_closed_after_opened" in f.message]
    assert len(findings) == 1
    f = findings[0]
    assert f.rows == (3,) and f.severity == "error"


def test_clean_dataset_matches_configured_distributions(clean):
    assert validate_distributions(clean) == []


def test_skewed_choice_weights_are_flagged(ds):
    for row in ds.tables["clients"].rows:
        row["status"] = "active"  # configured: 70% active, 20% inactive, 10% archived
    findings = validate_distributions(ds)
    assert any("'inactive'" in f.message and f.column == "status" for f in findings)
    assert all(f.severity == "warning" for f in findings)


def test_null_rate_drift_is_flagged(ds):
    for row in ds.tables["clients"].rows:
        row["closed_on"] = None  # configured null_rate is 0.8
    findings = validate_distributions(ds)
    assert any("NULL share" in f.message and f.column == "closed_on" for f in findings)


def test_numeric_distribution_drift_is_flagged(ds):
    for row in ds.tables["time_entries"].rows:
        row["hours"] = Decimal("9.0")  # lognormal median 1.2, p90 4.5
    findings = validate_distributions(ds)
    msgs = text(findings)
    assert "observed median is 9" in msgs
    assert "distribution expects" in msgs


def test_small_tables_are_skipped_not_flagged(ds):
    for row in ds.tables["offices"].rows:  # 6 rows
        row["country"] = "ZZ"
    assert validate_distributions(ds) == []


def test_matched_key_may_have_more_nulls_than_configured_but_not_fewer(clean):
    # time_entries.invoice_line_id: null_rate 0.3 plus NULLs where `match` finds no parent
    assert validate_distributions(clean) == []  # about half are NULL: accepted
    low = copy.deepcopy(clean)
    lines = [r["invoice_line_id"] for r in low.tables["invoice_lines"].rows]
    for i, row in enumerate(low.tables["time_entries"].rows):
        row["invoice_line_id"] = lines[i % len(lines)]  # no NULLs at all
    findings = validate_distributions(low)
    assert any(f.column == "invoice_line_id" and "NULL share" in f.message for f in findings)
