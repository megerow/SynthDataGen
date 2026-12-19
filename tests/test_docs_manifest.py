"""The export manifest and `synthgen docs`: hashes, no identities, byte-identical, refusals."""

import getpass
import hashlib
import json
import re
import shutil
import socket
from pathlib import Path

import jsonschema
import pytest
import yaml

from synthgen.cli import main
from synthgen.docs.manifest import (
    MANIFEST_SCHEMA,
    SCHEMA_PATH,
    render_schema,
    schema_fingerprint,
)
from synthgen.schema import parse_ddl

EXAMPLES = Path(__file__).parent.parent / "examples"
LEGAL = EXAMPLES / "legal_schema"


@pytest.fixture()
def legal(tmp_path):
    """A copy of the legal example, so tests can change it."""
    target = tmp_path / "legal"
    shutil.copytree(LEGAL, target)
    return target


def export(config: Path, out: Path, *extra: str) -> int:
    return main(["docs", str(config), "--out", str(out), *extra])


def read_manifest(out: Path) -> dict:
    return json.loads((out / "manifest.json").read_text(encoding="utf-8"))


def test_the_export_has_every_file_and_a_valid_manifest(legal, tmp_path):
    out = tmp_path / "out"
    assert export(legal / "config.yaml", out) == 0
    manifest = read_manifest(out)
    jsonschema.validate(manifest, MANIFEST_SCHEMA)
    assert manifest["kind"] == "synthgen-docs-export" and manifest["contract_version"] == 1
    assert manifest["source"] == {"id": "example-legal", "name": "Example-Legal",
                                  "dialect": "T-SQL"}
    paths = {f["path"] for f in manifest["files"]}
    assert {"pack/schema-context.json", "pack/schema-context.md", "ontology/ontology.ttl",
            "dictionary/data-dictionary.csv", "dictionary/data-dictionary.xlsx",
            "model/data-model.md", "model/data-model.html",
            "schemas/llm-context.schema.json", "schemas/docs-manifest.schema.json"} <= paths
    assert len([p for p in paths if p.startswith("queries/")]) == 3
    for entry in manifest["files"]:
        data = (out / entry["path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == entry["sha256"] and len(data) == entry["bytes"]
    assert manifest["ids"]["tables"]["clients"] == "clients"
    assert manifest["ids"]["columns"]["clients.status"] == "clients.status"
    assert "open_matters_by_practice_group" in manifest["ids"]["examples"]
    on_disk = sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file())
    assert on_disk == sorted(paths | {"manifest.json"})


def test_two_exports_are_byte_identical_and_hold_no_identity(legal, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    assert export(legal / "config.yaml", a) == 0 and export(legal / "config.yaml", b) == 0
    for path in a.rglob("*"):
        if path.is_file():
            assert path.read_bytes() == (b / path.relative_to(a)).read_bytes(), path
    text = (a / "manifest.json").read_text(encoding="utf-8")
    assert str(tmp_path) not in text
    for leak in (getpass.getuser(), socket.gethostname(), "utc", "time", "created"):
        assert not re.search(rf"\b{re.escape(leak)}\b", text, re.IGNORECASE), leak


def test_the_schema_fingerprint_ignores_layout_but_not_structure():
    ddl = "CREATE TABLE t (id INT NOT NULL PRIMARY KEY, s VARCHAR(5) CHECK (s IN ('a','b')));"
    same = "-- a comment\nCREATE TABLE t (\n  id INT NOT NULL PRIMARY KEY,\n" \
           "  s VARCHAR(5) CHECK ((s = 'a' OR s = 'b')));\n"
    changed = ddl.replace("VARCHAR(5)", "VARCHAR(6)")
    assert schema_fingerprint(parse_ddl(ddl)) == schema_fingerprint(parse_ddl(same))
    assert schema_fingerprint(parse_ddl(ddl)) != schema_fingerprint(parse_ddl(changed))


def test_the_published_manifest_schema_is_in_sync():
    assert SCHEMA_PATH.read_text(encoding="utf-8") == render_schema(), (
        "schema/docs-manifest.schema.json is stale: run `synthgen config-schema --write`")


def test_scope_and_formats(legal, tmp_path, capsys):
    out = tmp_path / "out"
    assert export(legal / "config.yaml", out, "--around", "time_entries", "--depth", "2",
                  "--format", "llm-json,ttl") == 0
    manifest = read_manifest(out)
    assert manifest["scope"]["around"] == "time_entries" and manifest["scope"]["depth"] == 2
    assert "clients" not in manifest["scope"]["tables"]
    formats = {f["format"] for f in manifest["files"]}
    assert formats == {"llm-json", "ttl", "query", "json-schema"}
    queries = [f["path"] for f in manifest["files"] if f["format"] == "query"]
    assert queries == ["queries/hours_by_timekeeper_last_quarter.sql"]     # the others: out
    assert main(["docs", str(legal / "config.yaml"), "--out", str(tmp_path / "x"),
                 "--format", "pdf"]) == 2


def test_a_non_empty_folder_needs_force(legal, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "keep.txt").write_text("x")
    assert export(legal / "config.yaml", out) == 1
    assert not (out / "manifest.json").exists()
    assert export(legal / "config.yaml", out, "--force") == 0


def test_min_coverage_fails_and_writes_nothing(legal, tmp_path, capsys):
    out = tmp_path / "out"
    assert export(legal / "config.yaml", out, "--min-coverage", "0.5") == 1
    assert not out.exists()
    assert "0 of 76 columns" in capsys.readouterr().out


def test_a_bad_example_query_fails_and_writes_nothing(legal, tmp_path, capsys):
    (legal / "queries" / "broken.sql").write_text("-- question: Q?\nSELECT * FROM nowhere\n")
    out = tmp_path / "out"
    assert export(legal / "config.yaml", out) == 1
    assert not out.exists()
    assert "example query broken" in capsys.readouterr().err


def test_a_leaking_check_value_refuses_the_export(legal, tmp_path, capsys):
    ddl = (legal / "schema.sql").read_text(encoding="utf-8")
    (legal / "schema.sql").write_text(
        ddl.replace("'active', 'inactive', 'archived'",
                    "'active', 'inactive', 'jane.roe@realfirm.com'"), encoding="utf-8")
    out = tmp_path / "out"
    assert export(legal / "config.yaml", out) == 1
    assert not out.exists()
    err = capsys.readouterr().err
    assert "allowed values of clients.status" in err and "jane" not in err


def test_a_draft_counts_its_reviewed_marks_only_once_adopted(tmp_path):
    from synthgen.workspace import Workspace

    ws = Workspace(tmp_path / "ws", create=True)
    project = ws.create_project("Legal", LEGAL / "schema.sql")
    shared = yaml.safe_load(project.config_path().read_text(encoding="utf-8"))
    draft = dict(shared, tables={**(shared.get("tables") or {}),
                                 "clients": {**(shared.get("tables") or {}).get("clients", {}),
                                             "reviewed": True}})
    project.save_draft("alice", "config.yaml", yaml.safe_dump(draft))
    out = tmp_path / "out"
    assert export(project.draft_path("alice", "config.yaml"), out) == 0
    pack = json.loads((out / "pack" / "schema-context.json").read_text(encoding="utf-8"))
    assert next(t for t in pack["tables"] if t["name"] == "clients")["status"] == "draft"
    project.adopt_draft("alice", "config.yaml")
    out2 = tmp_path / "out2"
    assert export(project.config_path(), out2) == 0
    pack = json.loads((out2 / "pack" / "schema-context.json").read_text(encoding="utf-8"))
    assert next(t for t in pack["tables"] if t["name"] == "clients")["status"] == "reviewed"
