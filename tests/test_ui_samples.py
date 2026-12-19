"""The sample library in the web app: everyone can look, only approvers can change it."""

import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthgen.samples import BUILTIN_DIR, MAX_SAMPLE_BYTES, load_library
from synthgen.ui.app import create_app

TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"
NOTE = b"An invented note about an example matter.\n"


def client_for(root, user, approvers, safety_dir, monkeypatch):
    (safety_dir).mkdir(exist_ok=True)
    (safety_dir / "denylist.txt").write_text("Forbidden Client Name\n", encoding="utf-8")
    (safety_dir / "safety.yaml").write_text(f"approvers: [{', '.join(approvers)}]\n",
                                            encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(safety_dir))
    app = create_app(root, port=8765, token=TOKEN, user=user)
    c = TestClient(app, base_url=HOST)
    c.headers.update({"X-Synthgen-Token": TOKEN})
    return c


@pytest.fixture()
def boss(tmp_path, monkeypatch):
    with client_for(tmp_path / "ws", "boss", ["boss"], tmp_path / "safety", monkeypatch) as c:
        yield c


@pytest.fixture()
def analyst(boss, tmp_path, monkeypatch):
    with client_for(tmp_path / "ws", "alice", ["boss"], tmp_path / "safety", monkeypatch) as c:
        yield c


def upload(client, name="my-note", filename="note.txt", data=NOTE, confirm=True):
    fields = {"name": name, "confirm_fictional": str(confirm).lower()}
    return client.post("/api/samples", data=fields,
                       files={"file": (filename, io.BytesIO(data), "application/octet-stream")})


def folder(client):
    return client.app.state.service.workspace.root / "samples"


# --- everyone can look -----------------------------------------------------------------


def test_anyone_can_list_the_samples_and_see_whether_they_may_change_them(boss, analyst):
    listing = analyst.get("/api/samples").json()
    assert "pdf" in listing["types"] and listing["can_manage"] is False
    assert listing["approvers"] == ["boss"] and "pdf" in listing["allowed_types"]
    assert {s["source"] for s in listing["samples"]} == {"built-in"}
    assert boss.get("/api/samples").json()["can_manage"] is True


def test_a_sample_can_be_downloaded_to_look_at(analyst):
    resp = analyst.get("/api/samples/pdf-memo/download")
    assert resp.status_code == 200 and resp.content.startswith(b"%PDF-")
    assert resp.headers["content-type"] == "application/pdf"
    assert "pdf-memo.pdf" in resp.headers["content-disposition"]
    assert analyst.get("/api/samples/nope/download").status_code == 404


# --- only approvers change the library -----------------------------------------------------


def test_a_non_approver_cannot_add_or_remove(analyst):
    refused = upload(analyst)
    assert refused.status_code == 403 and "named approver" in refused.json()["error"]
    assert not folder(analyst).exists()
    assert analyst.delete("/api/samples/pdf-memo").status_code == 403


def test_sample_routes_need_the_session_token(boss):
    bare = TestClient(boss.app, base_url=HOST)
    assert bare.post("/api/samples", data={"name": "x"},
                     files={"file": ("a.txt", io.BytesIO(NOTE))}).status_code == 403


def test_an_approver_adds_a_sample_that_everyone_then_sees_and_generation_can_use(boss, analyst):
    done = upload(boss)
    assert done.status_code == 200 and done.json()["added"] == "my-note"
    assert done.json()["text_checked"] is True
    entry = analyst.get("/api/samples").json()["samples"]
    mine = next(s for s in entry if s["name"] == "my-note")
    assert mine["source"] == "workspace" and mine["bytes"] == len(NOTE)
    project_dir = boss.app.state.service.workspace.root / "SomeProject"
    assert load_library(project_dir).get("my-note").data == NOTE         # what the generator sees
    manifest = json.loads((folder(boss) / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["samples"][0]["added_by"] == "boss"
    lines = (folder(boss) / "additions.log").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["action"] for line in lines] == ["added"]


def test_an_image_is_accepted_with_a_note_that_a_person_must_look_at_it(boss):
    data = (BUILTIN_DIR / "png-gradient.png").read_bytes()
    done = upload(boss, name="my-picture", filename="pic.png", data=data)
    assert done.status_code == 200 and done.json()["text_checked"] is False
    assert "look at it yourself" in done.json()["note"]


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"confirm": False}, "fictional"),
    ({"name": "9bad"}, "sample name"),
    ({"name": "pdf-memo"}, "already exists"),
    ({"filename": "x.exe", "data": b"MZ"}, "not supported"),
    ({"filename": "x.pdf", "data": b"definitely not a pdf"}, "not a valid pdf"),
    ({"data": b""}, "empty"),
    ({"data": b"a" * (MAX_SAMPLE_BYTES + 1)}, "larger than"),
])
def test_bad_uploads_are_refused_and_nothing_is_saved(boss, kwargs, message):
    resp = upload(boss, **kwargs)
    assert resp.status_code == 400 and message in resp.json()["error"], resp.text
    assert not (folder(boss) / "manifest.json").exists()


