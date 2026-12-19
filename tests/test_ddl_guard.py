"""The SQL Server loader runs only DDL statements it recognizes, whatever script it is given."""

import pytest

from fakes_sqlserver import Connector, FakeCredential, FakeDb
from synthgen.config import load_config
from synthgen.engine import generate_dataset
from synthgen.loaders import LoadError
from synthgen.loaders.sqlserver import SqlServerLoader, SqlServerTarget
from synthgen.safety import load_safety
from synthgen.schema.ddl_parser import classify_statement, statements_of

AZURE = "sandbox.database.windows.net"
ONPREM = "sql01.corp.example.test"
TABLE = "CREATE TABLE t (id INT NOT NULL PRIMARY KEY);"


@pytest.fixture()
def allowed(tmp_path, monkeypatch):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(f"sql_server_allowlist: [{AZURE}, {ONPREM}]\n",
                                      encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    return load_safety()


def load_with(tmp_path, allowed, ddl, host=AZURE):
    (tmp_path / "s.sql").write_text(ddl, encoding="utf-8")
    (tmp_path / "c.yaml").write_text(
        "version: 1\nseed: 1\nschema: {ddl: s.sql}\nvolumes: {t: 3}\n", encoding="utf-8")
    dataset = generate_dataset(load_config(tmp_path / "c.yaml"))
    db = FakeDb()
    loader = SqlServerLoader(SqlServerTarget(host, "d"), allowed, FakeCredential(),
                             connect=Connector(db))
    return loader, dataset, db


# --- classification ----------------------------------------------------------------------------


@pytest.mark.parametrize(("sql", "kind"), [
    ("CREATE TABLE a (id INT)", "create_table"),
    ("-- a comment\nCREATE TABLE a (id INT)", "create_table"),
    ("ALTER TABLE a ADD CONSTRAINT c CHECK (x > 0)", "alter_add"),
    ("ALTER TABLE a WITH CHECK ADD CONSTRAINT f FOREIGN KEY (x) REFERENCES b (y)", "alter_add"),
    ("CREATE UNIQUE NONCLUSTERED INDEX ix ON a (x)", "index"),
    ("CREATE SCHEMA hr", "schema"),
    ("USE salesdb", "noise"), ("SET NOCOUNT ON", "noise"),
    ("ALTER TABLE a CHECK CONSTRAINT c", "noise"),
    ("EXEC sys.sp_addextendedproperty @name = N'x'", "noise"),
    ("CREATE VIEW v AS SELECT 1", "programmable"),
    ("CREATE OR ALTER PROCEDURE p AS SELECT 1", "programmable"),
    ("CREATE TRIGGER tr ON a AFTER INSERT AS SELECT 1", "programmable"),
    ("DROP TABLE a", "forbidden"), ("TRUNCATE TABLE a", "forbidden"),
    ("DELETE FROM a", "forbidden"), ("INSERT INTO a VALUES (1)", "forbidden"),
    ("UPDATE a SET x = 1", "forbidden"), ("ALTER TABLE a DROP COLUMN x", "forbidden"),
    ("ALTER TABLE a ALTER COLUMN x INT", "forbidden"),
    ("ALTER DATABASE d SET RECOVERY SIMPLE", "setup"), ("CREATE DATABASE d", "setup"),
    ("CREATE USER u FOR LOGIN u", "setup"), ("ALTER ROLE db_owner ADD MEMBER u", "setup"),
    ("DROP DATABASE d", "forbidden"), ("GRANT SELECT ON a TO bob", "forbidden"),
    ("CREATE LOGIN bob WITH PASSWORD = 'x'", "forbidden"),
    ("CREATE TABLE otherdb.dbo.a (id INT)", "forbidden"),
    ("ALTER TABLE otherdb.dbo.a ADD x INT", "forbidden"),
    ("CREATE INDEX ix ON otherdb.dbo.a (x)", "forbidden"),
    ("ALTER TABLE a ADD CONSTRAINT f FOREIGN KEY (x) REFERENCES otherdb.dbo.b (y)", "forbidden"),
    ("SELECT * FROM a", "forbidden"), ("BEGIN TRANSACTION", "forbidden"),
])
def test_classification(sql, kind):
    assert classify_statement(sql) == kind


def test_statements_are_split_in_order_across_go_and_semicolons():
    parts = statements_of("SET A ON\nGO\nCREATE TABLE a (id INT); CREATE TABLE b (id INT)\nGO\n")
    assert [classify_statement(p) for p in parts] == ["noise", "create_table", "create_table"]


# --- the loader --------------------------------------------------------------------------------


@pytest.mark.parametrize("dangerous", [
    "DROP TABLE precious;", "TRUNCATE TABLE precious;", "DELETE FROM precious;",
    "DROP DATABASE other;",
    "ALTER TABLE precious DROP COLUMN secret;", "GRANT CONTROL TO bob;",
])
@pytest.mark.parametrize("host", [AZURE, ONPREM])
def test_dangerous_statements_refuse_the_whole_load_before_anything_runs(tmp_path, allowed,
                                                                        dangerous, host):
    loader, dataset, db = load_with(tmp_path, allowed, dangerous + "\n" + TABLE, host)
    with pytest.raises(LoadError, match="will not run") as exc:
        loader.load(dataset)
    assert dangerous.rstrip(";")[:30] in str(exc.value)
    assert not any(s.upper().startswith(("DROP", "TRUNCATE", "DELETE", "DROP DATABASE",
                                         "CREATE TABLE", "GRANT"))
                   for s in db.statements)
    assert db.rows == {} and db.commits == 0


def test_use_and_set_lines_are_never_run(tmp_path, allowed):
    loader, dataset, db = load_with(
        tmp_path, allowed, "USE [SomeOtherDatabase]\nGO\nSET ANSI_NULLS ON\nGO\n" + TABLE,
        ONPREM)
    loader.load(dataset)
    assert not any(s.upper().lstrip().startswith(("USE", "SET ANSI")) for s in db.statements)
    assert any("CREATE TABLE" in s for s in db.statements)


def test_views_triggers_and_procedures_are_skipped_and_noted(tmp_path, allowed):
    ddl = (TABLE + "\nCREATE VIEW v AS SELECT id FROM t;\n"
           "CREATE TRIGGER tr ON t AFTER INSERT AS SELECT 1;\n")
    loader, dataset, db = load_with(tmp_path, allowed, ddl, ONPREM)
    result = loader.load(dataset)
    assert not any(s.upper().startswith(("CREATE VIEW", "CREATE TRIGGER")) for s in db.statements)
    note = " ".join(result.details["compatibility_warnings"])
    assert "2 DDL statement(s) were not run" in note and "CREATE VIEW" in note


def test_statements_run_in_script_order(tmp_path, allowed):
    ddl = ("CREATE TABLE t (id INT NOT NULL PRIMARY KEY, n INT NULL);\n"
           "ALTER TABLE t ADD CONSTRAINT ck CHECK (n > 0);\n"
           "CREATE INDEX ix ON t (n);\n")
    loader, dataset, db = load_with(tmp_path, allowed, ddl, ONPREM)
    loader.load(dataset)
    ran = [s for s in db.statements if s.lstrip().upper().startswith(("CREATE", "ALTER TABLE"))]
    assert [s.split()[0] + " " + s.split()[1] for s in ran] == [
        "CREATE TABLE", "ALTER TABLE", "CREATE INDEX"]


def test_a_table_the_tool_could_not_read_refuses_the_load(tmp_path, allowed):
    ddl = TABLE + "\nCREATE TABLE u (id INT NOT NULL, INDEX ix NONCLUSTERED COLUMNSTORE (id));"
    loader, dataset, db = load_with(tmp_path, allowed, ddl, ONPREM)
    with pytest.raises(LoadError, match="could not read"):
        loader.load(dataset)
    assert not any("CREATE TABLE" in s for s in db.statements)


def test_ssms_database_and_user_setup_is_skipped_not_run(tmp_path, allowed):
    setup = ("CREATE DATABASE [Innovation_PROD];\n"
             "ALTER DATABASE [Innovation_PROD] SET ANSI_NULLS OFF;\n"
             "CREATE USER [dev_user] FOR LOGIN [dev_user];\n"
             "ALTER ROLE [db_owner] ADD MEMBER [dev_user];\n")
    loader, dataset, db = load_with(tmp_path, allowed, setup + TABLE, ONPREM)
    loader.load(dataset)
    assert not any(s.upper().lstrip().startswith(("CREATE DATABASE", "ALTER DATABASE",
                                                  "CREATE USER",
                                         "ALTER ROLE")) for s in db.statements)
    assert any("CREATE TABLE" in s for s in db.statements)


def test_procedure_bodies_stay_in_one_piece_and_bare_system_calls_are_quiet():
    script = ("sys.sp_addrolemember @rolename = N'db_owner', @membername = N'u'\nGO\n"
              "CREATE PROCEDURE p AS\nBEGIN\n  SET NOCOUNT ON;\n  SELECT 1;\nEND\nGO\n"
              "CREATE TABLE t (id INT NOT NULL PRIMARY KEY);\n")
    kinds = [classify_statement(s) for s in statements_of(script)]
    assert kinds == ["noise", "programmable", "create_table"]


def test_a_procedure_body_stays_one_statement_and_a_bare_system_call_is_noise():
    script = ("sys.sp_addrolemember @rolename = N'db_owner', @membername = N'u'\nGO\n"
              "CREATE PROCEDURE dbo.p AS\nBEGIN\n    SET NOCOUNT ON;\n    SELECT 1;\nEND\nGO\n")
    parts = statements_of(script)
    assert [classify_statement(p) for p in parts] == ["noise", "programmable"]
