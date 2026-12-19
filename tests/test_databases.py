"""Listing Azure SQL databases inside the locked name prefix (no real server)."""

import pytest

from fakes_sqlserver import FakeCredential
from synthgen.loaders import LoadError
from synthgen.loaders.databases import (
    database_problem,
    list_databases,
    require_database_allowed,
)
from synthgen.safety import load_safety

SERVER = "sandbox-sql.database.windows.net"


@pytest.fixture()
def safety_with(tmp_path, monkeypatch):
    def make(extra="sql_database_prefix: synth-\n"):
        base = tmp_path / "safety"
        base.mkdir(exist_ok=True)
        (base / "denylist.txt").write_text("", encoding="utf-8")
        (base / "safety.yaml").write_text(f"sql_server_allowlist: [{SERVER}]\n{extra}",
                                          encoding="utf-8")
        monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
        return load_safety()
    return make


class Server:
    """A fake logical server: a list of databases, and a record of every statement issued."""

    def __init__(self, databases=("master", "synth-one", "Synth-Two", "payroll")):
        self.databases = list(databases)
        self.statements = []
        self.connected_to = []

    def __call__(self, conn_str, attrs):
        self.connected_to.append(conn_str)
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
        if sql.startswith("SELECT name FROM sys.databases"):
            self._rows = [(n,) for n in self.server.databases]
        else:
            raise AssertionError(f"unexpected statement: {sql}")

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


# --- the name rules -------------------------------------------------------------------


@pytest.mark.parametrize("name, ok", [
    ("synth-test", True), ("SYNTH-Test_2", True), ("synth-a.b", True),
    ("payroll", False), ("master", False), ("", False),
])
def test_a_load_target_must_be_inside_the_prefix(safety_with, name, ok):
    assert (database_problem(name, safety_with()) is None) is ok


def test_the_prefix_rule_applies_only_when_one_is_set(safety_with):
    assert require_database_allowed("payroll", safety_with("")) is None
    with pytest.raises(LoadError, match="synth-"):
        require_database_allowed("payroll", safety_with())
    assert require_database_allowed("SYNTH-One", safety_with()) is None     # not case sensitive


# --- listing --------------------------------------------------------------------------


def test_the_list_holds_only_databases_with_the_prefix_and_reads_nothing_else(safety_with):
    server = Server()
    names = list_databases(SERVER, safety_with(), FakeCredential(), connect=server)
    assert names == ["synth-one", "Synth-Two"]
    assert server.statements == ["SELECT name FROM sys.databases"]
    assert "Database=master;" in server.connected_to[0]


def test_listing_is_refused_when_the_feature_is_off_or_the_server_is_not_allowed(safety_with):
    with pytest.raises(LoadError, match="not enabled"):
        list_databases(SERVER, safety_with(""), FakeCredential(), connect=Server())
    with pytest.raises(LoadError, match="allowlist"):
        list_databases("other.database.windows.net", safety_with(), FakeCredential(),
                       connect=Server())


def test_a_login_that_cannot_reach_master_gives_a_plain_message(safety_with):
    def refuse(conn_str, attrs):
        raise RuntimeError("Login failed for user 'x'")
    with pytest.raises(LoadError, match="could not list"):
        list_databases(SERVER, safety_with(), FakeCredential(), connect=refuse)
