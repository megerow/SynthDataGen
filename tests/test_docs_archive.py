"""The single-file documentation export (`.sdgdocs.zip`): the same bytes from the command line and
the web app, checkable hashes, no project inputs, refusals, and not importable as a project."""

import hashlib
import io
import json
import shutil
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthgen import projectbundle
from synthgen.cli import main
from synthgen.docs import archive
from synthgen.docs.export import LAYOUT, DocsError, Export
from synthgen.ui.app import create_app
from synthgen.workspace import Workspace

LEGAL = Path(__file__).parent.parent / "examples" / "legal_schema"
TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"
BASE = "/api/projects/Legal"


@pytest.fixture()
def ws(tmp_path):
    return tmp_path / "workspace"


@pytest.fixture()
def client(ws):
    app = create_app(ws, port=8765, token=TOKEN, user="alice")
    with TestClient(app, base_url=HOST, headers={"X-Synthgen-Token": TOKEN}) as c:
        reply = c.post("/api/projects", data={"name": "Legal", "description": "d"},
                       files={"ddl": ("schema.sql", io.BytesIO((LEGAL / "schema.sql").read_bytes()),
                                      "text/plain")})
        assert reply.status_code == 200, reply.text
        shutil.copytree(LEGAL / "queries", project(ws).path / "queries")
        yield c


def project(ws):
    return Workspace(ws).project("Legal")


def describe(client):
    reply = client.post(f"{BASE}/config/config.yaml/edit", json={"ops": [
        {"op": "set", "path": ["tables", "clients", "description"],
         "value": "A fictional client of the firm."}]})
    assert reply.status_code == 200, reply.text


def download(client, query=""):
    return client.get(f"{BASE}/docs/archive?config=config.yaml{query}")


def cli_zip(config: Path, out: Path, *extra: str) -> int:
    return main(["docs", str(config), "--zip", str(out), *extra])


def test_the_command_line_and_the_web_app_give_the_same_bytes(client, ws, tmp_path):
    describe(client)                                        # alice now has a draft
    reply = download(client)
    assert reply.status_code == 200, reply.text
    source_id = project(ws).source_id
    assert reply.headers["content-disposition"] == \
        f'attachment; filename="{source_id}.sdgdocs.zip"'
    assert reply.headers["content-type"] == "application/zip"
    out = tmp_path / f"{source_id}.sdgdocs.zip"
    assert cli_zip(project(ws).draft_path("alice", "config.yaml"), out) == 0
    assert out.read_bytes() == reply.content
    scoped = download(client, "&around=time_entries&depth=2").content
    assert cli_zip(project(ws).draft_path("alice", "config.yaml"), tmp_path / "s.sdgdocs.zip",
                   "--around", "time_entries", "--depth", "2") == 0
    assert (tmp_path / "s.sdgdocs.zip").read_bytes() == scoped != reply.content


def test_the_zip_holds_the_fixed_layout_and_checkable_hashes(client):
    zf = zipfile.ZipFile(io.BytesIO(download(client).content))
    names = zf.namelist()
    assert names == sorted(names) and zf.comment == b"" and zf.testzip() is None
    manifest = json.loads(zf.read("manifest.json"))
    listed = {f["path"]: f for f in manifest["files"]}
    assert set(names) == set(listed) | {"manifest.json"}
    assert set(LAYOUT.values()) <= set(names)
    assert {"schemas/llm-context.schema.json", "schemas/docs-manifest.schema.json"} <= set(names)
    assert len([n for n in names if n.startswith("queries/")]) == 3
    for name, entry in listed.items():
        data = zf.read(name)
        assert hashlib.sha256(data).hexdigest() == entry["sha256"] and len(data) == entry["bytes"]
    for info in zf.infolist():
        assert info.date_time == archive.ZIP_TIME and info.extra == b""
        assert info.external_attr == 0o644 << 16 and info.compress_type == zipfile.ZIP_DEFLATED
    # no project inputs: no config, DDL, lists, samples, pools or project metadata
    assert not [n for n in names if n.endswith((".yaml", ".yml")) or "schema.sql" in n
                or n.split("/")[0] in {"lists", "samples", "pools", "drafts"}]


def test_two_builds_are_byte_identical(tmp_path):
    a, b = tmp_path / "a.sdgdocs.zip", tmp_path / "b.sdgdocs.zip"
    assert cli_zip(LEGAL / "config.yaml", a) == 0 and cli_zip(LEGAL / "config.yaml", b) == 0
    assert a.read_bytes() == b.read_bytes()


def test_the_command_line_prints_the_manifest_hash_and_can_write_both(tmp_path, capsys):
    out, folder = tmp_path / "x.sdgdocs.zip", tmp_path / "folder"
    assert main(["docs", str(LEGAL / "config.yaml"), "--zip", str(out),
                 "--out", str(folder)]) == 0
    printed = capsys.readouterr().out
    manifest = zipfile.ZipFile(out).read("manifest.json")
    assert f"manifest sha256 {hashlib.sha256(manifest).hexdigest()}" in printed
    assert (folder / "manifest.json").read_bytes() == manifest


def test_zip_name_and_overwrite_refusals(tmp_path):
    assert cli_zip(LEGAL / "config.yaml", tmp_path / "docs.zip") == 2
    out = tmp_path / "d.sdgdocs.zip"
    out.write_bytes(b"old")
    assert cli_zip(LEGAL / "config.yaml", out) == 1 and out.read_bytes() == b"old"
    assert cli_zip(LEGAL / "config.yaml", out, "--force") == 0
    assert zipfile.is_zipfile(out)
    assert main(["docs", str(LEGAL / "config.yaml")]) == 2


def test_a_leak_in_any_entry_means_no_zip(client, ws, tmp_path):
    ddl = project(ws).ddl_path
    ddl.write_text(ddl.read_text(encoding="utf-8").replace(
        "'active', 'inactive', 'archived'", "'active', 'inactive', 'jane.roe@realfirm.com'"),
        encoding="utf-8")
    reply = download(client)
    assert reply.status_code == 400 and "jane" not in reply.text
    out = tmp_path / "x.sdgdocs.zip"
    assert cli_zip(project(ws).config_path("config.yaml"), out) == 1 and not out.exists()


def test_an_invalid_example_query_means_no_zip(client, ws, tmp_path):
    (project(ws).path / "queries" / "broken.sql").write_text(
        "-- question: Which?\nDELETE FROM clients\n", encoding="utf-8")
    reply = download(client)
    assert reply.status_code == 400 and "broken" in reply.json()["error"]
    out = tmp_path / "x.sdgdocs.zip"
    assert cli_zip(project(ws).config_path("config.yaml"), out) == 1 and not out.exists()


def test_the_size_cap(monkeypatch):
    monkeypatch.setattr(archive, "MAX_BYTES", 10)
    with pytest.raises(DocsError, match="limit"):
        archive.build_archive(Export({"manifest.json": b"x" * 11}, {}, 0))


def test_a_docs_export_is_not_imported_as_a_project(client, ws):
    data = download(client).content
    reply = client.post("/api/projects/import", data={"name": "Copy"},
                        files={"file": ("legal.sdgdocs.zip", io.BytesIO(data), "application/zip")})
    assert reply.status_code == 400
    assert "documentation export for other tools" in reply.text
    with pytest.raises(projectbundle.BundleError, match="not a project"):
        projectbundle.import_project(Workspace(ws), data, "Copy2")
    assert "Copy" not in [p.name for p in Workspace(ws).list_projects()]
