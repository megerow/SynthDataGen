"""Leaving tables and columns out: the panel's endpoint, and every screen following the draft."""

import io

import pytest
from fastapi.testclient import TestClient

from synthgen.ui.app import create_app

TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"
DDL = """
CREATE TABLE PB.Company (CompanyID INT NOT NULL PRIMARY KEY, Name NVARCHAR(40) NULL,
                         Audit NVARCHAR(20) NULL);
CREATE TABLE PB.Deal (DealID INT NOT NULL PRIMARY KEY, CompanyID INT NOT NULL, Note NVARCHAR(20));
CREATE TABLE HR.Person (PersonID INT NOT NULL PRIMARY KEY);
"""
LINK = {"table": "PB.Deal", "columns": ["CompanyID"],
        "references": {"table": "PB.Company", "columns": ["CompanyID"]}}
BASE = "/api/projects/Pb"


def make_client(tmp_path, user):
    app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user=user)
    return TestClient(app, base_url=HOST, headers={"X-Synthgen-Token": TOKEN})


@pytest.fixture()
def client(tmp_path):
    with make_client(tmp_path, "alice") as c:
        c.post("/api/projects", data={"name": "Pb", "description": "d"},
               files={"ddl": ("schema.sql", io.BytesIO(DDL.encode()), "text/plain")})
        yield c


def edit(client, ops):
    reply = client.post(f"{BASE}/config/config.yaml/edit", json={"ops": ops})
    assert reply.status_code == 200, reply.text


def link(client):
    edit(client, [{"op": "set", "path": ["schema", "declared_fks"], "value": [LINK]}])


def panel(client):
    body = client.get(f"{BASE}/exclusions?config=config.yaml").json()
    return {t["name"]: t for t in body["tables"]}


def test_the_panel_lists_everything_with_who_needs_what_and_why_a_column_is_protected(client):
    link(client)
    tables = panel(client)
    assert sorted(tables) == ["HR.Person", "PB.Company", "PB.Deal"]
    assert tables["PB.Company"]["required_by"] == ["PB.Deal"]
    columns = {c["name"]: c for c in tables["PB.Company"]["columns"]}
    assert "primary key" in columns["CompanyID"]["protected"]
    assert columns["Audit"]["protected"] == "" and not columns["Audit"]["excluded"]
    deal = {c["name"]: c for c in tables["PB.Deal"]["columns"]}
    assert "foreign key" in deal["CompanyID"]["protected"]
    assert deal["Note"]["protected"] == ""


def test_a_table_left_out_disappears_from_the_diagram_and_the_pickers_but_not_the_panel(client):
    edit(client, [{"op": "set", "path": ["exclude_tables"], "value": ["HR.Person"]}])
    assert "HR.Person" not in client.get(f"{BASE}/tables?config=config.yaml").json()
    assert "Person" not in client.get(f"{BASE}/erd?config=config.yaml").json()["mermaid"]
    docs = client.get(f"{BASE}/docs?config=config.yaml").json()
    assert [t["name"] for t in docs["dictionary"]["tables"]] == ["PB.Company", "PB.Deal"]
    assert panel(client)["HR.Person"]["excluded"] is True
    edit(client, [{"op": "delete", "path": ["exclude_tables"]}])
    assert "HR.Person" in client.get(f"{BASE}/tables?config=config.yaml").json()


def test_a_column_left_out_disappears_from_the_pickers_and_the_dictionary(client):
    edit(client, [{"op": "set", "path": ["tables", "PB.Deal", "exclude_columns"],
                   "value": ["Note"]}])
    picker = client.get(f"{BASE}/tables?config=config.yaml").json()
    cols = [c["name"] for c in picker["PB.Deal"]["columns"]]
    assert cols == ["DealID", "CompanyID"]
    docs = client.get(f"{BASE}/docs?config=config.yaml").json()
    deal = next(t for t in docs["dictionary"]["tables"] if t["name"] == "PB.Deal")
    assert [c["name"] for c in deal["columns"]] == ["DealID", "CompanyID"]
    note = next(c for c in panel(client)["PB.Deal"]["columns"] if c["name"] == "Note")
    assert note["excluded"] is True


def test_a_refused_choice_is_explained_and_the_screens_ignore_it(client):
    link(client)
    edit(client, [{"op": "set", "path": ["exclude_tables"], "value": ["PB.Company"]}])
    body = client.get(f"{BASE}/exclusions?config=config.yaml").json()
    assert any("cannot be left out while PB.Deal" in p for p in body["problems"])
    assert "PB.Company" in client.get(f"{BASE}/tables?config=config.yaml").json()


def test_another_users_draft_does_not_change_what_someone_else_sees(tmp_path):
    with make_client(tmp_path, "alice") as a:
        a.post("/api/projects", data={"name": "Pb", "description": "d"},
               files={"ddl": ("schema.sql", io.BytesIO(DDL.encode()), "text/plain")})
        edit(a, [{"op": "set", "path": ["exclude_tables"], "value": ["HR.Person"]}])
    with make_client(tmp_path, "bob") as b:
        assert "HR.Person" in b.get(f"{BASE}/tables?config=config.yaml").json()


def test_the_settings_page_has_the_tables_panel(client):
    script = client.get("/static/settings.js").text
    for needle in ("tablesPanel", "/exclusions?config=", "Include everything again",
                   "'exclude_tables'", "exclude_columns"):
        assert needle in script, needle
    assert "exclude_tables" in client.get("/static/glossary.js").text
