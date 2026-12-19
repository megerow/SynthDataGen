"""A project's lists in the web app: upload, view, download, replace and remove."""

import io

import pytest
from fastapi.testclient import TestClient

from synthgen.ui.app import create_app

TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"
TITLES = b"Managing Partner, 5\nAssociate, 30\nVice President, Sales\n"
DDL = b"CREATE TABLE people (id INT NOT NULL PRIMARY KEY, title NVARCHAR(40) NOT NULL);\n"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    safety = tmp_path / "safety"
    safety.mkdir()
    (safety / "denylist.txt").write_text("Forbidden Client Name\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(safety))
    app = create_app(tmp_path / "ws", port=8765, token=TOKEN, user="alice")
    with TestClient(app, base_url=HOST) as c:
        c.headers.update({"X-Synthgen-Token": TOKEN})
        yield c


@pytest.fixture()
def project(client):
    resp = client.post("/api/projects", data={"name": "Staff", "description": "d"},
                       files={"ddl": ("schema.sql", io.BytesIO(DDL), "text/plain")})
    assert resp.status_code == 200, resp.text
    return "Staff"


def upload(client, project, name="job_titles", data=TITLES, confirm=True):
    return client.post(f"/api/projects/{project}/lists",
                       data={"name": name, "confirm_fictional": str(confirm).lower()},
                       files={"file": (f"{name}.txt", io.BytesIO(data), "text/plain")})


def folder(client, project):
    return client.app.state.service.workspace.root / project / "lists"


def test_a_list_can_be_added_listed_viewed_and_downloaded(client, project):
    added = upload(client, project)
    assert added.status_code == 200
    assert added.json() == {"added": "job_titles", "replaced": False, "values": 3,
                            "weighted": True}
    assert (folder(client, project) / "job_titles.txt").read_bytes() == TITLES
    listing = client.get(f"/api/projects/{project}/lists").json()
    assert [(e["name"], e["file"], e["values"], e["weighted"], e["used_by"])
            for e in listing["lists"]] == [("job_titles", "lists/job_titles.txt", 3, True, [])]
    view = client.get(f"/api/projects/{project}/lists/job_titles").json()
    assert view["count"] == 3 and view["shown"][0] == {"value": "Managing Partner", "weight": 5.0}
    assert view["shown"][2]["value"] == "Vice President, Sales"
    got = client.get(f"/api/projects/{project}/lists/job_titles/download")
    assert got.content == TITLES and "job_titles.txt" in got.headers["content-disposition"]


def test_the_fictional_confirmation_is_required(client, project):
    resp = upload(client, project, confirm=False)
    assert resp.status_code == 400 and "fictional" in resp.json()["error"]
    assert not (folder(client, project) / "job_titles.txt").exists()


@pytest.mark.parametrize(("data", "fragment"), [
    (b"", "no values"), (b"A\nA\n", "repeats line 1"), (b"A, 0\n", "positive"),
    (b"\xff\xfe\xfa", "UTF-8"), (b"a" * 300_000, "KB"),
    (b"Fine\nForbidden Client Name\n", "line 2"),
])
def test_bad_lists_are_refused_and_nothing_is_saved(client, project, data, fragment):
    resp = upload(client, project, data=data)
    assert resp.status_code == 400
    assert fragment in resp.json()["error"] and "Forbidden" not in resp.json()["error"]
    assert not (folder(client, project) / "job_titles.txt").exists()


@pytest.mark.parametrize("name", ["../x", "a/b", "a b", ".hidden", "", "x" * 61, "x.txt"])
def test_only_plain_names_are_accepted(client, project, name):
    resp = upload(client, project, name=name)
    assert resp.status_code in (400, 404, 405, 422)
    where = folder(client, project)
    assert not where.exists() or not any(where.iterdir())


def test_uploading_the_same_name_replaces_it_and_keeps_the_old_one_aside(client, project):
    upload(client, project)
    again = upload(client, project, data=b"Counsel\n")
    assert again.json()["replaced"] is True
    assert (folder(client, project) / "job_titles.txt").read_bytes() == b"Counsel\n"
    kept = list((folder(client, project) / ".removed").iterdir())
    assert len(kept) == 1 and kept[0].read_bytes() == TITLES


def test_a_project_holds_a_limited_number_of_lists(client, project, monkeypatch):
    from synthgen import lists
    monkeypatch.setattr(lists, "MAX_PROJECT_LISTS", 2)
    assert upload(client, project, name="a").status_code == 200
    assert upload(client, project, name="b").status_code == 200
    assert upload(client, project, name="c").status_code == 400
    assert upload(client, project, name="a", data=b"Other\n").status_code == 200   # a replace


def test_removing_a_list_keeps_the_file_aside(client, project):
    upload(client, project)
    assert client.delete(f"/api/projects/{project}/lists/job_titles").json() == {
        "removed": "job_titles"}
    assert not (folder(client, project) / "job_titles.txt").exists()
    assert (folder(client, project) / ".removed").is_dir()
    assert client.delete(f"/api/projects/{project}/lists/job_titles").status_code == 404


def test_a_list_in_use_cannot_be_removed(client, project):
    upload(client, project)
    root = client.app.state.service.workspace.root / project
    config = root / "config.yaml"
    config.write_text("version: 1\nseed: 1\nschema: {ddl: schema.sql}\nvolumes: {people: 5}\n"
                      "tables:\n  people:\n    columns:\n"
                      "      title: {generator: choice, values_file: lists/job_titles.txt}\n",
                      encoding="utf-8")
    listing = client.get(f"/api/projects/{project}/lists").json()
    assert listing["lists"][0]["used_by"] == ["config.yaml"]
    resp = client.delete(f"/api/projects/{project}/lists/job_titles")
    assert resp.status_code == 409 and "config.yaml" in resp.json()["error"]
    assert (folder(client, project) / "job_titles.txt").exists()


def test_changes_are_logged_without_the_values(client, project):
    upload(client, project)
    client.delete(f"/api/projects/{project}/lists/job_titles")
    text = (client.app.state.service.workspace.root / project / "lists-audit.log").read_text(
        encoding="utf-8")
    assert '"action": "added"' in text and '"action": "removed"' in text
    assert "Managing" not in text and "alice" in text


def test_an_unknown_project_is_a_404(client):
    assert client.get("/api/projects/Nope/lists").status_code == 404
