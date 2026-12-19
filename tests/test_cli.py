import pytest

from synthgen import __version__
from synthgen.cli import main


def test_version_flag_prints_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_no_command_prints_help_and_succeeds(capsys):
    assert main([]) == 0
    assert "synthgen" in capsys.readouterr().out


def test_validate_config_ok_on_example(capsys):
    from pathlib import Path

    example = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"
    assert main(["validate-config", str(example)]) == 0
    assert capsys.readouterr().out.startswith("OK:")


def test_validate_config_fails_with_located_errors(tmp_path, capsys):
    (tmp_path / "schema.sql").write_text("CREATE TABLE t (id INT NOT NULL PRIMARY KEY);")
    cfg = tmp_path / "c.yaml"
    cfg.write_text("version: 1\nseed: 1\nschema: {ddl: schema.sql}\nvolumes: {t: 1}\nbad: 1\n")
    assert main(["validate-config", str(cfg)]) == 1
    err = capsys.readouterr().err
    assert "c.yaml:5: error: unknown setting 'bad'" in err
    assert "FAILED: 1 error(s)" in err


def test_validate_config_missing_file(tmp_path, capsys):
    assert main(["validate-config", str(tmp_path / "nope.yaml")]) == 1
    assert "cannot read file" in capsys.readouterr().err


def test_validate_config_strict_fails_on_warnings(tmp_path, capsys):
    (tmp_path / "schema.sql").write_text(
        "CREATE TABLE t (id INT NOT NULL PRIMARY KEY);\nCREATE VIEW v AS SELECT id FROM t;")
    cfg = tmp_path / "c.yaml"
    cfg.write_text("version: 1\nseed: 1\nschema: {ddl: schema.sql}\nvolumes: {t: 1}\n")
    assert main(["validate-config", str(cfg)]) == 0
    assert main(["validate-config", "--strict", str(cfg)]) == 1


def test_config_schema_prints_valid_json(capsys):
    import json

    assert main(["config-schema"]) == 0
    assert json.loads(capsys.readouterr().out)["title"] == "SynthDataGen config"
