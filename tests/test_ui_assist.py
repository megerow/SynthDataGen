"""Help search through the API: the same answers as the search module, with the usual guards."""

import pytest
from fastapi.testclient import TestClient

from synthgen.ui.app import create_app

TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user="alice")
    with TestClient(app, base_url=HOST) as c:
        c.headers.update({"X-Synthgen-Token": TOKEN})
        yield c


def test_search_returns_ranked_sections_with_a_route_and_a_snippet(client):
    reply = client.get("/api/assist/search", params={"q": "how do I skip a table when loading"})
    assert reply.status_code == 200
    body = reply.json()
    assert body["query"] == "how do I skip a table when loading"
    titles = [r["title"] for r in body["results"]]
    assert "Skipping tables, and emptying tables first" in titles[:3]
    first = next(r for r in body["results"]
                 if r["title"] == "Skipping tables, and emptying tables first")
    assert first["route"] == {"tab": "run"} and first["crumb"].endswith(first["title"])
    assert "skip" in first["snippet"].lower() and first["terms"]
    assert 1 <= len(body["results"]) <= 5


def test_a_link_to_a_settings_section_is_offered(client):
    reply = client.get("/api/assist/search", params={"q": "which tables does a load leave out"})
    routes = [r["route"] for r in reply.json()["results"]]
    assert {"tab": "settings", "section": "loading"} in routes


def test_the_number_of_results_is_clamped(client):
    many = client.get("/api/assist/search", params={"q": "table", "limit": 500}).json()["results"]
    assert len(many) <= 10
    one = client.get("/api/assist/search", params={"q": "table", "limit": 0}).json()["results"]
    assert len(one) == 1


def test_an_empty_search_is_an_empty_list_and_a_long_one_is_refused(client):
    assert client.get("/api/assist/search", params={"q": "  "}).json()["results"] == []
    assert client.get("/api/assist/search", params={"q": "x" * 201}).status_code == 400


def test_a_section_can_be_read_and_an_unknown_one_is_a_404(client):
    found = client.get("/api/assist/search", params={"q": "edge cases"}).json()["results"][0]
    section = client.get(f"/api/assist/sections/{found['id']}")
    assert section.status_code == 200 and section.json()["text"].strip()
    assert "![" not in section.json()["text"]          # images are left out of the plain text
    assert client.get("/api/assist/sections/nope").status_code == 404


def test_the_search_is_only_answered_to_this_computer(tmp_path):
    app = create_app(tmp_path / "workspace2", port=8765, token=TOKEN, user="alice")
    with TestClient(app, base_url="http://evil.example.test") as other:
        assert other.get("/api/assist/search", params={"q": "table"}).status_code == 403


# --- hints --------------------------------------------------------------------------------------

import io  # noqa: E402

DDL = """
CREATE TABLE company (company_id INT NOT NULL PRIMARY KEY, name VARCHAR(40) NOT NULL);
CREATE TABLE company_contact (
    contact_id INT NOT NULL PRIMARY KEY, company_id INT NOT NULL, spot GEOGRAPHY NOT NULL);
"""


@pytest.fixture()
def project(client):
    client.post("/api/projects", data={"name": "Demo", "description": "d"},
                files={"ddl": ("schema.sql", io.BytesIO(DDL.encode()), "text/plain")})
    return "Demo"


def hints(client, **params):
    reply = client.get("/api/projects/Demo/hints", params=params)
    assert reply.status_code == 200
    return {h["id"]: h for h in reply.json()["hints"]}


def test_the_hints_of_a_new_project(client, project):
    got = hints(client)
    assert {"needs-generator", "link-candidates", "no-preview"} <= set(got)
    assert "company_contact.spot" in got["needs-generator"]["why"]
    assert got["link-candidates"]["route"] == {"tab": "settings", "section": "relationships"}
    assert list(got.values())[0]["severity"] == "bad"           # the worst first


def test_a_preview_in_this_session_removes_that_hint(client, project):
    assert "no-preview" not in hints(client, previewed="true")


def test_a_declared_link_removes_the_suggestion_and_a_draft_is_mentioned(client, project):
    declared = {"table": "company_contact", "columns": ["company_id"],
                "references": {"table": "company", "columns": ["company_id"]}}
    done = client.post("/api/projects/Demo/config/config.yaml/edit", json={"ops": [
        {"op": "set", "path": ["schema", "declared_fks"], "value": [declared]}]})
    assert done.status_code == 200
    got = hints(client)
    assert "link-candidates" not in got and "draft" in got


def test_a_broken_draft_is_reported_as_a_problem_hint(client, project):
    client.post("/api/projects/Demo/config/config.yaml/edit", json={"ops": [
        {"op": "set", "path": ["volumes", "nope"], "value": 5}]})
    got = hints(client)
    assert got["config-problems"]["severity"] == "bad" and "nope" in got["config-problems"]["why"]


def test_hints_for_an_unknown_project_or_config_are_refused(client, project):
    assert client.get("/api/projects/Nope/hints").status_code == 404
    other = client.get("/api/projects/Demo/hints", params={"config": "other.yaml"})
    assert other.status_code == 404
