import json
from pathlib import Path

import pytest

from fakes_sqlserver import TOKEN, Connector, FakeCredential, FakeDb
from synthgen import cli
from synthgen.cli import main
from synthgen.loaders import sqlserver

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"
SERVER = "sandbox-sql.database.windows.net"


@pytest.fixture()
def allowed(tmp_path, monkeypatch):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(f"sql_server_allowlist: [{SERVER}]\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))


@pytest.fixture()
def fake_server(monkeypatch):
    db = FakeDb()
    connector = Connector(db)
    monkeypatch.setattr(sqlserver, "_default_connect", connector)
    monkeypatch.setattr(cli, "_credential", lambda args: FakeCredential())
    return db, connector


def test_load_to_sql_server_end_to_end_with_manifest(allowed, fake_server, tmp_path, capsys,
                                                    monkeypatch):
    monkeypatch.chdir(tmp_path)
    db, connector = fake_server
    code = main(["load", str(EXAMPLE), "--sqlserver", SERVER, "--database", "devdb"])
    out = capsys.readouterr()
    assert code == 0, out.err
    assert f"loaded 18909 rows into 12 tables in {SERVER}/devdb" in out.out
    assert db.commits == 1 and TOKEN not in out.out + out.err
    manifest = json.loads(next((tmp_path / "out").glob("*.sqlserver.manifest.json"))
                          .read_text(encoding="utf-8"))
    assert manifest["target"]["type"] == "sqlserver"
    assert manifest["target"]["server"] == SERVER and manifest["target"]["database"] == "devdb"
    assert len(manifest["target"]["created_tables"]) == 12
    assert "Encrypt=yes" in connector.calls[0][0]


def test_load_refuses_a_server_that_is_not_allowlisted(fake_server, capsys):
    db, connector = fake_server
    code = main(["load", str(EXAMPLE), "--sqlserver", "rogue.database.windows.net",
                 "--database", "devdb"])
    assert code == 1
    assert "not on the allowlist" in capsys.readouterr().err
    assert connector.calls == []


def test_load_argument_errors(allowed, fake_server, capsys):
    assert main(["load", str(EXAMPLE), "--sqlserver", SERVER]) == 1
    assert "--database is required" in capsys.readouterr().err
    assert main(["load", str(EXAMPLE), "--sqlite", "x.db", "--sqlserver", SERVER,
                 "--database", "d"]) == 2
    assert main(["load", str(EXAMPLE)]) == 2


def test_check_target_prints_each_result(allowed, fake_server, capsys):
    code = main(["check-target", "--sqlserver", SERVER, "--database", "devdb"])
    out = capsys.readouterr().out
    assert code == 0
    for name in ("allowlist", "sign-in", "connect", "encrypted-session", "permission:INSERT"):
        assert f"[ok] {name}:" in out


def test_check_target_exit_code_reflects_failures(allowed, monkeypatch, capsys):
    db = FakeDb(perms={"CREATE TABLE": 0, "INSERT": 1, "SELECT": 1, "ALTER": 1})
    monkeypatch.setattr(sqlserver, "_default_connect", Connector(db))
    monkeypatch.setattr(cli, "_credential", lambda args: FakeCredential())
    assert main(["check-target", "--sqlserver", SERVER, "--database", "devdb"]) == 1
    assert "[FAIL] permission:CREATE TABLE" in capsys.readouterr().out
    assert main(["check-target", "--sqlserver", SERVER, "--database", "devdb",
                 "--existing-schema"]) == 0


def test_check_target_unlisted_server_and_missing_arguments(fake_server, capsys):
    assert main(["check-target", "--sqlserver", "rogue.example.test", "--database", "d"]) == 1
    assert "[FAIL] allowlist" in capsys.readouterr().out
    assert main(["check-target"]) == 2


def test_cli_exposes_no_way_to_relax_tls_or_pass_secrets():
    """No command-line option can carry a secret or weaken encryption (a SQL login is read
    from the environment, so the only trace in --help is the name of the variables)."""
    parser = cli.build_parser()
    load = parser._subparsers._group_actions[0].choices["load"]  # noqa: SLF001
    flags = " ".join(load._option_string_actions).lower()  # noqa: SLF001
    for word in ("password", "encrypt", "trustservercertificate", "secret", "token", "pwd", "uid"):
        assert word not in flags


def test_check_target_with_config_passes_for_a_clean_ddl(allowed, fake_server, capsys):
    code = main(["check-target", "--sqlserver", SERVER, "--database", "devdb",
                 "--config", str(EXAMPLE)])
    out = capsys.readouterr().out
    assert code == 0
    assert "[ok] azure-sql-compatibility: no known incompatible constructs" in out


def test_check_target_with_config_fails_for_a_ddl_azure_rejects(allowed, fake_server, tmp_path,
                                                                capsys):
    ddl = ["CREATE ASSEMBLY a FROM 'x.dll';", "CREATE TABLE t (id INT NOT NULL PRIMARY KEY);"]
    (tmp_path / "s.sql").write_text("\n".join(ddl), encoding="utf-8")
    config = ["version: 1", "seed: 1", "schema: {ddl: s.sql}", "volumes: {t: 2}"]
    (tmp_path / "c.yaml").write_text("\n".join(config) + "\n", encoding="utf-8")
    code = main(["check-target", "--sqlserver", SERVER, "--database", "devdb",
                 "--config", str(tmp_path / "c.yaml")])
    out = capsys.readouterr().out
    assert code == 1
    assert "[FAIL] azure-sql-compatibility: line 1: error: CLR assemblies" in out


def test_compatibility_is_not_applied_to_other_hosts(tmp_path, monkeypatch, capsys):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text("sql_server_allowlist: [sql01.corp.example.test]\n",
                                      encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    monkeypatch.setattr(sqlserver, "_default_connect", Connector(FakeDb()))
    monkeypatch.setattr(cli, "_credential", lambda args: FakeCredential())
    code = main(["check-target", "--sqlserver", "sql01.corp.example.test", "--database", "d",
                 "--config", str(EXAMPLE)])
    assert code == 0
    assert "azure-sql-compatibility: not applied" in capsys.readouterr().out