def test_text_matching_the_blocked_list_is_refused_without_echoing_it(boss):
    resp = upload(boss, data=b"This memo names Forbidden Client Name directly.\n")
    assert resp.status_code == 400 and "safety checks" in resp.json()["error"]
    assert "Forbidden Client" not in resp.text
    assert not (folder(boss) / "my-note.txt").exists()


def test_a_real_looking_email_address_in_a_document_is_refused(boss):
    resp = upload(boss, data=b"Contact jane.doe@realcompany.com for details.\n")
    assert resp.status_code == 400 and "safety checks" in resp.json()["error"]


def test_removing_moves_the_file_aside_and_logs_it(boss):
    upload(boss)
    done = boss.delete("/api/samples/my-note")
    assert done.status_code == 200
    assert "my-note" not in [s["name"] for s in boss.get("/api/samples").json()["samples"]]
    assert list((folder(boss) / ".removed").glob("my-note.txt.*"))
    assert '"removed"' in (folder(boss) / "additions.log").read_text(encoding="utf-8")


def test_built_in_samples_cannot_be_removed(boss):
    gone = boss.delete("/api/samples/pdf-memo")
    assert gone.status_code == 404 and "pdf-memo" in [
        s["name"] for s in boss.get("/api/samples").json()["samples"]]


def test_a_tampered_library_is_reported_not_crashed_on(boss):
    upload(boss)
    (folder(boss) / "my-note.txt").write_bytes(b"changed after it was approved\n")
    resp = boss.get("/api/samples")
    assert resp.status_code == 400 and "changed after it was added" in resp.json()["error"]


def test_the_project_listing_includes_the_workspace_library(boss):
    data = (BUILTIN_DIR / "pdf-memo.pdf").read_bytes()
    boss.post("/api/projects", data={"name": "Billing", "description": ""},
              files={"ddl": ("schema.sql", io.BytesIO(
                  b"CREATE TABLE t (id INT NOT NULL PRIMARY KEY);"), "text/plain")})
    upload(boss, name="extra-pdf", filename="x.pdf", data=data)
    names = [s["name"] for s in boss.get("/api/projects/Billing/samples").json()["samples"]]
    assert "extra-pdf" in names and "pdf-memo" in names


def test_the_built_in_folder_is_never_written_to(boss):
    before = sorted(p.name for p in Path(BUILTIN_DIR).iterdir())
    upload(boss)
    boss.delete("/api/samples/my-note")
    assert sorted(p.name for p in Path(BUILTIN_DIR).iterdir()) == before


# --- a project's own sample files: any user of the project ------------------------------------

DDL = (b"CREATE TABLE dbo.Attachment (AttachmentId INT NOT NULL PRIMARY KEY, "
       b"FileName NVARCHAR(255) NULL, Content VARBINARY(MAX) NULL);\n")


def make_project(client, name="Mail"):
    resp = client.post("/api/projects", data={"name": name, "description": "d"},
                       files={"ddl": ("schema.sql", io.BytesIO(DDL), "text/plain")})
    assert resp.status_code == 200, resp.text
    return name


def project_upload(client, project, name="mail-note", filename="note.txt", data=NOTE,
                   confirm=True, tags=""):
    fields = {"name": name, "confirm_fictional": str(confirm).lower(), "tags": tags}
    return client.post(f"/api/projects/{project}/samples", data=fields,
                       files={"file": (filename, io.BytesIO(data), "application/octet-stream")})


def test_a_non_approver_can_add_a_file_to_a_project_but_not_to_the_shared_library(analyst):
    project = make_project(analyst)
    added = project_upload(analyst, project, tags="Note, status")
    assert added.status_code == 200 and added.json()["tags"] == ["note", "status"]
    listing = analyst.get(f"/api/projects/{project}/samples").json()
    mine = next(s for s in listing["samples"] if s["name"] == "mail-note")
    assert mine["source"] == "project" and mine["tags"] == ["note", "status"]
    assert listing["can_manage_project"] is True and "project" in listing["tags"]
    assert upload(analyst).status_code == 403
    # the shared library and other projects do not see it
    assert "mail-note" not in {s["name"] for s in analyst.get("/api/samples").json()["samples"]}
    other = make_project(analyst, "Other")
    assert "mail-note" not in {s["name"] for s in
                               analyst.get(f"/api/projects/{other}/samples").json()["samples"]}


