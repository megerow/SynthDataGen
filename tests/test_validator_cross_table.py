import copy
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from synthgen.config import load_config
from synthgen.engine import generate_dataset
from synthgen.validators import run_validators, validate_cross_table, validate_rules

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"


@pytest.fixture(scope="module")
def clean():
    return generate_dataset(load_config(EXAMPLE))


@pytest.fixture()
def ds(clean):
    return copy.deepcopy(clean)


def text(findings):
    return " | ".join(str(f) for f in findings)


def test_clean_dataset_passes_every_cross_table_check(clean):
    assert validate_cross_table(clean) == []
    assert validate_rules(clean) == []


def test_run_validators_includes_the_cross_table_validator(clean):
    report = run_validators(clean)
    assert report.passed, [str(f) for f in report.errors]
    assert "cross-table" in report.ran


def test_a_tampered_aggregate_is_flagged_with_expected_and_found(ds):
    ds.tables["invoices"].rows[4]["total_amount"] += Decimal("1.00")
    findings = validate_cross_table(ds)
    assert len(findings) == 1
    f = findings[0]
    assert f.table == "invoices" and f.column == "total_amount" and f.rows == (5,)
    assert "sum(amount) over invoice_lines" in f.message and "expected" in f.message


def test_a_changed_child_value_breaks_the_parents_aggregate(ds):
    line = next(r for r in ds.tables["invoice_lines"].rows if r["amount"] > 0)
    line["amount"] = line["amount"] + Decimal("5.00")
    findings = validate_cross_table(ds)
    assert any(f.table == "invoices" and f.column == "total_amount" for f in findings)


def test_aggregate_of_aggregate_chain_is_checked_at_both_levels(ds):
    entry = next(e for e in ds.tables["time_entries"].rows if e["invoice_line_id"] is not None)
    entry["hours"] = entry["hours"] + Decimal("1.0")
    findings = validate_cross_table(ds)
    assert any(f.table == "invoice_lines" and f.column == "amount" for f in findings)


def test_date_offset_outside_its_range_is_flagged(ds):
    invoice = ds.tables["invoices"].rows[2]
    invoice["due_on"] = invoice["issued_on"] + dt.timedelta(days=400)  # allowed: 15..60
    findings = [f for f in validate_cross_table(ds) if f.column == "due_on"]
    assert len(findings) == 1 and "outside 15..60" in findings[0].message
    assert findings[0].rows == (3,)


def test_date_offset_before_its_source_is_flagged(ds):
    invoice = ds.tables["invoices"].rows[7]
    invoice["due_on"] = invoice["issued_on"] - dt.timedelta(days=5)
    assert any("outside 15..60" in f.message for f in validate_cross_table(ds))


def test_a_parent_relative_date_is_checked_through_the_foreign_key(ds):
    matter = ds.tables["matters"].rows[3]
    matter["opened_on"] = dt.date(1990, 1, 1)
    findings = [f for f in validate_cross_table(ds) if f.table == "matters"]
    assert any(f.column == "opened_on" and "client.opened_on" in f.message for f in findings)


def test_a_date_after_the_not_after_limit_is_flagged(ds):
    row = next(r for r in ds.tables["time_entries"].rows)
    row["work_date"] = dt.date(2030, 1, 1)
    assert any("outside" in f.message or "after the limit" in f.message
               for f in validate_cross_table(ds) if f.column == "work_date")


def test_a_date_with_a_null_source_is_flagged(ds):
    # closed_on is derived from opened_on; a closed date without an opened date is inconsistent
    matter = next(m for m in ds.tables["matters"].rows if m["closed_on"] is not None)
    matter["opened_on"] = None
    findings = [f for f in validate_cross_table(ds) if f.column == "closed_on"]
    assert findings and "source is NULL" in findings[0].message


def test_null_dates_are_allowed(ds):
    for matter in ds.tables["matters"].rows:
        matter["closed_on"] = None
    assert [f for f in validate_cross_table(ds) if f.column == "closed_on"] == []


def test_a_cross_table_rule_violation_is_reported_by_the_rule_validator(ds):
    client = {c["client_id"]: c for c in ds.tables["clients"].rows}
    matter = ds.tables["matters"].rows[5]
    matter["opened_on"] = client[matter["client_id"]]["opened_on"] - dt.timedelta(days=10)
    assert "matter_opens_after_client" in text(validate_rules(ds))
