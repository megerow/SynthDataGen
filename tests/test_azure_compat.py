from pathlib import Path

import pytest

from fakes_sqlserver import Connector, FakeCredential, FakeDb
from synthgen.config import load_config
from synthgen.engine import generate_dataset
from synthgen.loaders.sqlserver import SqlServerLoader, SqlServerTarget
from synthgen.safety import load_safety
from synthgen.schema.azure import check_azure_sql_database, is_azure_sql_database_host

EXAMPLE_DIR = Path(__file__).parent.parent / "examples" / "legal_schema"


def issues(sql):
    return [(i.severity, i.line) for i in check_azure_sql_database(sql)]


def messages(sql):
    return " | ".join(i.message for i in check_azure_sql_database(sql))


def test_the_example_schema_has_no_known_problems():
    assert check_azure_sql_database((EXAMPLE_DIR / "schema.sql").read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(("sql", "fragment"), [
    ("CREATE DATABASE x;", "creating or altering a database"),
    ("ALTER DATABASE x SET RECOVERY SIMPLE;", "creating or altering a database"),
    ("CREATE TABLE t (id INT, doc VARBINARY(MAX) FILESTREAM);", "FILESTREAM"),
    ("CREATE ASSEMBLY a FROM 'x.dll';", "CLR assemblies"),
    ("CREATE TABLE c (id INT, p INT REFERENCES otherdb.dbo.parent (id));", "another database"),
])
def test_known_unsupported_constructs_are_errors(sql, fragment):
    found = check_azure_sql_database(sql)
    assert any(i.severity == "error" and fragment in i.message for i in found)


def test_use_is_only_a_warning_because_the_loader_skips_it():
    found = check_azure_sql_database("USE salesdb;\nCREATE TABLE t (id INT);")
    assert [(i.severity, i.line) for i in found] == [("warning", 1)]
    assert "skips it" in found[0].message


@pytest.mark.parametrize(("sql", "fragment"), [
    ("CREATE TABLE t (id INT) WITH (MEMORY_OPTIMIZED = ON);", "service tier"),
    ("CREATE TABLE t (id INT) ON [Archive];", "filegroup 'Archive'"),
    ("CREATE LOGIN bob WITH PASSWORD = 'x';", "logins"),
])
def test_tier_or_setup_dependent_constructs_are_warnings(sql, fragment):
    found = check_azure_sql_database(sql)
    assert found and all(i.severity == "warning" for i in found)
    assert fragment in messages(sql)


def test_primary_and_default_filegroups_are_fine():
    assert check_azure_sql_database("CREATE TABLE t (id INT) ON [PRIMARY];") == []
    assert check_azure_sql_database("CREATE TABLE t (id INT) ON [DEFAULT];") == []


def test_comments_are_ignored_and_line_numbers_are_kept():
    sql = "-- USE nothing\n/* CREATE DATABASE x;\n FILESTREAM */\nUSE real_db;\n"
    assert issues(sql) == [("warning", 4)]


def test_two_part_references_and_ordinary_ddl_do_not_trigger():
    sql = ("CREATE TABLE p (id INT PRIMARY KEY);\n"
           "CREATE TABLE c (id INT, p_id INT REFERENCES dbo.p (id));\n")
    assert check_azure_sql_database(sql) == []


@pytest.mark.parametrize(("host", "expected"), [
    ("sandbox.database.windows.net", True), ("SANDBOX.Database.Windows.Net.", True),
    ("mi.abc123.database.windows.net", True), ("sql01.corp.example.test", False),
    ("evil-database.windows.net.example.com", False),
])
def test_azure_sql_database_host_detection(host, expected):
    assert is_azure_sql_database_host(host) is expected


# --- the loader applies it ----------------------------------------------------------------------


@pytest.fixture()
def allowed(tmp_path, monkeypatch):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(
        "sql_server_allowlist: [sandbox.database.windows.net, onprem.corp.example.test]\n",
        encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    return load_safety()


def project_with_ddl(tmp_path, ddl):
    (tmp_path / "s.sql").write_text(ddl, encoding="utf-8")
    (tmp_path / "c.yaml").write_text(
        "version: 1\nseed: 1\nschema: {ddl: s.sql}\nvolumes: {t: 3}\n", encoding="utf-8")
    return generate_dataset(load_config(tmp_path / "c.yaml"))


def test_loader_skips_use_and_loads_on_azure(tmp_path, allowed):
    ds = project_with_ddl(tmp_path, "USE salesdb;\nCREATE TABLE t (id INT NOT NULL PRIMARY KEY);")
    db = FakeDb()
    ldr = SqlServerLoader(SqlServerTarget("sandbox.database.windows.net", "d"), allowed,
                          FakeCredential(), connect=Connector(db))
    result = ldr.load(ds)
    assert result.rows["t"] == 3
    assert not any(s.upper().startswith("USE") for s in db.statements)
    assert any("USE <database>" in w for w in result.details["compatibility_warnings"])


def test_loader_does_not_apply_the_check_to_other_sql_server_hosts(tmp_path, allowed):
    ds = project_with_ddl(tmp_path, "USE salesdb;\nCREATE TABLE t (id INT NOT NULL PRIMARY KEY);")
    ldr = SqlServerLoader(SqlServerTarget("onprem.corp.example.test", "d"), allowed,
                          FakeCredential(), connect=Connector(FakeDb()))
    assert ldr.load(ds).rows["t"] == 3


def test_warnings_do_not_block_an_azure_load(tmp_path, allowed):
    ds = project_with_ddl(tmp_path, "CREATE TABLE t (id INT NOT NULL PRIMARY KEY) ON [PRIMARY];")
    ldr = SqlServerLoader(SqlServerTarget("sandbox.database.windows.net", "d"), allowed,
                          FakeCredential(), connect=Connector(FakeDb()))
    assert ldr.load(ds).rows["t"] == 3