def test_a_project_file_can_be_downloaded_and_the_addition_is_logged(analyst):
    project = make_project(analyst)
    project_upload(analyst, project)
    resp = analyst.get(f"/api/projects/{project}/samples/mail-note/download")
    assert resp.status_code == 200 and resp.content == NOTE
    log = (analyst.app.state.service.project(project).path / "samples" / "audit.log"
           ).read_text(encoding="utf-8")
    entry = json.loads(log.splitlines()[0])
    assert (entry["action"], entry["added_by"], entry["name"]) == ("added", "alice", "mail-note")


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"confirm": False}, "tick the box"),
    ({"name": "pdf-memo"}, "already exists"),
    ({"name": "9bad"}, "starts with a letter"),
    ({"data": b"Forbidden Client Name was here\n"}, "safety checks"),
    ({"filename": "x.pdf"}, "not a valid pdf"),
    ({"filename": "x.exe"}, "type"),
    ({"tags": "Not OK!"}, "tag"),
    ({"tags": "project"}, "automatically"),
])
def test_project_files_get_the_same_checks_as_the_shared_library(analyst, kwargs, message):
    project = make_project(analyst)
    refused = project_upload(analyst, project, **kwargs)
    assert refused.status_code == 400 and message in refused.json()["error"], refused.text
    assert not (analyst.app.state.service.project(project).path / "samples").exists()


def test_a_project_is_capped_at_a_number_of_files_and_total_size(analyst, monkeypatch):
    from synthgen.ui import samples as module
    project = make_project(analyst)
    monkeypatch.setattr(module, "MAX_PROJECT_FILES", 2)
    assert project_upload(analyst, project, name="one").status_code == 200
    assert project_upload(analyst, project, name="two").status_code == 200
    refused = project_upload(analyst, project, name="three")
    assert refused.status_code == 400 and "at most 2 sample files" in refused.json()["error"]
    monkeypatch.setattr(module, "MAX_PROJECT_FILES", 50)
    monkeypatch.setattr(module, "MAX_PROJECT_BYTES", len(NOTE) * 2 + 1)
    refused = project_upload(analyst, project, name="four")
    assert refused.status_code == 400 and "MB of sample files" in refused.json()["error"]


def test_a_file_for_a_missing_project_is_not_found(analyst):
    assert project_upload(analyst, "Nope").status_code == 404


def test_removing_a_project_file_moves_it_aside_and_logs_it(analyst):
    project = make_project(analyst)
    project_upload(analyst, project)
    assert analyst.delete(f"/api/projects/{project}/samples/mail-note").status_code == 200
    base = analyst.app.state.service.project(project).path / "samples"
    assert not (base / "mail-note.txt").exists() and list((base / ".removed").iterdir())
    last = json.loads((base / "audit.log").read_text(encoding="utf-8").splitlines()[-1])
    assert last["action"] == "removed" and last["by"] == "alice"
    assert analyst.delete(f"/api/projects/{project}/samples/pdf-memo").status_code == 404


def test_a_file_named_in_a_config_or_a_draft_cannot_be_removed(analyst):
    project = make_project(analyst)
    project_upload(analyst, project)
    base = analyst.app.state.service.project(project).path
    draft = base / "drafts" / "bob" / "config.yaml"
    draft.parent.mkdir(parents=True)
    draft.write_text("tables:\n  Attachment:\n    columns:\n      Content:\n"
                     "        generator: sample_file\n        samples: [mail-note]\n",
                     encoding="utf-8")
    refused = analyst.delete(f"/api/projects/{project}/samples/mail-note")
    assert refused.status_code == 409 and "bob's draft of config.yaml" in refused.json()["error"]
    assert (base / "samples" / "mail-note.txt").exists()
    draft.unlink()
    assert analyst.delete(f"/api/projects/{project}/samples/mail-note").status_code == 200


def test_the_shared_library_can_carry_tags_too(boss):
    added = boss.post("/api/samples", data={"name": "shared-memo", "confirm_fictional": "true",
                                            "tags": "memo, legal"},
                      files={"file": ("m.txt", io.BytesIO(NOTE), "text/plain")})
    assert added.status_code == 200 and added.json()["tags"] == ["memo", "legal"]
    mine = next(s for s in boss.get("/api/samples").json()["samples"] if s["name"] == "shared-memo")
    assert mine["source"] == "workspace" and mine["tags"] == ["memo", "legal"]
