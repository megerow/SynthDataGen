"""The Preview and Run preset lists include presets that only the user's draft has."""

import io

import pytest
from fastapi.testclient import TestClient

from synthgen.ui.app import create_app

TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"
DDL = "CREATE TABLE company (company_id INT NOT NULL PRIMARY KEY, name VARCHAR(40) NOT NULL);"


def make(tmp_path, user):
    app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user=user)
    client = TestClient(app, base_url=HOST)
    client.headers.update({"X-Synthgen-Token": TOKEN})
    return client


@pytest.fixture()
def client(tmp_path):
    with make(tmp_path, "alice") as c:
        c.post("/api/projects", data={"name": "Demo", "description": "d"},
               files={"ddl": ("schema.sql", io.BytesIO(DDL.encode()), "text/plain")})
        yield c


def presets(client):
    project = client.get("/api/projects/Demo").json()
    return project["configs"][0]["presets"]


def add_preset(client, name="small"):
    value = {"description": "tiny", "volume_scale": 0.1}
    return client.post("/api/projects/Demo/config/config.yaml/edit", json={"ops": [
        {"op": "set", "path": ["presets", name], "value": value}]})


def test_no_presets_to_begin_with(client):
    assert presets(client) == []


def test_a_preset_only_in_my_draft_is_listed_and_marked(client):
    assert add_preset(client).status_code == 200
    assert presets(client) == [{"name": "small", "draft_only": True, "description": "tiny"}]


def test_someone_elses_draft_preset_is_not_mine(client, tmp_path):
    add_preset(client)
    with make(tmp_path, "bob") as other:
        listed = other.get("/api/projects/Demo").json()["configs"][0]["presets"]
        assert listed == []


def test_a_shared_preset_is_listed_unmarked_with_or_without_a_draft(client, tmp_path):
    shared = tmp_path / "workspace" / "Demo" / "config.yaml"
    shared.write_text(shared.read_text(encoding="utf-8")
                      + "\npresets:\n  demo:\n    description: shared one\n    volume_scale: 0.5\n",
                      encoding="utf-8")
    assert presets(client) == [{"name": "demo", "draft_only": False, "description": "shared one"}]
    add_preset(client)
    listed = {p["name"]: p["draft_only"] for p in presets(client)}
    assert listed == {"demo": False, "small": True}
