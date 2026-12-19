import copy
import json
from pathlib import Path

import pytest

from synthgen.cli import main
from synthgen.config import load_config
from synthgen.engine import generate_dataset
from synthgen.safety import load_safety
from synthgen.summary import render_text, summarize

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"


@pytest.fixture(scope="module")
def dataset():
    return generate_dataset(load_config(EXAMPLE))


@pytest.fixture(scope="module")
def summary(dataset):
    return summarize(dataset, rows=4, safety=load_safety())


def test_every_table_reports_counts_and_samples(summary, dataset):
    assert set(summary["tables"]) == set(dataset.tables)
    clients = summary["tables"]["clients"]
    assert clients["rows"] == 200 and len(clients["first"]) == 4 and len(clients["random"]) == 4
    assert clients["first"][0]["client_id"] == 1
    assert set(clients["first"][0]) == set(dataset.tables["clients"].columns)


def test_values_are_json_safe(summary):
    text = json.dumps(summary)
    assert "Decimal(" not in text and "datetime.date" not in text
    entry = summary["tables"]["time_entries"]["first"][0]
    assert isinstance(entry["hours"], str) and entry["work_date"].count("-") == 2


def test_random_samples_are_seeded_and_resampling_changes_them(dataset):
    a = summarize(dataset, rows=5, safety=load_safety())
    b = summarize(dataset, rows=5, safety=load_safety())
    c = summarize(dataset, rows=5, sample_seed=999, safety=load_safety())
    assert a == b
    assert a["tables"]["clients"]["random"] != c["tables"]["clients"]["random"]
    assert a["tables"]["clients"]["first"] == c["tables"]["clients"]["first"]
    assert c["sample_seed"] == 999 and c["seed"] == a["seed"]


def test_small_tables_return_what_exists(dataset):
    offices = summarize(dataset, rows=50, safety=load_safety())["tables"]["offices"]
    assert len(offices["first"]) == len(offices["random"]) == 6


def test_configured_distributions_are_shown_beside_what_was_generated(summary):
    hours = next(d for d in summary["distributions"] if d["column"] == "time_entries.hours")
    assert hours["distribution"] == "hours_per_entry"
    assert hours["median_expected"] == pytest.approx(1.2, abs=0.01)
    assert hours["median_observed"] == pytest.approx(1.2, abs=0.3)
    assert hours["p90_observed"] == pytest.approx(hours["p90_expected"], rel=0.25)


def test_choice_weights_and_null_shares_are_compared(summary):
    status = next(c for c in summary["choices"] if c["column"] == "clients.status")
    shares = {v["value"]: v for v in status["values"]}
    assert shares["active"]["configured"] == pytest.approx(0.7)
    assert abs(shares["active"]["observed"] - 0.7) < 0.15
    closed = next(n for n in summary["nulls"] if n["column"] == "clients.closed_on")
    assert closed["configured"] == 0.8 and abs(closed["observed"] - 0.8) < 0.1


def test_text_samples_carry_a_leak_check_status(summary):
    columns = {t["column"]: t for t in summary["text"]}
    assert "time_entries.narrative" in columns
    samples = columns["time_entries.narrative"]["samples"]
    assert samples and all(s["leak_check"] == "ok" and s["text"] for s in samples)


def test_flagged_text_is_withheld_and_the_term_is_never_echoed(dataset, tmp_path, monkeypatch):
    base = tmp_path / "safety"
    base.mkdir()
    secret = "Review and analyze"  # appears in many generated narratives
    (base / "denylist.txt").write_text(secret + "\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    result = summarize(dataset, rows=50, safety=load_safety())
    samples = next(t for t in result["text"]
                   if t["column"] == "time_entries.narrative")["samples"]
    flagged = [s for s in samples if s["leak_check"] == "flagged"]
    assert flagged
    for sample in flagged:
        assert sample["text"] is None and sample["matches"] == ["denylist.txt:1"]
    assert secret.lower() not in json.dumps(flagged).lower()


def test_text_view_is_readable(summary):
    text = render_text(summary)
    assert "== clients: 200 rows" in text and "first" in text and "random" in text
    assert "== distributions: configured vs generated" in text
    assert "== text samples: time_entries.narrative" in text and "[ok]" in text


def test_summary_of_a_dataset_does_not_change_it(dataset):
    before = copy.deepcopy(dataset.tables["clients"].rows)
    summarize(dataset, rows=10, safety=load_safety())
    assert dataset.tables["clients"].rows == before


def test_cli_prints_text_and_json(capsys):
    assert main(["summarize", str(EXAMPLE), "--rows", "2"]) == 0
    out = capsys.readouterr().out
    assert "== clients: 200 rows" in out
    assert out.rstrip().endswith("(see `synthgen validate` for details)")
    assert main(["summarize", str(EXAMPLE), "--rows", "1", "--json", "--sample-seed", "5"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["sample_seed"] == 5 and data["validation"]["passed"] is True
    assert main(["summarize", "missing.yaml"]) == 1
