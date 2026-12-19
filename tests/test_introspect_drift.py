import copy
import sqlite3
from pathlib import Path

import pytest

from fakes_catalog import CatalogConnection
from fakes_sqlserver import FakeCredential
from synthgen import cli
from synthgen.cli import main
from synthgen.config import load_config
from synthgen.engine import generate_dataset
from synthgen.loaders import SqliteLoader, sqlserver
from synthgen.schema import parse_ddl, parse_ddl_file
from synthgen.schema.diff import _normalize_check, diff_schemas
from synthgen.schema.introspect import (
    IntrospectionError,
    assert_catalog_query,
    introspect_sqlite,
    introspect_sqlserver,
)
from synthgen.schema.model import MAX_LENGTH
from synthgen.schema.sqlite import sqlite_type
from synthgen.schema.tsql import emit_tsql

EXAMPLE_DIR = Path(__file__).parent.parent / "examples" / "legal_schema"
SERVER = "sandbox-sql.database.windows.net"


@pytest.fixture(scope="module")
def legal():
    return parse_ddl_file(EXAMPLE_DIR / "schema.sql")


# --- emitting T-SQL ----------------------------


def test_emitted_ddl_parses_back_to_the_same_model(legal):
    again = parse_ddl(emit_tsql(legal))
    assert again.warnings == []
    assert diff_schemas(legal, again) == []
    for name, table in legal.tables.items():
        assert again.tables[name].columns == table.columns
        assert again.tables[name].checks == table.checks


def test_emit_handles_schemas_max_lengths_and_defaults():
    ddl = ("CREATE TABLE billing.t (id INT NOT NULL PRIMARY KEY, body NVARCHAR(MAX) NULL, "
           "n DECIMAL(9, 3) NOT NULL DEFAULT 0, tag VARCHAR(5) NOT NULL);")
    original = parse_ddl(ddl)
    text = emit_tsql(original)
    assert "CREATE SCHEMA [billing]" in text and "NVARCHAR(MAX)" in text
    again = parse_ddl(text)
    assert again.tables["billing.t"].column("body").length == MAX_LENGTH
    assert diff_schemas(original, again) == []


# --- introspecting SQL Server ----------------------------


def test_introspection_reproduces_the_schema_from_catalog_rows(legal):
    conn = CatalogConnection(legal)
    actual = introspect_sqlserver(conn)
    assert diff_schemas(legal, actual) == []
    assert actual.warnings == []
    first = actual.tables["time_entries"]
    assert first.column("narrative").length == 1000          # nvarchar bytes halved back
    assert first.column("hours").precision == 5 and first.column("hours").scale == 2
    assert first.primary_key == ("time_entry_id",)
    assert first.column("time_entry_id").nullable is False


def test_introspection_only_runs_catalog_queries(legal):
    conn = CatalogConnection(legal)
    introspect_sqlserver(conn)
    assert len(conn.statements) == 6
    for statement in conn.statements:
        assert_catalog_query(statement)
        lowered = statement.lower()
        assert "dbo.clients" not in lowered and " from clients" not in lowered
    assert all(s.upper().startswith("SELECT") for s in conn.statements)


@pytest.mark.parametrize("sql", [
    "SELECT * FROM dbo.clients",
    "SELECT name FROM [dbo].[matters]",
    "SELECT c.x FROM sys.columns c JOIN clients k ON k.id = c.id",
    "SELECT 1",
    "DELETE FROM sys.tables",
    "SELECT name FROM sys.tables; DROP TABLE dbo.clients",
    "UPDATE sys.tables SET name = 'x'",
])
def test_guard_refuses_anything_that_is_not_a_catalog_select(sql):
    with pytest.raises(IntrospectionError):
        assert_catalog_query(sql)


def test_guard_accepts_catalog_views_in_either_case_and_bracket_style():
    assert_catalog_query("select name from SYS.tables")
    assert_catalog_query("SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES")
    assert_catalog_query(
        "SELECT a FROM [sys].[columns] c JOIN sys.tables t ON t.object_id = c.object_id")


def test_computed_columns_are_left_out_and_identity_is_flagged(legal):
    conn = CatalogConnection(legal, extra_columns=[("calc", True)],
                             identity={("clients", "client_id")})
    actual = introspect_sqlserver(conn)
    assert "calc" not in actual.tables["clients"].column_names
    text = " | ".join(str(w) for w in actual.warnings)
    assert "computed column" in text and "IDENTITY" in text


