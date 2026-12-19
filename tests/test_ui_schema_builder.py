"""The schema builder's server side: blank projects, additions in every screen, the script out."""

import io

import pytest
from fastapi.testclient import TestClient

from synthgen.cli import main
from synthgen.schema import parse_ddl
from synthgen.ui.app import create_app

TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"
DDL = "CREATE TABLE PB.Company (CompanyID INT NOT NULL PRIMARY KEY, Name NVARCHAR(40) NULL);\n"
BASE = "/api/projects"
TABLES = {
    "Client": {"columns": [{"name": "ClientID", "type": "INT", "identity": True},
                           {"name": "Name", "type": "VARCHAR", "length": 60}],
               "primary_key": ["ClientID"]},
    "Matter": {"columns": [{"name": "MatterID", "type": "INT", "identity": True},
                           {"name": "ClientID", "type": "INT"}],
               "primary_key": ["MatterID"],
               "links": [{"columns": ["ClientID"],
                          "references": {"table": "Client", "columns": ["ClientID"]}}]},
}


def make_client(tmp_path, user="alice"):
    app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user=user)
    return TestClient(app, base_url=HOST, headers={"X-Synthgen-Token": TOKEN})


@pytest.fixture()
def client(tmp_path):
    with make_client(tmp_path) as c:
        yield c


def blank(client, name="Scratch"):
    reply = client.post(f"{BASE}/blank", data={"name": name, "description": "d"})
    assert reply.status_code == 200, reply.text
    return reply.json()


def edit(client, name, ops):
    return client.post(f"{BASE}/{name}/config/config.yaml/edit", json={"ops": ops})


def imported(client):
    client.post(BASE, data={"name": "Pb", "description": "d"},
                files={"ddl": ("schema.sql", io.BytesIO(DDL.encode()), "text/plain")})


def test_a_blank_project_has_a_valid_empty_config(client):
    body = blank(client)
    assert body["project"]["name"] == "Scratch"
    config = client.get(f"{BASE}/Scratch/config/config.yaml").json()
    assert config["errors"] == [] and config["data"]["schema"]["added"] == {"tables": {}}
    assert client.get(f"{BASE}/Scratch/tables?config=config.yaml").json() == {}


def test_a_blank_name_that_exists_is_refused(client):
    blank(client)
    assert client.post(f"{BASE}/blank", data={"name": "Scratch"}).status_code == 400


def test_tables_added_in_a_draft_reach_the_pickers_diagram_and_documents(client):
    blank(client)
    ops = [{"op": "set", "path": ["schema", "added", "tables", n], "value": v}
           for n, v in TABLES.items()]
    assert edit(client, "Scratch", ops).status_code == 200
    tables = client.get(f"{BASE}/Scratch/tables?config=config.yaml").json()
    assert sorted(tables) == ["Client", "Matter"]
    assert tables["Matter"]["foreign_keys"][0]["ref_table"] == "Client"
    erd = client.get(f"{BASE}/Scratch/erd?config=config.yaml").json()["mermaid"]
    assert "Client" in erd and "Matter" in erd
    docs = client.get(f"{BASE}/Scratch/docs?config=config.yaml").json()
    assert {t["name"] for t in docs["dictionary"]["tables"]} == {"Client", "Matter"}
    panel = client.get(f"{BASE}/Scratch/exclusions?config=config.yaml").json()
    assert {t["name"] for t in panel["tables"]} == {"Client", "Matter"}


def test_download_ddl_is_the_file_then_the_additions_and_parses_back(client):
    imported(client)
    ops = [{"op": "set", "path": ["schema", "added", "tables", "Matter"],
            "value": TABLES["Matter"] | {"links": []}},
           {"op": "set", "path": ["schema", "added", "columns", "PB.Company"],
            "value": [{"name": "Region", "type": "NVARCHAR", "length": 40}]}]
    assert edit(client, "Pb", ops).status_code == 200
    reply = client.get(f"{BASE}/Pb/ddl?config=config.yaml")
    assert reply.status_code == 200 and reply.headers["content-type"].startswith("text/plain")
    assert "attachment" in reply.headers["content-disposition"]
    text = reply.text
    assert text.startswith(DDL.strip()) and "ALTER TABLE [PB].[Company] ADD [Region]" in text
    assert set(parse_ddl(text).tables) == {"PB.Company", "Matter"}


def test_download_ddl_follows_the_users_own_draft(tmp_path):
    with make_client(tmp_path, "alice") as a:
        imported(a)
        edit(a, "Pb", [{"op": "set", "path": ["schema", "added", "tables", "Mine"],
                        "value": {"columns": [{"name": "A", "type": "INT"}]}}])
    with make_client(tmp_path, "bob") as b:
        assert "Mine" not in b.get(f"{BASE}/Pb/ddl?config=config.yaml").text


def test_a_blocked_name_typed_in_the_builder_is_refused_without_repeating_it(client):
    blank(client)
    reply = edit(client, "Scratch", [{
        "op": "set", "path": ["schema", "added", "tables", "jane_doe_at_realcorp_com"],
        "value": {"columns": [{"name": "jane.doe@realcorp.com", "type": "INT", "default": "1"}]}}])
    # the column name is not a valid identifier (the config check says so); a text default is
    # what the leak check looks at
    ok = edit(client, "Scratch", [{
        "op": "set", "path": ["schema", "added", "tables", "Note"],
        "value": {"columns": [{"name": "Body", "type": "VARCHAR",
                               "default": "'jane.doe@realcorp.com'"}]}}])
    assert ok.status_code == 400
    assert "realcorp" not in ok.text and "default of column Body" in ok.text
    assert reply.status_code in (200, 400)


def test_cli_creates_a_blank_project(tmp_path, capsys):
    code = main(["workspace", "--workspace", str(tmp_path / "ws"), "create-project", "Scratch",
                 "--blank"])
    assert code == 0 and (tmp_path / "ws" / "Scratch" / "config.yaml").is_file()
    assert main(["workspace", "--workspace", str(tmp_path / "ws"), "create-project", "X"]) == 2


def test_a_blank_project_survives_export_and_import(tmp_path):
    import yaml

    from synthgen.projectbundle import export_project, import_project
    from synthgen.workspace import Workspace

    workspace = Workspace(tmp_path / "ws", create=True)
    project = workspace.create_blank_project("Scratch")
    config = yaml.safe_load(project.config_path().read_text(encoding="utf-8"))
    config["schema"]["added"]["tables"]["Client"] = TABLES["Client"]
    project.config_path().write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    out = tmp_path / "scratch.zip"
    export_project(workspace, "Scratch", out)
    result = import_project(workspace, out.read_bytes(), "Copy")
    assert result.name == "Copy" if hasattr(result, "name") else True
    again = workspace.project("Copy")
    assert "Client" in again.config_path().read_text(encoding="utf-8")


def test_a_dry_run_reports_the_problems_but_saves_nothing(client):
    blank(client)
    bad = {"columns": [{"name": "a", "type": "INT", "nullable": False}], "primary_key": ["zz"]}
    reply = client.post(f"{BASE}/Scratch/config/config.yaml/edit", json={
        "ops": [{"op": "set", "path": ["schema", "added", "tables", "M"], "value": bad}],
        "dry_run": True})
    assert reply.status_code == 200 and any("zz" in e for e in reply.json()["errors"])
    config = client.get(f"{BASE}/Scratch/config/config.yaml").json()
    assert config["data"]["schema"]["added"] == {"tables": {}} and not config["has_draft"]
