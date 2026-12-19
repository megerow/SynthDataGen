import copy
import textwrap
from pathlib import Path

import pytest

from synthgen.config import load_config
from synthgen.engine import generate_dataset
from synthgen.safety import (
    ENV_SAFETY_DIR,
    SafetyError,
    SafetySettings,
    is_reserved_domain,
    load_safety,
    tokens,
)
from synthgen.validators import run_validators, validate_leaks

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"


def settings(tmp_path, body, name="denylist.txt"):
    f = tmp_path / name
    f.write_text(textwrap.dedent(body), encoding="utf-8")
    return load_safety([f])


def refs(s, text):
    return [h.ref for h in s.find(text)]


# --- normalization and matching -------------------------------------------


def test_tokens_ignore_case_accents_and_punctuation():
    assert tokens("O'Neil & Söns, Ltd.") == ("o", "neil", "sons", "ltd")
    assert tokens("MÜLLER-Åström") == ("muller", "astrom")


def test_term_matches_whole_words_only(tmp_path):
    s = settings(tmp_path, "Acme\n")
    assert refs(s, "We act for ACME today") == ["denylist.txt:1"]
    assert refs(s, "Acmed and Acmeville") == []
    assert refs(s, "the acme-corp matter") == ["denylist.txt:1"]  # whole word inside hyphen


def test_multiword_terms_match_across_punctuation_and_accents(tmp_path):
    s = settings(tmp_path, "Brelmont Söns Holdings\n")
    assert refs(s, "BRELMONT, Sons & Holdings") == ["denylist.txt:1"]  # '&' is not a word
    assert refs(s, "brelmont sons holdings") == ["denylist.txt:1"]
    assert refs(s, "Brelmont and Sons Holdings") == []  # an extra word breaks the phrase
    assert refs(s, "Brelmont  Sons\nHoldings Ltd") == ["denylist.txt:1"]


def test_regex_entries_and_comments_and_blank_lines(tmp_path):
    s = settings(tmp_path, """
        # a comment

        re:\\b\\d{5}-\\d{4}\\b
        Zorvane
        """)
    assert s.entry_count == 2
    assert refs(s, "client 12345-6789 here") == ["denylist.txt:4"]
    assert refs(s, "zorvane") == ["denylist.txt:5"]


def test_each_hit_reported_once_per_entry(tmp_path):
    s = settings(tmp_path, "Acme\n")
    assert refs(s, "acme acme ACME") == ["denylist.txt:1"]


def test_builtin_rules_catch_real_looking_identifiers():
    s = load_safety()
    assert refs(s, "mail bob@gmail.com now") == ["builtin:email-domain"]
    assert refs(s, "call (212) 555-0142") == []           # fictional range
    assert refs(s, "call (212) 555-0242") == ["builtin:phone-number"]
    assert refs(s, "call 212-867-5309") == ["builtin:phone-number"]
    assert refs(s, "ssn 123-45-6789") == ["builtin:ssn-like"]
    assert refs(s, "x@example.com and y@mail.example.org and z@a.test") == []
    assert refs(s, "dated 2020-01-02 invoice INV-0000012 for 12345.67") == []


def test_invalid_entries_fail_loudly(tmp_path):
    with pytest.raises(SafetyError, match="invalid regular expression"):
        settings(tmp_path, "re:(\n")
    with pytest.raises(SafetyError, match="no letters or digits"):
        settings(tmp_path, "---\n")
    with pytest.raises(SafetyError, match="cannot read denylist"):
        load_safety([tmp_path / "missing.txt"])


# --- locked settings ------------------------------------------------------


def test_bundled_defaults_load_and_are_the_default_source():
    # The shipped file may carry the owner's own settings (a permitted server, approvers), so this
    # checks only that it loads and is the source used; the "locked unless said otherwise" rules
    # are checked against an empty settings file, below.
    s = load_safety()
    assert s.is_default_source
    assert "llama3*" in s.ollama_model_patterns


def test_a_setting_nobody_mentions_is_locked_down(tmp_path, monkeypatch):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text("{}\n", encoding="utf-8")
    monkeypatch.setenv(ENV_SAFETY_DIR, str(base))
    s = load_safety()
    assert s.sql_hosts == () and s.trust_cert_hosts == () and s.approvers == ()
    assert s.approver_groups == ()
    assert s.sql_authentication is False and s.windows_authentication is False
    assert s.allow_empty_tables is False and s.protected_tables == ()
    assert s.assistant.enabled is False


def test_extra_files_only_add_and_never_replace_base_entries(tmp_path):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("BaseTerm\n", encoding="utf-8")
    extra = tmp_path / "extra.txt"
    extra.write_text("ExtraTerm\n", encoding="utf-8")
    import os
    os.environ[ENV_SAFETY_DIR] = str(base)
    try:
        s = load_safety([extra])
    finally:
        del os.environ[ENV_SAFETY_DIR]
    assert refs(s, "baseterm") == ["denylist.txt:1"]
    assert refs(s, "extraterm") == ["extra.txt:1"]
    assert not s.is_default_source


def test_empty_extra_file_cannot_remove_base_entries(tmp_path):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("BaseTerm\n", encoding="utf-8")
    empty = tmp_path / "empty.txt"
    empty.write_text("", encoding="utf-8")
    import os
    os.environ[ENV_SAFETY_DIR] = str(base)
    try:
        s = load_safety([empty])
    finally:
        del os.environ[ENV_SAFETY_DIR]
    assert refs(s, "baseterm")


