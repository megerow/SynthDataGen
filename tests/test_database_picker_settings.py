"""The locked setting for the SQL database drop-down: off unless a prefix is set, and validated."""

import pytest

from synthgen.safety import SafetyError, load_safety


def write_safety(tmp_path, monkeypatch, text):
    base = tmp_path / "safety"
    base.mkdir(exist_ok=True)
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(text, encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))


def test_it_is_off_when_nothing_is_said(tmp_path, monkeypatch):
    write_safety(tmp_path, monkeypatch, "{}\n")
    picker = load_safety().db_picker
    assert picker.prefix == "" and picker.enabled is False


def test_a_prefix_turns_it_on(tmp_path, monkeypatch):
    write_safety(tmp_path, monkeypatch, "sql_database_prefix: synth-\n")
    picker = load_safety().db_picker
    assert picker.prefix == "synth-" and picker.enabled is True


@pytest.mark.parametrize("text", [
    "sql_database_prefix: 'bad prefix!'\n",
    "sql_database_prefix: 12\n",
    "sql_database_prefix: master\n",
    "sql_database_prefix: a\n",
])
def test_a_bad_prefix_is_refused_with_the_setting_named(tmp_path, monkeypatch, text):
    write_safety(tmp_path, monkeypatch, text)
    with pytest.raises(SafetyError, match="sql_database_prefix"):
        load_safety()


def test_the_shipped_settings_leave_it_off(monkeypatch):
    monkeypatch.delenv("SYNTHGEN_SAFETY_DIR", raising=False)
    assert load_safety().db_picker.enabled is False
