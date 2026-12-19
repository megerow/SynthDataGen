import copy
import datetime as dt
import json
import shutil
from pathlib import Path

import pytest

from synthgen import __version__
from synthgen.audit import (
    build_manifest,
    dataset_fingerprint,
    record_target,
    write_manifest,
)
from synthgen.config import load_config
from synthgen.engine import generate_dataset
from synthgen.safety import load_safety
from synthgen.validators import run_validators

ROOT = Path(__file__).parent.parent
EXAMPLE_DIR = ROOT / "examples" / "legal_schema"


@pytest.fixture(scope="module")
def made():
    config = load_config(EXAMPLE_DIR / "config.yaml")
    dataset = generate_dataset(config)
    safety = load_safety()
    return dataset, run_validators(dataset, safety), safety


def test_manifest_records_provenance(made):
    dataset, report, safety = made
    when = dt.datetime(2026, 11, 12, 15, 0, 0, tzinfo=dt.UTC)
    m = build_manifest(dataset, report, safety, now=when)
    assert m["manifest_version"] == 1
    assert m["created_utc"] == "2026-11-12T15:00:00Z"
    assert m["tool"]["version"] == __version__
    assert m["config"]["seed"] == 20261112
    assert m["config"]["file"] == "config.yaml"
    assert len(m["config"]["sha256"]) == 64 and len(m["config"]["ddl_sha256"]) == 64
    assert m["row_counts"]["time_entries"] == 12000
    assert m["validation"]["passed"] is True
    assert set(m["validation"]["summary"]) == {
        "integrity", "rules", "cross-table", "distribution", "leak", "pools"}
    assert m["safety"]["default_source"] is True
    assert m["pools"] == [] and m["preset"] is None and m["target"] is None
    assert m["edge_cases"]["total"] == sum(m["edge_cases"]["by_kind"].values()) > 0


def test_manifest_is_json_serializable_and_has_no_full_paths(made, tmp_path):
    dataset, report, safety = made
    path = write_manifest(build_manifest(dataset, report, safety), tmp_path / "out" / "m.json")
    text = path.read_text(encoding="utf-8")
    data = json.loads(text)
    assert data["config"]["file"] == "config.yaml"
    assert str(ROOT) not in text  # file names only, never local directory paths


def test_image_version_comes_from_environment(made, monkeypatch):
    dataset, report, safety = made
    monkeypatch.setenv("SYNTHGEN_IMAGE_VERSION", "0.1.0-test")
    assert build_manifest(dataset, report, safety)["tool"]["image_version"] == "0.1.0-test"


def test_fingerprint_is_stable_and_detects_any_change(made):
    dataset, _, _ = made
    again = generate_dataset(dataset.config)
    assert dataset_fingerprint(dataset) == dataset_fingerprint(again)
    changed = copy.deepcopy(dataset)
    changed.tables["offices"].rows[0]["city"] += "x"
    assert dataset_fingerprint(changed) != dataset_fingerprint(dataset)


def test_fingerprint_differs_for_another_seed(made):
    dataset, _, _ = made
    other = load_config(EXAMPLE_DIR / "config.yaml")
    other.seed += 1
    assert dataset_fingerprint(generate_dataset(other)) != dataset_fingerprint(dataset)


def test_config_hash_tracks_file_contents(made, tmp_path):
    dataset, report, safety = made
    work = tmp_path / "proj"
    shutil.copytree(EXAMPLE_DIR, work)
    base = load_config(work / "config.yaml")
    first = build_manifest(generate_dataset(base), report, safety)["config"]["sha256"]
    (work / "config.yaml").write_text(
        (work / "config.yaml").read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
    second = build_manifest(generate_dataset(load_config(work / "config.yaml")),
                            report, safety)["config"]["sha256"]
    assert first != second


def test_failed_validation_is_recorded_without_data_values(made):
    dataset, _, safety = made
    bad = copy.deepcopy(dataset)
    bad.tables["clients"].rows[0]["name"] = None
    report = run_validators(bad, safety)
    m = build_manifest(bad, report, safety)
    assert m["validation"]["passed"] is False
    assert m["validation"]["summary"]["integrity"]["errors"] >= 1
    assert any("NOT NULL" in f for f in m["validation"]["findings"])


def test_non_default_safety_source_is_recorded(made, tmp_path, monkeypatch):
    dataset, report, _ = made
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("Sometermhere\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    m = build_manifest(dataset, report, load_safety())
    assert m["safety"]["default_source"] is False
    assert m["safety"]["denylist_entries"] == 1
    assert "sometermhere" not in json.dumps(m).lower()


def test_record_target_and_atomic_write(made, tmp_path):
    dataset, report, safety = made
    m = build_manifest(dataset, report, safety)
    record_target(m, "sqlite", file="dev.db")
    path = write_manifest(m, tmp_path / "m.json")
    assert json.loads(path.read_text(encoding="utf-8"))["target"] == {
        "type": "sqlite", "file": "dev.db"}
    assert [p.name for p in tmp_path.iterdir()] == ["m.json"]  # no temp files left behind
