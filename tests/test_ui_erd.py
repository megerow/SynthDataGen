"""The diagram endpoint: draft links appear, bad filters are refused, drafts stay private."""

import io

import pytest
from fastapi.testclient import TestClient

from synthgen.ui.app import create_app

TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"
DDL = """
CREATE TABLE PB.Company (CompanyID INT NOT NULL PRIMARY KEY, [VC Name] NVARCHAR(40) NULL);
CREATE TABLE PB.Deal (DealID INT NOT NULL PRIMARY KEY, CompanyID INT NOT NULL, Note NVARCHAR(20));
CREATE TABLE HR.Person (PersonID INT NOT NULL PRIMARY KEY);
"""
LINK = {"table": "PB.Deal", "columns": ["CompanyID"],
        "references": {"table": "PB.Company", "columns": ["CompanyID"]}}


def make_client(tmp_path, user):
    """A test client for the app, signed in as ``user``."""
    app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user=user)
    return TestClient(app, base_url=HOST, headers={"X-Synthgen-Token": TOKEN})


@pytest.fixture()
def client(tmp_path):
    """A client with the sample project created for alice."""
    with make_client(tmp_path, "alice") as c:
        c.post("/api/projects", data={"name": "Pb", "description": "d"},
               files={"ddl": ("schema.sql", io.BytesIO(DDL.encode()), "text/plain")})
        yield c


def declare(client):
    """Declare the sample link in alice's draft."""
    ops = [{"op": "set", "path": ["schema", "declared_fks"], "value": [LINK]}]
    reply = client.post("/api/projects/Pb/config/config.yaml/edit", json={"ops": ops})
    assert reply.status_code == 200


def erd(client, query=""):
    """GET the diagram endpoint with the given query string."""
    return client.get(f"/api/projects/Pb/erd{query}")


def test_without_a_config_only_the_ddls_own_keys_are_drawn(client):
    declare(client)
    body = erd(client).json()
    assert body["tables"] == ["HR.Person", "PB.Company", "PB.Deal"]
    assert body["links"] == 0 and body["truncated"] is False
    assert body["mermaid"].startswith("erDiagram\n")


def test_a_draft_link_appears_dashed_when_the_config_is_named(client):
    assert erd(client, "?config=config.yaml").json()["links"] == 0
    declare(client)
    body = erd(client, "?config=config.yaml").json()
    assert body["links"] == 1
    assert 'PB_Company ||..o{ PB_Deal : "CompanyID"' in body["mermaid"]


def test_another_users_draft_is_not_used(client, tmp_path):
    declare(client)
    with make_client(tmp_path, "bob") as other:
        assert erd(other, "?config=config.yaml").json()["links"] == 0


def test_filters_and_detail_are_passed_through(client):
    declare(client)
    body = erd(client, "?config=config.yaml&schema=PB&around=PB.Company&depth=1&detail=all").json()
    assert body["tables"] == ["PB.Company", "PB.Deal"]
    assert 'nvarchar VC_Name "VC Name"' in body["mermaid"]
    assert body["schemas"] == ["HR", "PB"] and len(body["all_tables"]) == 3


@pytest.mark.parametrize("query, words", [
    ("?around=PB.Nope", "no table"),
    ("?schema=XX", "no schema"),
    ("?around=PB.Deal&depth=99", "depth"),
    ("?detail=everything", "detail"),
])
def test_a_bad_filter_gives_a_clear_400(client, query, words):
    reply = erd(client, query)
    assert reply.status_code == 400
    assert words in reply.json()["error"]


def test_an_unknown_config_or_project_is_a_404(client):
    assert erd(client, "?config=nope.yaml").status_code == 404
    assert client.get("/api/projects/Missing/erd").status_code == 404


def test_the_diagram_holds_names_only(client):
    declare(client)
    text = erd(client, "?config=config.yaml&detail=all").json()["mermaid"]
    assert "alice" not in text and "@" not in text
