"""Export and import of a project in the web app, and from the command line."""

import io
import json
import shutil
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthgen.cli import main
from synthgen.projectbundle import MAX_UPLOAD_BYTES
from synthgen.ui.app import create_app

PATENTS = Path(__file__).parent.parent / "examples" / "patents"
TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"


@pytest.fixture()
def safety(tmp_path, monkeypatch):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("Forbidden Client Name\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))


@pytest.fixture()
def client(tmp_path, safety):
    app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user="alice")
    with TestClient(app, base_url=HOST) as c:
        c.headers.update({"X-Synthgen-Token": TOKEN})
        shutil.copytree(PATENTS, tmp_path / "workspace" / "Patents")
        yield c


def post_import(client, data: bytes, name=""):
    return client.post("/api/projects/import", data={"name": name},
                       files={"file": ("p.zip", io.BytesIO(data), "application/zip")})


def test_the_export_summary_and_download(client):
    summary = client.get("/api/projects/Patents/export-summary").json()
    paths = [f["path"] for f in summary["files"]]
    assert "schema.sql" in paths and "export.json" in paths and summary["reminder"]
    resp = client.get("/api/projects/Patents/export")
    assert resp.status_code == 200 and resp.headers["content-type"] == "application/zip"
    assert "Patents.synthproject.zip" in resp.headers["content-disposition"]
    assert zipfile.ZipFile(io.BytesIO(resp.content)).testzip() is None
    assert client.get("/api/projects/Nope/export").status_code == 404
    assert client.get("/api/projects/Nope/export-summary").status_code == 404


def test_import_creates_a_new_project_and_reports_the_result(client):
    data = client.get("/api/projects/Patents/export").content
    resp = post_import(client, data, "Patents-copy")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["name"] == "Patents-copy" and body["tables"] == 7
    assert "Patents-copy" in [p["name"] for p in client.get("/api/projects").json()]
    assert client.get("/api/projects/Patents-copy").json()["name"] == "Patents-copy"


def test_a_taken_name_is_a_conflict_that_asks_for_another_name(client):
    data = client.get("/api/projects/Patents/export").content
    resp = post_import(client, data, "Patents")
    assert resp.status_code == 409 and resp.json()["name_taken"] is True
    assert "already exists" in resp.json()["error"]


def test_a_bad_file_lists_its_problems_and_changes_nothing(client, tmp_path):
    before = sorted(p.name for p in (tmp_path / "workspace").iterdir())
    resp = post_import(client, b"not a zip at all")
    assert resp.status_code == 400 and "not a valid zip" in resp.json()["error"]
    assert resp.json()["problems"] and resp.json()["name_taken"] is False
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("../escape.txt", "x")
    resp = post_import(client, buffer.getvalue())
    assert resp.status_code == 400 and "not an allowed file name" in resp.json()["error"]
    assert sorted(p.name for p in (tmp_path / "workspace").iterdir()) == before


def test_import_needs_the_session_token_and_a_local_request(client):
    data = client.get("/api/projects/Patents/export").content
    bare = TestClient(client.app, base_url=HOST)
    resp = bare.post("/api/projects/import", data={"name": "X"},
                     files={"file": ("p.zip", io.BytesIO(data), "application/zip")})
    assert resp.status_code in {401, 403}
    foreign = TestClient(client.app, base_url="http://evil.example:8765")
    foreign.headers.update({"X-Synthgen-Token": TOKEN})
    assert foreign.get("/api/projects/Patents/export").status_code == 403


def test_the_upload_is_read_with_a_hard_cap(client):
    big = b"0" * (MAX_UPLOAD_BYTES + 10)
    resp = post_import(client, big)
    assert resp.status_code == 400 and "larger than" in resp.json()["error"]


# --- command line ---------------------------------------------------------------------------


def test_command_line_round_trip(tmp_path, safety, capsys, monkeypatch):
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    shutil.copytree(PATENTS, src / "Patents")
    out = tmp_path / "p.zip"
    assert main(["workspace", "--workspace", str(src), "export-project", "Patents",
                 "--out", str(out)]) == 0
    text = capsys.readouterr().out
    assert "wrote" in text and "fictional data only" in text
    assert main(["workspace", "--workspace", str(dst), "import-project", str(out),
                 "--name", "Copy"]) == 0
    assert "created project 'Copy'" in capsys.readouterr().out
    assert main(["workspace", "--workspace", str(dst), "import-project", str(out),
                 "--name", "Copy"]) == 1
    assert "already exists" in capsys.readouterr().err
    assert main(["workspace", "--workspace", str(dst), "import-project",
                 str(tmp_path / "missing.zip")]) == 1
    assert "cannot read" in capsys.readouterr().err
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"junk")
    assert main(["workspace", "--workspace", str(dst), "import-project", str(bad)]) == 1
    assert "not a valid zip" in capsys.readouterr().err
    log = [json.loads(line) for line in (dst / "transfers.log").read_text("utf-8").splitlines()]
    assert [r["action"] for r in log] == ["import"]


def test_an_imported_pool_is_listed_as_needing_approval_here(client, tmp_path):
    from synthgen.pools.store import approve_pool, make_pool, save_pool
    from synthgen.safety import load_safety
    pool = make_pool("bodies", ["An invented body one.", "An invented body two."],
                     {"provider": "demo", "model": "m"})
    path = save_pool(pool, tmp_path / "workspace" / "Patents" / "pools")
    approve_pool(path, "alice", load_safety())
    original = {p["name"]: p for p in client.get("/api/projects/Patents/pools").json()["pools"]}
    assert original["bodies"]["approved"] is True and original["bodies"]["imported"] is False
    data = client.get("/api/projects/Patents/export").content
    assert post_import(client, data, "Copy").json()["pools_needing_approval"] == ["bodies"]
    copied = {p["name"]: p for p in client.get("/api/projects/Copy/pools").json()["pools"]}
    assert copied["bodies"]["approved"] is False and copied["bodies"]["imported"] is True


def test_a_taken_source_id_is_a_conflict_and_a_new_one_can_be_given(client, tmp_path):
    from synthgen.workspace import Workspace

    Workspace(tmp_path / "workspace").set_source_id("Patents", "ip-filings")
    data = client.get("/api/projects/Patents/export").content
    resp = post_import(client, data, "Patents-copy")
    assert resp.status_code == 409 and resp.json()["source_id_taken"] is True
    assert resp.json()["name_taken"] is False
    resp = client.post("/api/projects/import",
                       data={"name": "Patents-copy", "source_id": "ip-filings-copy"},
                       files={"file": ("p.zip", io.BytesIO(data), "application/zip")})
    assert resp.status_code == 200 and resp.json()["source_id"] == "ip-filings-copy"


def test_the_import_form_has_a_source_id_field():
    js = (Path(__file__).parent.parent / "src" / "synthgen" / "ui" / "static" / "projects.js"
          ).read_text(encoding="utf-8")
    assert "data.append('source_id'" in js and "info.source_id_taken" in js