def test_missing_safety_directory_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_SAFETY_DIR, str(tmp_path / "nope"))
    with pytest.raises(SafetyError, match="refusing to run"):
        load_safety()
    (tmp_path / "empty_dir").mkdir()
    monkeypatch.setenv(ENV_SAFETY_DIR, str(tmp_path / "empty_dir"))
    with pytest.raises(SafetyError, match="refusing to run"):
        load_safety()


def test_safety_directory_can_set_allowlists(tmp_path, monkeypatch):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(
        "sql_server_allowlist: [sandbox-sql.example.test]\nollama_model_patterns: ['llama3*']\n",
        encoding="utf-8")
    monkeypatch.setenv(ENV_SAFETY_DIR, str(base))
    s = load_safety()
    assert s.sql_hosts == ("sandbox-sql.example.test",)


def test_fingerprint_changes_when_denylist_changes(tmp_path):
    a = settings(tmp_path, "One\n")
    b = settings(tmp_path, "One\nTwo\n")
    assert a.fingerprint != b.fingerprint
    assert a.fingerprint == settings(tmp_path, "One\n").fingerprint


def test_user_config_cannot_carry_safety_overrides(tmp_path):
    # the config schema only allows additive denylist files under `safety`
    from synthgen.config import ConfigError

    (tmp_path / "s.sql").write_text("CREATE TABLE t (id INT NOT NULL PRIMARY KEY);")
    cfg = tmp_path / "c.yaml"
    cfg.write_text("version: 1\nseed: 1\nschema: {ddl: s.sql}\nvolumes: {t: 1}\n"
                   "safety: {denylist: [], disable_leak_check: true, sql_server_allowlist: [x]}\n")
    with pytest.raises(ConfigError) as exc:
        load_config(cfg)
    assert "unknown setting 'disable_leak_check'" in str(exc.value)
    assert "unknown setting 'sql_server_allowlist'" in str(exc.value)


def test_cli_has_no_flag_to_change_safety_settings():
    from synthgen.cli import build_parser

    parser = build_parser()
    help_text = parser.format_help()
    for sub in parser._subparsers._group_actions[0].choices.values():  # noqa: SLF001
        help_text += sub.format_help()
    assert "denylist" not in help_text.lower()
    assert "safety" not in help_text.lower()


def test_is_reserved_domain_import_still_available():
    assert is_reserved_domain("example.com") and not is_reserved_domain("example.com.evil.io")
    assert isinstance(load_safety(), SafetySettings)


# --- leak check on a dataset ----------------------------------------------


@pytest.fixture(scope="module")
def clean():
    return generate_dataset(load_config(EXAMPLE))


def test_clean_dataset_passes_builtin_checks(clean):
    assert validate_leaks(clean, load_safety()) == []


def test_denylist_term_in_a_cell_fails_without_echoing_it(clean, tmp_path):
    ds = copy.deepcopy(clean)
    secret = "Peregrine Falconworks"  # deliberately outside the generator vocabulary
    ds.tables["matters"].rows[4]["description"] = f"Advising {secret} on a merger"
    s = settings(tmp_path, f"# real clients\n{secret}\n")
    findings = validate_leaks(ds, s)
    assert len(findings) == 1
    f = findings[0]
    assert f.severity == "error" and f.table == "matters" and f.column == "description"
    assert f.rows == (5,)
    assert "denylist.txt:2" in str(f)
    assert secret.lower() not in str(f).lower()
    assert "Advising" not in str(f)


def test_generated_names_that_collide_with_the_denylist_are_caught(clean, tmp_path):
    name = clean.tables["clients"].rows[0]["name"]
    s = settings(tmp_path, name + "\n")
    findings = validate_leaks(clean, s)
    assert any(f.table == "clients" and f.column == "name" for f in findings)


def test_real_looking_email_in_data_fails(clean):
    ds = copy.deepcopy(clean)
    ds.tables["client_contacts"].rows[0]["email"] = "someone@realcompany.com"
    findings = validate_leaks(ds, load_safety())
    assert findings and "built-in rule email-domain" in findings[0].message


def test_config_extra_denylist_file_is_applied(tmp_path):
    (tmp_path / "s.sql").write_text(
        "CREATE TABLE t (id INT NOT NULL PRIMARY KEY, name VARCHAR(40) NOT NULL);")
    (tmp_path / "extra.txt").write_text("Fixedname\n", encoding="utf-8")
    cfg = tmp_path / "c.yaml"
    cfg.write_text("version: 1\nseed: 1\nschema: {ddl: s.sql}\nvolumes: {t: 3}\n"
                   "tables: {t: {columns: {name: {generator: constant, value: Fixedname}}}}\n"
                   "safety: {extra_denylist_files: [extra.txt]}\n")
    report = run_validators(generate_dataset(load_config(cfg)))
    assert not report.passed
    assert report.summary()["leak"]["errors"] == 1
    assert "extra.txt:1" in str(report.errors[0])


def test_run_validators_passes_on_clean_dataset(clean):
    report = run_validators(clean)
    assert report.passed, [str(f) for f in report.errors]
    assert report.ran == ["integrity", "rules", "cross-table", "distribution", "leak", "pools"]
