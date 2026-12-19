import json
import textwrap
from pathlib import Path

import pytest

from synthgen.audit import build_manifest
from synthgen.cli import main
from synthgen.config import check_config, load_config
from synthgen.config.presets import PresetError, apply_preset
from synthgen.engine import generate_dataset
from synthgen.safety import load_safety
from synthgen.validators import run_validators

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"


@pytest.fixture(scope="module")
def config():
    return load_config(EXAMPLE)


def test_scaling_multiplies_every_table_and_keeps_empty_ones_empty(config):
    scaled, applied = apply_preset(config, "demo")
    for table in config.schema.tables:
        assert scaled.volume_for(table) == max(1, round(config.volume_for(table) * 0.1))
    assert applied["rows_after"] < applied["rows_before"] / 5
    assert applied["name"] == "demo" and applied["volume_scale"] == 0.1


def test_a_preset_can_change_seed_and_edge_rate_and_nothing_else(config):
    changed, _ = apply_preset(config, "load-test")
    assert changed.seed == 777 and changed.volume_for("clients") == 1000
    demo, _ = apply_preset(config, "demo")
    assert demo.edge_cases["rate"] == 0.02
    assert demo.edge_cases["kinds"] == config.edge_cases["kinds"]
    for result in (changed, demo):
        assert result.tables == config.tables and result.rules == config.rules
        assert result.distributions == config.distributions and result.safety == config.safety
        assert result.schema is config.schema


def test_exact_volumes_win_over_scaling(config):
    changed, applied = apply_preset(config, "one-big-client")
    assert changed.volume_for("clients") == 1
    assert changed.volume_for("matters") == config.volume_for("matters")
    assert applied["volumes"] == {"clients": 1}


def test_applying_a_preset_does_not_modify_the_original_config(config):
    before = (config.seed, dict(config.volumes), dict(config.edge_cases))
    apply_preset(config, "demo")
    apply_preset(config, "load-test")
    assert (config.seed, dict(config.volumes), dict(config.edge_cases)) == before


def test_unknown_preset_lists_the_available_ones(config):
    with pytest.raises(PresetError, match="available: demo, load-test, one-big-client"):
        apply_preset(config, "nope")


def test_default_volume_is_scaled_too(tmp_path):
    (tmp_path / "s.sql").write_text(
        "CREATE TABLE a (id INT NOT NULL PRIMARY KEY);\n"
        "CREATE TABLE b (id INT NOT NULL PRIMARY KEY);", encoding="utf-8")
    (tmp_path / "c.yaml").write_text(textwrap.dedent("""\
        version: 1
        seed: 1
        schema: {ddl: s.sql}
        default_volume: 100
        volumes: {a: 40}
        presets: {half: {volume_scale: 0.5}}
        """), encoding="utf-8")
    scaled, _ = apply_preset(load_config(tmp_path / "c.yaml"), "half")
    assert scaled.volume_for("a") == 20 and scaled.volume_for("b") == 50


def test_scaled_down_data_is_still_valid_and_smaller(config):
    demo, _ = apply_preset(config, "demo")
    dataset = generate_dataset(demo)
    assert dataset.row_counts()["time_entries"] == 1200
    assert run_validators(dataset).passed


def test_every_preset_in_the_example_generates_valid_data(config):
    for name in config.presets:
        if name == "load-test":
            continue  # five times the size: exercised by the benchmark, not on every test run
        applied, _ = apply_preset(config, name)
        report = run_validators(generate_dataset(applied))
        assert report.passed, (name, [str(f) for f in report.errors])


def test_the_manifest_records_the_preset(config):
    demo, applied = apply_preset(config, "demo")
    dataset = generate_dataset(demo)
    dataset.preset = applied
    manifest = build_manifest(dataset, run_validators(dataset), load_safety())
    assert manifest["preset"]["name"] == "demo" and manifest["preset"]["volume_scale"] == 0.1
    assert manifest["row_counts"]["clients"] == 20
    assert build_manifest(generate_dataset(demo), run_validators(dataset),
                          load_safety())["preset"] is None


# --- validate-config --------------------------------------------------------------------------


def test_preset_with_an_unknown_table_or_a_bad_scale_is_rejected(tmp_path):
    (tmp_path / "s.sql").write_text("CREATE TABLE a (id INT NOT NULL PRIMARY KEY);",
                                    encoding="utf-8")
    base = "version: 1\nseed: 1\nschema: {ddl: s.sql}\nvolumes: {a: 5}\n"
    path = tmp_path / "c.yaml"
    path.write_text(base + "presets: {p: {volumes: {ghost: 3}}}\n", encoding="utf-8")
    _, issues = check_config(path)
    assert any("unknown table 'ghost'" in i.message for i in issues)
    path.write_text(base + "presets: {p: {volume_scale: 0}}\n", encoding="utf-8")
    _, issues = check_config(path)
    assert any(i.severity == "error" for i in issues)
    path.write_text(base + "presets: {p: {surprise: 1}}\n", encoding="utf-8")
    _, issues = check_config(path)
    assert any("unknown setting 'surprise'" in i.message for i in issues)


# --- CLI --------------------------------------------------------------------------------------


def test_cli_generate_with_a_preset_writes_a_smaller_dataset_and_records_it(tmp_path, capsys):
    out = tmp_path / "demo"
    assert main(["generate", str(EXAMPLE), "--preset", "demo", "--out", str(out)]) == 0
    assert (out / "csv" / "clients.csv").read_text(encoding="utf-8").count("\n") == 21
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["preset"]["name"] == "demo"
    assert manifest["row_counts"]["time_entries"] == 1200


def test_cli_unknown_preset_is_a_clean_error(capsys):
    assert main(["validate", str(EXAMPLE), "--preset", "nope"]) == 1
    assert "unknown preset 'nope'" in capsys.readouterr().err


def test_cli_summarize_and_validate_accept_presets(capsys):
    assert main(["validate", str(EXAMPLE), "--preset", "demo"]) == 0
    assert main(["summarize", str(EXAMPLE), "--preset", "demo", "--rows", "1"]) == 0
    assert "== clients: 20 rows" in capsys.readouterr().out
