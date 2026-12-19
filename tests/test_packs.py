import json
import re
import textwrap
from pathlib import Path

import pytest

from synthgen.audit import build_manifest
from synthgen.cli import main
from synthgen.config import check_config, load_config
from synthgen.engine import generate_dataset
from synthgen.packs import PackError, load_pack, load_packs
from synthgen.safety import load_safety
from synthgen.validators import run_validators

PATENTS = Path(__file__).parent.parent / "examples" / "patents"


def write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


GOOD = """\
    name: demo
    templates:
      greeting:
        start: "<hello> <name>."
        rules:
          hello: [Welcome, Greetings]
          name: [Alpha, Beta, Gamma]
    patterns:
      case_ref: "XX-{n:05d}"
    """


# --- loading and checking a pack ----------------------------


def test_a_valid_pack_loads_its_templates_and_patterns(tmp_path):
    pack = load_pack(write(tmp_path, "p.yaml", GOOD), load_safety())
    assert pack.name == "demo" and set(pack.grammars) == {"greeting"}
    assert pack.patterns == {"case_ref": "XX-{n:05d}"}


@pytest.mark.parametrize(("body", "message"), [
    ("name: p\ntemplates: {t: {start: '<x>', rules: {y: [a]}}}\n", "<x>, which is not defined"),
    ("name: p\ntemplates: {t: {start: '<a>', rules: {a: ['<a> again']}}}\n", "never finishes"),
    ("name: p\ntemplates: {generic: {start: x, rules: {x: [a]}}}\n", "built-in template"),
    ("name: p\npatterns: {n: 'FIXED'}\n", "no {n} counter"),
    ("name: p\npatterns: {n: '{oops}'}\n", "not a valid format"),
    ("name: p\nextra: 1\n", "extra"),
    ("name: 9bad\n", "does not match"),
    ("templates: {}\n", "'name' is a required property"),
    ("- not a mapping\n", "must be a mapping"),
])
def test_invalid_packs_are_rejected_with_a_clear_message(tmp_path, body, message):
    with pytest.raises(PackError, match=re.escape(message)):
        load_pack(write(tmp_path, "p.yaml", body), load_safety())


def test_unreadable_files_are_reported(tmp_path):
    with pytest.raises(PackError, match="cannot read pack"):
        load_pack(tmp_path / "missing.yaml", load_safety())
    with pytest.raises(PackError, match="cannot read pack"):
        load_pack(write(tmp_path, "bad.yaml", "name: [unclosed\n"), load_safety())


def test_two_packs_cannot_define_the_same_name(tmp_path):
    a = write(tmp_path, "a.yaml", GOOD)
    b = write(tmp_path, "b.yaml", GOOD.replace("name: demo", "name: other"))
    with pytest.raises(PackError, match="already defined by another pack"):
        load_packs([a, b], load_safety())


# --- the same safety checks as built-in data ----------------------------


def denylist(tmp_path, *terms):
    base = tmp_path / "safety"
    base.mkdir(exist_ok=True)
    (base / "denylist.txt").write_text("\n".join(terms) + "\n", encoding="utf-8")
    return base


def test_a_word_in_the_pack_that_is_on_the_denylist_is_refused_without_echoing_it(tmp_path,
                                                                                monkeypatch):
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(denylist(tmp_path, "Gamma")))
    with pytest.raises(PackError) as exc:
        load_pack(write(tmp_path, "p.yaml", GOOD), load_safety())
    assert "denylist.txt:1" in str(exc.value) and "Gamma" not in str(exc.value)


def test_text_that_only_appears_after_rendering_is_checked_too(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(denylist(tmp_path, "welcome alpha")))
    with pytest.raises(PackError, match="matches the safety checks"):
        load_pack(write(tmp_path, "p.yaml", GOOD), load_safety())


def test_identifier_patterns_are_checked(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(denylist(tmp_path, "XX-00001")))
    with pytest.raises(PackError, match="matches the safety checks"):
        load_pack(write(tmp_path, "p.yaml", GOOD), load_safety())


def test_real_looking_identifiers_in_a_pack_are_refused(tmp_path):
    body = "name: p\ntemplates: {t: {start: '<x>', rules: {x: ['write to bob@realcorp.com']}}}\n"
    with pytest.raises(PackError, match="email-domain"):
        load_pack(write(tmp_path, "p.yaml", body), load_safety())
    ssn = "name: p\npatterns: {id: '{n:03d}-12-3456'}\n"
    with pytest.raises(PackError, match="ssn-like"):
        load_pack(write(tmp_path, "q.yaml", ssn), load_safety())


# --- using a pack from a config ----------------------------


