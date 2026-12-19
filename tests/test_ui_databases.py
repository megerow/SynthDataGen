"""The database drop-down's web endpoint (list only) and the prefix rule on loads."""

import pytest
from fastapi.testclient import TestClient

from synthgen.ui import databases as databases_module
from synthgen.ui import runs as runs_module
from synthgen.ui.app import create_app

SERVER = "sandbox-sql.database.windows.net"
TOKEN = "t"
HOST = "http://127.0.0.1:8765"


class Server:
    """A fake logical server, as in test_databases.py."""

    def __init__(self, databases=("master", "synth-one", "payroll")):
        self.databases = list(databases)
        self.statements = []

    def __call__(self, conn_str, attrs):
        return Connection(self)


class Connection:
    def __init__(self, server):
        self.server = server

    def cursor(self):
        return Cursor(self.server)

    def close(self):
        pass


class Cursor:
    def __init__(self, server):
        self.server, self._rows = server, []

    def execute(self, sql, params=()):
        if "dm_exec_connections" in sql:
            self._rows = [("TRUE",)]
            return
        self.server.statements.append(sql)
        if sql.startswith("SELECT name"):
            self._rows = [(n,) for n in self.server.databases]

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


def write_safety(tmp_path, monkeypatch, extra):
    base = tmp_path / "safety"
    base.mkdir(exist_ok=True)
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(
        f"sql_server_allowlist: [{SERVER}]\nsql_authentication: true\n{extra}", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    monkeypatch.setenv("SYNTHGEN_SQL_UID", "synthapp")
    monkeypatch.setenv("SYNTHGEN_SQL_PWD", "pw-NEVER-IN-A-REPLY")


@pytest.fixture()
def server(monkeypatch):
    fake = Server()
    monkeypatch.setattr(databases_module, "_connect", fake)
    return fake


@pytest.fixture()
def make_client(tmp_path):
    def make():
        app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user="alice")
        client = TestClient(app, base_url=HOST)
        client.headers.update({"X-Synthgen-Token": TOKEN})
        return client
    return make


def ask(client, **params):
    return client.get("/api/sqlserver/databases", params={"server": SERVER, "auth": "sql",
                                                           **params})


def test_the_list_is_off_without_a_prefix(tmp_path, monkeypatch, server, make_client):
    write_safety(tmp_path, monkeypatch, "")
    body = ask(make_client()).json()
    assert body["enabled"] is False and body["databases"] == []
    assert server.statements == []                      # nothing was asked of the server


def test_the_list_shows_only_prefixed_databases(tmp_path, monkeypatch, server, make_client):
    write_safety(tmp_path, monkeypatch, "sql_database_prefix: synth-\n")
    reply = ask(make_client())
    body = reply.json()
    assert body["enabled"] and body["prefix"] == "synth-"
    assert body["databases"] == ["synth-one"]
    assert "pw-NEVER-IN-A-REPLY" not in reply.text
    assert server.statements == ["SELECT name FROM sys.databases"]


def test_other_sign_in_modes_get_a_clear_message_and_an_empty_list(
        tmp_path, monkeypatch, server, make_client):
    write_safety(tmp_path, monkeypatch, "sql_database_prefix: synth-\n")
    body = ask(make_client(), auth="interactive").json()
    assert body["databases"] == [] and "SQL login" in body["message"]
    assert server.statements == []


def test_a_server_off_the_allowlist_is_refused(tmp_path, monkeypatch, server, make_client):
    write_safety(tmp_path, monkeypatch, "sql_database_prefix: synth-\n")
    reply = ask(make_client(), server="evil.example.net")
    assert reply.status_code == 403 and server.statements == []


def test_a_list_failure_is_a_message_with_a_hint_not_an_error(tmp_path, monkeypatch, make_client):
    write_safety(tmp_path, monkeypatch, "sql_database_prefix: synth-\n")

    def refuse(conn_str, attrs):
        raise RuntimeError("Login failed for user. (18456)")
    monkeypatch.setattr(databases_module, "_connect", refuse)
    body = ask(make_client()).json()
    assert body["databases"] == [] and "could not list" in body["message"]
    assert "sql-database-picker.md" in body["message"]


def test_there_is_no_way_to_create_a_database_from_the_app(tmp_path, monkeypatch, server,
                                                           make_client):
    write_safety(tmp_path, monkeypatch, "sql_database_prefix: synth-\n")
    reply = make_client().post("/api/sqlserver/databases",
                               json={"server": SERVER, "name": "synth-new", "auth": "sql"})
    assert reply.status_code in {404, 405}
    assert not any("CREATE" in s for s in server.statements)


def test_the_prefix_rule_is_in_the_run_checks(tmp_path, monkeypatch):
    write_safety(tmp_path, monkeypatch, "sql_database_prefix: synth-\n")
    body = runs_module.RunBody(project="P", action="load_sqlserver", sqlserver=SERVER,
                               database="payroll", auth="sql")
    manager = runs_module.RunManager.__new__(runs_module.RunManager)
    with pytest.raises(runs_module.UiError, match="must start with"):
        manager._check_sqlserver(body)


def test_the_safety_page_reports_the_prefix(tmp_path, monkeypatch, server, make_client):
    write_safety(tmp_path, monkeypatch, "sql_database_prefix: synth-\n")
    picker = make_client().get("/api/safety").json()["database_picker"]
    assert picker == {"enabled": True, "prefix": "synth-"}
