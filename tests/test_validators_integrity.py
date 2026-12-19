import copy
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from synthgen.config import load_config
from synthgen.engine import generate_dataset
from synthgen.validators import ValidationReport, validate_integrity

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"


@pytest.fixture(scope="module")
def clean():
    return generate_dataset(load_config(EXAMPLE))


@pytest.fixture()
def ds(clean):
    return copy.deepcopy(clean)


def messages(findings):
    return " | ".join(str(f) for f in findings)


def test_clean_dataset_has_no_findings(clean):
    assert validate_integrity(clean) == []


def test_wrong_row_count_is_reported(ds):
    ds.tables["offices"].rows.pop()
    assert "has 5 rows, expected 6" in messages(validate_integrity(ds))


def test_null_in_not_null_column(ds):
    ds.tables["clients"].rows[3]["name"] = None
    findings = validate_integrity(ds)
    assert any("NOT NULL" in f.message and f.rows == (4,) for f in findings)


def test_text_too_long_and_decimal_overflow(ds):
    ds.tables["offices"].rows[0]["country"] = "TOOLONG"
    ds.tables["rate_cards"].rows[0]["hourly_rate"] = Decimal("1" * 12)
    text = messages(validate_integrity(ds))
    assert "longer than 2" in text
    assert "does not fit DECIMAL(10,2)" in text


def test_wrong_python_type_is_reported(ds):
    ds.tables["matters"].rows[0]["opened_on"] = "2020-01-01"
    ds.tables["clients"].rows[0]["client_id"] = "x"
    text = messages(validate_integrity(ds))
    assert "wrong for DATE" in text
    assert "wrong for INT" in text


def test_integer_out_of_type_range(ds):
    ds.tables["client_contacts"].rows[0]["contact_id"] = 2**40
    assert "outside the range of INT" in messages(validate_integrity(ds))


def test_duplicate_primary_and_unique_keys(ds):
    ds.tables["clients"].rows[1]["client_id"] = ds.tables["clients"].rows[0]["client_id"]
    ds.tables["clients"].rows[2]["client_number"] = ds.tables["clients"].rows[0]["client_number"]
    text = messages(validate_integrity(ds))
    assert "duplicate key (client_id)" in text
    assert "duplicate key (client_number)" in text


def test_dangling_foreign_key(ds):
    ds.tables["client_contacts"].rows[0]["client_id"] = 999999
    findings = validate_integrity(ds)
    assert any("no matching row in clients" in f.message and f.table == "client_contacts"
               for f in findings)


def test_dangling_composite_foreign_key(ds):
    ds.tables["time_entries"].rows[0]["timekeeper_id"] = 999999
    assert "fk_time_entries_mt" in messages(validate_integrity(ds))


def test_null_foreign_key_is_allowed(ds):
    ds.tables["time_entries"].rows[0]["invoice_line_id"] = None
    assert validate_integrity(ds) == []


def test_ddl_check_violation(ds):
    ds.tables["clients"].rows[0]["status"] = "weird"
    ds.tables["matters"].rows[0]["closed_on"] = dt.date(1990, 1, 1)
    text = messages(validate_integrity(ds))
    assert "violates CHECK ck_clients_status" in text
    assert "violates CHECK ck_matters_dates" in text


def test_repeated_problems_are_grouped_with_counts(ds):
    for row in ds.tables["clients"].rows[:30]:
        row["status"] = "weird"
    findings = [f for f in validate_integrity(ds) if "ck_clients_status" in f.message]
    assert len(findings) == 1
    assert findings[0].count == 30
    assert len(findings[0].rows) == 5


def test_report_summary_and_pass_flag(ds):
    report = ValidationReport()
    report.extend("integrity", validate_integrity(ds))
    assert report.passed
    ds.tables["clients"].rows[0]["name"] = None
    report = ValidationReport()
    report.extend("integrity", validate_integrity(ds))
    assert not report.passed
    assert report.summary()["integrity"]["errors"] >= 1