def project(tmp_path, columns, pack_text=GOOD, packs="[p.yaml]"):
    (tmp_path / "s.sql").write_text(
        "CREATE TABLE t (id INT NOT NULL PRIMARY KEY, code VARCHAR(20) NOT NULL, "
        "note NVARCHAR(100) NULL);", encoding="utf-8")
    write(tmp_path, "p.yaml", pack_text)
    (tmp_path / "c.yaml").write_text(
        f"version: 1\nseed: 1\nschema: {{ddl: s.sql}}\npacks: {packs}\nvolumes: {{t: 30}}\n"
        f"tables:\n  t:\n    columns:\n{textwrap.indent(textwrap.dedent(columns), '      ')}",
        encoding="utf-8")
    return tmp_path / "c.yaml"


COLUMNS = """\
code: {generator: pattern, ref: case_ref}
note: {generator: text, template: greeting}
"""


def errors(path):
    _, issues = check_config(path)
    return " | ".join(i.message for i in issues if i.severity == "error")


def test_pack_templates_and_patterns_drive_generation(tmp_path):
    ds = generate_dataset(load_config(project(tmp_path, COLUMNS)))
    rows = ds.tables["t"].rows
    assert [r["code"] for r in rows[:3]] == ["XX-00001", "XX-00002", "XX-00003"]
    assert all(re.fullmatch(r"(Welcome|Greetings) (Alpha|Beta|Gamma)\.", r["note"])
               for r in rows if r["note"])
    assert run_validators(ds).passed


def test_the_manifest_lists_the_packs_with_a_content_hash(tmp_path):
    config = load_config(project(tmp_path, COLUMNS))
    ds = generate_dataset(config)
    manifest = build_manifest(ds, run_validators(ds), load_safety())
    pack = manifest["packs"][0]
    assert pack["name"] == "demo" and pack["templates"] == ["greeting"]
    assert pack["patterns"] == ["case_ref"] and len(pack["sha256"]) == 64


def test_unknown_template_error_lists_pack_templates_too(tmp_path):
    path = project(tmp_path, "note: {generator: text, template: nope}\n")
    message = errors(path)
    assert "unknown text template 'nope'" in message and "greeting" in message


def test_pattern_needs_exactly_one_of_pattern_or_ref(tmp_path):
    assert "exactly one of" in errors(project(tmp_path, "code: {generator: pattern}\n"))
    both = "code: {generator: pattern, pattern: 'A-{n}', ref: case_ref}\n"
    assert "exactly one of" in errors(project(tmp_path, both))
    assert "unknown pattern 'nope'" in errors(project(tmp_path,
                                                      "code: {generator: pattern, ref: nope}\n"))


def test_a_missing_or_invalid_pack_file_is_reported_with_its_line(tmp_path):
    path = project(tmp_path, COLUMNS, packs="[missing.yaml]")
    _, issues = check_config(path)
    assert any("pack file not found: missing.yaml" in i.message and i.line == 4 for i in issues)
    bad = project(tmp_path, COLUMNS, pack_text="name: p\npatterns: {x: FIXED}\n")
    assert "no {n} counter" in errors(bad)


def test_without_the_pack_the_names_do_not_exist(tmp_path):
    path = project(tmp_path, COLUMNS, packs="[]")
    message = errors(path)
    assert "unknown pattern 'case_ref'" in message and "unknown text template 'greeting'" in message


# --- the shipped patents example ----------------------------


@pytest.fixture(scope="module")
def patents():
    return generate_dataset(load_config(PATENTS / "config.yaml"))


def test_patents_example_validates_cleanly(patents):
    report = run_validators(patents)
    assert report.passed, [str(f) for f in report.errors]


def test_patents_example_uses_its_pack(patents):
    rows = patents.tables["applications"].rows
    assert all(re.fullmatch(r"FX-\d{7}", r["application_number"]) for r in rows)
    assert patents.tables["applicants"].rows[0]["legal_name"].split()[0] in {
        "Quantavex", "Heliodyne", "Marbrook", "Tessaral", "Norvane", "Calderon-Vale", "Optrix",
        "Solvane", "Brightmoor", "Kelvara", "Ironmere", "Zephyra", "Lumenfield", "Dravik"}


def test_patents_example_dates_and_counts_are_coherent(patents):
    claims = {}
    for c in patents.tables["claims"].rows:
        claims[c["application_id"]] = claims.get(c["application_id"], 0) + 1
    for app in patents.tables["applications"].rows:
        assert app["claim_count"] == claims.get(app["application_id"], 0)
        if app["publication_date"]:
            assert 540 <= (app["publication_date"] - app["filing_date"]).days <= 560
        assert (app["grant_date"] is not None) == (app["status"] == "granted")


def test_patents_example_is_independent_of_the_legal_example(patents):
    assert "matters" not in patents.tables and "claims" in patents.tables


def test_cli_validates_and_generates_the_patents_example(tmp_path, capsys):
    assert main(["validate-config", str(PATENTS / "config.yaml")]) == 0
    out = tmp_path / "out"
    assert main(["generate", str(PATENTS / "config.yaml"), "--out", str(out),
                 "--preset", "demo"]) == 0
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["packs"][0]["name"] == "patents" and manifest["preset"]["name"] == "demo"
