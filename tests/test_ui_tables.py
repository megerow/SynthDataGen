"""The Run screen's table options through the API: skip, plan, and empty-first with confirmation."""

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthgen.ui import runs as runs_module
from synthgen.ui.app import create_app

PATENTS_DDL = Path(__file__).parent.parent / "examples" / "patents" / "schema.sql"
TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"
SERVER = "sandbox.contoso.example.net"


def make_safety(tmp_path, monkeypatch, allow_empty):
    base = tmp_path / "safety"
    base.mkdir(exist_ok=True)
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(
        f"sql_server_allowlist: [{SERVER}]\nallow_empty_tables: {allow_empty}\n"
        "protected_tables: [audit_log]\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    make_safety(tmp_path, monkeypatch, "true")
    app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user="alice")
    with TestClient(app, base_url=HOST) as c:
        c.headers.update({"X-Synthgen-Token": TOKEN})
        c.post("/api/projects", data={"name": "Patents", "description": "d"},
               files={"ddl": ("schema.sql", io.BytesIO(PATENTS_DDL.read_bytes()), "text/plain")})
        yield c


def body(**extra):
    base = {"project": "Patents", "action": "load_sqlserver", "sqlserver": SERVER,
            "database": "devdb", "existing_schema": True}
    return {**base, **extra}


@pytest.fixture()
def reaches_the_start(monkeypatch):
    """A request that passes every check stops at the concurrency limit instead of running."""
    monkeypatch.setattr(runs_module, "MAX_CONCURRENT", 0)


def test_the_command_line_carries_the_table_options():
    command = runs_module.RunManager._command(
        runs_module.RunBody(**body(skip_tables=["Foo", "dbo.Bar"], empty_first=True,
                                   confirm_database="devdb")),
        Path("c.yaml"), Path("run"), [])
    tail = command[command.index("--existing-schema"):]
    assert tail == ["--existing-schema", "--skip-table", "Foo", "--skip-table", "dbo.Bar",
                    "--empty-first", "--confirm-database", "devdb"]
    plan = runs_module.RunManager._command(
        runs_module.RunBody(**body(empty_first=True, plan_only=True)),
        Path("c.yaml"), Path("run"), [])
    assert plan[-2:] == ["--empty-first", "--plan"]
    sqlite = runs_module.RunManager._command(
        runs_module.RunBody(project="Patents", action="load_sqlite", skip_tables=["Foo"]),
        Path("c.yaml"), Path("run"), [])
    assert sqlite[-2:] == ["--skip-table", "Foo"]


def test_emptying_needs_the_locked_setting(tmp_path, monkeypatch, client, reaches_the_start):
    make_safety(tmp_path, monkeypatch, "false")
    resp = client.post("/api/runs", json=body(empty_first=True, plan_only=True))
    assert resp.status_code == 403 and "allow_empty_tables" in resp.json()["error"]


def test_emptying_needs_existing_tables_and_not_replace(client, reaches_the_start):
    resp = client.post("/api/runs", json=body(empty_first=True, existing_schema=False,
                                              confirm_database="devdb"))
    assert resp.status_code == 400 and "already exist" in resp.json()["error"]
    resp = client.post("/api/runs", json=body(empty_first=True, replace=True,
                                              confirm_database="devdb"))
    assert resp.status_code == 400 and "not both" in resp.json()["error"]


def test_the_database_name_must_be_typed_to_confirm_but_not_to_see_the_plan(
        client, reaches_the_start):
    for typed in (None, "", "other", "DEVDB"):
        resp = client.post("/api/runs", json=body(empty_first=True, confirm_database=typed))
        assert resp.status_code == 400 and "type the database name" in resp.json()["error"]
    assert client.post("/api/runs", json=body(empty_first=True, plan_only=True)
                       ).status_code == 429          # passed every check
    assert client.post("/api/runs", json=body(empty_first=True, confirm_database="devdb")
                       ).status_code == 429


def test_skipping_is_available_for_both_database_loads_and_is_validated(client, reaches_the_start):
    assert client.post("/api/runs", json=body(skip_tables=["Foo"])).status_code == 429
    assert client.post("/api/runs", json={"project": "Patents", "action": "load_sqlite",
                                          "skip_tables": ["Foo"]}).status_code == 429
    for bad in ("a;b", "x]--", "", "a" * 129):
        resp = client.post("/api/runs", json=body(skip_tables=[bad]))
        assert resp.status_code == 400 and "plain table name" in resp.json()["error"]


def test_table_options_do_not_apply_to_validate_or_generate(client):
    for extra in ({"skip_tables": ["Foo"]}, {"empty_first": True}, {"plan_only": True}):
        resp = client.post("/api/runs", json={"project": "Patents", "action": "validate", **extra})
        assert resp.status_code == 400 and "only applies to a database load" in resp.json()["error"]


def test_the_plan_is_for_sql_server_only(client):
    resp = client.post("/api/runs", json={"project": "Patents", "action": "load_sqlite",
                                          "plan_only": True})
    assert resp.status_code == 400 and "SQL Server" in resp.json()["error"]


def test_the_safety_page_shows_the_emptying_setting_and_the_protected_tables(client):
    page = client.get("/api/safety").json()
    assert page["empty_tables_allowed"] is True
    assert page["protected_tables"] == ["__EFMigrationsHistory", "audit_log"]


def edit(client, ops):
    return client.post("/api/projects/Patents/config/config.yaml/edit", json={"ops": ops})


def test_the_skip_list_is_a_normal_draft_setting_and_is_checked_as_you_edit(client):
    tables = client.get("/api/projects/Patents/tables").json()
    leaf = next(t for t in tables if not any(
        fk["ref_table"] == t for info in tables.values() for fk in info["foreign_keys"]))
    ok = edit(client, [{"op": "set", "path": ["load", "skip_tables"], "value": [leaf]}])
    assert ok.status_code == 200 and ok.json()["errors"] == []
    assert ok.json()["data"]["load"]["skip_tables"] == [leaf]
    parent = next(t for t in tables if any(
        fk["ref_table"] == t and name != t for name, info in tables.items()
        for fk in info["foreign_keys"]))
    bad = edit(client, [{"op": "set", "path": ["load", "skip_tables"], "value": [parent]}])
    assert bad.status_code == 200 and any("skip" in e for e in bad.json()["errors"])
    gone = edit(client, [{"op": "delete", "path": ["load", "skip_tables"]}])
    assert gone.status_code == 200 and gone.json()["errors"] == []


def test_windows_sign_in_is_refused_and_not_advertised_inside_docker(
        tmp_path, monkeypatch, client):
    monkeypatch.setenv("SYNTHGEN_IN_DOCKER", "1")
    base = tmp_path / "safety-docker"
    base.mkdir()
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(
        f"sql_server_allowlist: [{SERVER}]\nwindows_authentication: true\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    page = client.get("/api/safety").json()
    assert page["in_docker"] is True and page["windows_login_allowed"] is True
    resp = client.post("/api/runs", json=body(auth="windows"))
    assert resp.status_code == 400 and "not available in the Docker image" in resp.json()["error"]
    monkeypatch.delenv("SYNTHGEN_IN_DOCKER")
    assert client.get("/api/safety").json()["in_docker"] is False
