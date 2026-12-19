"""Declared foreign keys through the API: saved as a draft, shown by the tables endpoint."""

import io

import pytest
from fastapi.testclient import TestClient

from synthgen.ui.app import create_app

TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"
DDL = """
CREATE TABLE company (company_id INT NOT NULL PRIMARY KEY, name VARCHAR(40) NOT NULL);
CREATE TABLE company_contact (
    contact_id INT NOT NULL PRIMARY KEY, company_id INT NOT NULL, label VARCHAR(40) NOT NULL);
"""
DECLARED = {"table": "company_contact", "columns": ["company_id"],
            "references": {"table": "company", "columns": ["company_id"]}}


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user="alice")
    with TestClient(app, base_url=HOST) as c:
        c.headers.update({"X-Synthgen-Token": TOKEN})
        c.post("/api/projects", data={"name": "Keyless", "description": "d"},
               files={"ddl": ("schema.sql", io.BytesIO(DDL.encode()), "text/plain")})
        yield c


def keys(client, query=""):
    reply = client.get(f"/api/projects/Keyless/tables{query}")
    assert reply.status_code == 200
    return reply.json()["company_contact"]["foreign_keys"]


def edit(client, ops):
    return client.post("/api/projects/Keyless/config/config.yaml/edit", json={"ops": ops})


def test_the_ddl_alone_shows_no_key(client):
    assert keys(client) == []
    assert keys(client, "?config=config.yaml") == []


def test_a_declared_key_is_saved_in_the_draft_and_marked_declared(client):
    reply = edit(client, [{"op": "set", "path": ["schema", "declared_fks"], "value": [DECLARED]}])
    assert reply.status_code == 200
    assert reply.json()["has_draft"] is True
    assert reply.json()["errors"] == []
    assert keys(client) == []                     # the DDL's own view is unchanged
    shown = keys(client, "?config=config.yaml")
    assert len(shown) == 1 and shown[0]["declared"] is True
    assert shown[0]["columns"] == ["company_id"] and shown[0]["ref_table"] == "company"


def test_another_user_does_not_see_my_draft(client, tmp_path):
    edit(client, [{"op": "set", "path": ["schema", "declared_fks"], "value": [DECLARED]}])
    app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user="bob")
    with TestClient(app, base_url=HOST) as other:
        other.headers.update({"X-Synthgen-Token": TOKEN})
        shown = other.get("/api/projects/Keyless/tables?config=config.yaml").json()
        assert shown["company_contact"]["foreign_keys"] == []


def test_a_bad_declaration_is_reported_but_never_breaks_the_page(client):
    bad = {**DECLARED, "references": {"table": "nope", "columns": ["company_id"]}}
    reply = edit(client, [{"op": "set", "path": ["schema", "declared_fks"], "value": [bad]}])
    assert reply.status_code == 200
    assert any("unknown parent table" in e for e in reply.json()["errors"])
    assert keys(client, "?config=config.yaml") == []
    junk = edit(client, [{"op": "set", "path": ["schema", "declared_fks"], "value": ["x", 3]}])
    assert junk.status_code == 200
    assert keys(client, "?config=config.yaml") == []


def test_removing_the_last_declaration_removes_the_setting(client):
    edit(client, [{"op": "set", "path": ["schema", "declared_fks"], "value": [DECLARED]}])
    reply = edit(client, [{"op": "delete", "path": ["schema", "declared_fks"]}])
    assert reply.status_code == 200
    assert keys(client, "?config=config.yaml") == []