def test_non_default_schemas_keep_their_qualified_names():
    original = parse_ddl("CREATE TABLE billing.invoices (id INT NOT NULL PRIMARY KEY);"
                         "CREATE TABLE dbo.clients (id INT NOT NULL PRIMARY KEY);")
    actual = introspect_sqlserver(CatalogConnection(original))
    assert set(actual.tables) == {"billing.invoices", "clients"}


# --- drift ----------------------------


def kinds(differences):
    return sorted(d.kind for d in differences)


def test_identical_schemas_have_no_drift(legal):
    assert diff_schemas(legal, copy.deepcopy(legal)) == []


def test_every_kind_of_difference_is_detected(legal):
    actual = parse_ddl(emit_tsql(legal))
    actual.tables.pop("offices")
    extra = parse_ddl("CREATE TABLE brand_new (id INT NOT NULL PRIMARY KEY);").tables["brand_new"]
    actual.tables["brand_new"] = extra
    clients = actual.tables["clients"]
    clients.columns = [c for c in clients.columns if c.name != "closed_on"]
    from synthgen.schema.model import Column
    clients.columns.append(Column("surprise", "INT", True))
    name = clients.column("name")
    clients.columns[clients.columns.index(name)] = Column("name", "NVARCHAR", False, length=50)
    status = clients.column("status")
    clients.columns[clients.columns.index(status)] = Column("status", "INT", False)
    parent = clients.column("parent_client_id")
    clients.columns[clients.columns.index(parent)] = Column("parent_client_id", "INT", False)
    clients.primary_key = ("client_number",)
    clients.uniques = []
    clients.foreign_keys = []
    clients.checks = []
    found = kinds(diff_schemas(legal, actual))
    for expected in ("missing-table", "extra-table", "missing-column", "extra-column", "type",
                     "size", "nullability", "primary-key", "missing-unique", "missing-foreign-key",
                     "missing-check"):
        assert expected in found, expected


def test_a_changed_foreign_key_is_both_missing_and_extra(legal):
    actual = parse_ddl(emit_tsql(legal))
    fk = actual.tables["client_contacts"].foreign_keys[0]
    actual.tables["client_contacts"].foreign_keys[0] = type(fk)(
        fk.name, fk.columns, "matters", ("matter_id",))
    assert kinds(diff_schemas(legal, actual)) == ["extra-foreign-key", "missing-foreign-key"]


@pytest.mark.parametrize(("expected", "stored"), [
    ("status IN ('a','b')", "([status]='a' OR [status]='b')"),
    ("hours > 0 AND hours <= 24", "([hours]>(0) AND [hours]<=(24))"),
    ("closed_on IS NULL OR closed_on >= opened_on",
     "([closed_on] IS NULL OR [closed_on]>=[opened_on])"),
    ("x BETWEEN 1 AND 3", "([x]>=(1) AND [x]<=(3))"),
    ("y > 0 AND x IN ('a','b')", "([y]>(0) AND ([x]='a' OR [x]='b'))"),
])
def test_equivalent_check_forms_are_not_reported_as_drift(expected, stored):
    assert _normalize_check(expected) == _normalize_check(stored)


def test_checks_that_mean_something_different_are_still_different():
    assert _normalize_check("a > 0 AND (b > 0 OR c > 0)") != _normalize_check(
        "a > 0 AND b > 0 OR c > 0")
    assert _normalize_check("a > 0") != _normalize_check("a >= 0")


def test_a_changed_check_is_reported(legal):
    actual = introspect_sqlserver(CatalogConnection(legal))
    actual.tables["clients"].checks[0] = type(actual.tables["clients"].checks[0])(
        "ck_clients_status", "status IN ('active')")
    assert "missing-check" in kinds(diff_schemas(legal, actual))


# --- SQLite ----------------------------


@pytest.fixture(scope="module")
def sqlite_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("db") / "dev.db"
    SqliteLoader(path).load(generate_dataset(load_config(EXAMPLE_DIR / "config.yaml")))
    return path


def test_sqlite_introspection_reads_columns_keys_and_foreign_keys(sqlite_db, legal):
    actual = introspect_sqlite(str(sqlite_db))
    assert set(actual.tables) == set(legal.tables)
    entries = actual.tables["time_entries"]
    assert entries.primary_key == ("time_entry_id",)
    assert {fk.ref_table for fk in entries.foreign_keys} == {"matter_timekeepers",
                                                              "invoice_lines"}
    assert any(u.columns == ("client_number",) for u in actual.tables["clients"].uniques)
    assert actual.tables["time_entries"].column("narrative").nullable is True


def test_a_database_loaded_by_the_tool_has_no_drift_against_its_ddl(sqlite_db, legal):
    actual = introspect_sqlite(str(sqlite_db))
    found = diff_schemas(legal, actual, compare_sizes=False, compare_checks=False,
                         type_of=lambda c: sqlite_type(c) or "TEXT")
    assert found == []


def test_sqlite_introspection_never_modifies_the_file(sqlite_db):
    before = sqlite_db.read_bytes()
    introspect_sqlite(str(sqlite_db))
    assert sqlite_db.read_bytes() == before


def test_sqlite_drift_after_a_manual_change_is_found(tmp_path, legal):
    db = tmp_path / "dev.db"
    SqliteLoader(db).load(generate_dataset(load_config(EXAMPLE_DIR / "config.yaml")))
    conn = sqlite3.connect(db)
    conn.execute("ALTER TABLE offices ADD COLUMN notes TEXT")
    conn.execute("DROP TABLE conflict_checks")
    conn.commit()
    conn.close()
    found = diff_schemas(legal, introspect_sqlite(str(db)), compare_sizes=False,
                         compare_checks=False, type_of=lambda c: sqlite_type(c) or "TEXT")
    assert {"extra-column", "missing-table"} <= set(kinds(found))


# --- CLI ----------------------------


@pytest.fixture()
def live(tmp_path, monkeypatch, legal):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(f"sql_server_allowlist: [{SERVER}]\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    conn = CatalogConnection(legal)
    monkeypatch.setattr(sqlserver, "_default_connect", lambda conn_str, attrs: conn)
    monkeypatch.setattr(cli, "_credential", lambda args: FakeCredential())
    return conn


def test_cli_introspect_writes_a_ddl_a_config_can_use(live, tmp_path, capsys):
    out = tmp_path / "schema.sql"
    code = main(["introspect", "--sqlserver", SERVER, "--database", "devdb", "--out", str(out)])
    assert code == 0
    assert "12 tables" in capsys.readouterr().out
    assert diff_schemas(parse_ddl_file(EXAMPLE_DIR / "schema.sql"), parse_ddl_file(out)) == []
    assert all(s.upper().startswith("SELECT") for s in live.statements if "sys." in s)


def test_cli_introspect_refuses_to_overwrite_and_unlisted_servers(live, tmp_path, capsys):
    out = tmp_path / "schema.sql"
    out.write_text("keep", encoding="utf-8")
    assert main(["introspect", "--sqlserver", SERVER, "--database", "d", "--out", str(out)]) == 1
    assert out.read_text(encoding="utf-8") == "keep"
    assert main(["introspect", "--sqlserver", "rogue.example.test", "--database", "d",
                 "--out", str(tmp_path / "x.sql")]) == 1
    assert "not on the allowlist" in capsys.readouterr().err
    assert main(["introspect", "--out", str(tmp_path / "y.sql")]) == 2


def test_cli_drift_reports_sql_server_differences_and_exit_codes(live, capsys):
    config = str(EXAMPLE_DIR / "config.yaml")
    assert main(["drift", config, "--sqlserver", SERVER, "--database", "devdb"]) == 0
    assert "no drift" in capsys.readouterr().out
    live.answers = {k: [r for r in v if "offices" not in r] for k, v in live.answers.items()}
    assert main(["drift", config, "--sqlserver", SERVER, "--database", "devdb"]) == 1
    out = capsys.readouterr()
    assert "[missing-table] offices" in out.out and "DRIFT:" in out.err


def test_cli_drift_and_introspect_for_sqlite(sqlite_db, tmp_path, capsys):
    config = str(EXAMPLE_DIR / "config.yaml")
    assert main(["drift", config, "--sqlite", str(sqlite_db)]) == 0
    out = tmp_path / "from_sqlite.sql"
    assert main(["introspect", "--sqlite", str(sqlite_db), "--out", str(out)]) == 0
    assert "SQLite's" in capsys.readouterr().err
    assert main(["drift", config, "--sqlite", str(tmp_path / "missing.db")]) == 1
