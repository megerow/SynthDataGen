"""Empty-first and skip-tables for SQL Server (fake driver) and SQLite (real files)."""

import shutil
import sqlite3
from pathlib import Path

import pytest

from fakes_sqlserver import Connector, FakeCredential, FakeDb
from synthgen import cli
from synthgen.cli import main
from synthgen.config import check_config, load_config
from synthgen.engine import generate_dataset
from synthgen.loaders import LoadError, SqliteLoader
from synthgen.loaders import sqlserver as sqlserver_module
from synthgen.loaders.sqlserver import SqlServerLoader, SqlServerTarget, plan_ddl
from synthgen.safety import SafetyError, load_safety, protected_table_names
from synthgen.tableset import (
    TableSetError,
    build_empty_plan,
    must_also_skip,
    resolve_skip,
    resolve_tables,
)

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"
SERVER = "sandbox-sql.database.windows.net"
TABLES = ("practice_groups offices clients client_contacts timekeepers rate_cards matters "
          "matter_timekeepers invoices invoice_lines time_entries conflict_checks").split()
ALL = [("dbo", n) for n in TABLES]
LEAVES = ["client_contacts", "rate_cards", "time_entries", "conflict_checks"]


def write_safety(tmp_path, monkeypatch, text):
    base = tmp_path / "safety"
    base.mkdir(exist_ok=True)
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(text, encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    return load_safety()


@pytest.fixture()
def safety(tmp_path, monkeypatch):
    return write_safety(tmp_path, monkeypatch,
                        f"sql_server_allowlist: [{SERVER}]\nallow_empty_tables: true\n")


@pytest.fixture()
def locked(tmp_path, monkeypatch):
    return write_safety(tmp_path, monkeypatch, f"sql_server_allowlist: [{SERVER}]\n")


@pytest.fixture(scope="module")
def legal():
    return generate_dataset(load_config(EXAMPLE))


def loader(safety, db, **kw):
    connect = Connector(db)
    return SqlServerLoader(SqlServerTarget(SERVER, "devdb"), safety, FakeCredential(),
                           connect=connect, **kw), connect


def filled(**counts):
    return {("dbo", t): n for t, n in counts.items()}


# --- the locked settings -----------------------------------------------------------------


def test_emptying_is_off_by_default_and_the_settings_are_validated(tmp_path, monkeypatch):
    assert load_safety().allow_empty_tables is False
    assert "__efmigrationshistory" in protected_table_names(load_safety())
    for text, message in (("allow_empty_tables: yes please\n", "true or false"),
                          ("protected_tables: [dbo.*]\n", "wildcards"),
                          ("protected_tables: oops\n", "list of table names")):
        with pytest.raises(SafetyError, match=message):
            write_safety(tmp_path, monkeypatch, text)
    ok = write_safety(tmp_path, monkeypatch,
                      "allow_empty_tables: true\nprotected_tables: [Offices]\n")
    assert ok.allow_empty_tables
    assert {"offices", "__efmigrationshistory"} <= protected_table_names(ok)


# --- names, closure --------------------------------------------------------------------------


def test_names_resolve_by_bare_or_qualified_name_ignoring_case(legal):
    schema = legal.config.schema
    assert resolve_tables(schema, ["Clients", "dbo.OFFICES"]) == {"clients", "offices"}
    with pytest.raises(TableSetError, match="Did you mean 'clients'"):
        resolve_tables(schema, ["client"])


def test_skipping_a_parent_names_the_tables_that_must_also_be_skipped(legal):
    schema = legal.config.schema
    assert must_also_skip(schema, frozenset({"invoices"})) == ["invoice_lines", "time_entries"]
    with pytest.raises(TableSetError, match=r"skip them too \(invoice_lines, time_entries\)"):
        resolve_skip(schema, ["invoices"])
    assert resolve_skip(schema, LEAVES) == frozenset(LEAVES)
    everything = [*schema.tables]
    assert resolve_skip(schema, everything) == frozenset(everything)


def test_the_config_reports_a_bad_skip_list(tmp_path):
    shutil.copytree(EXAMPLE.parent, tmp_path / "proj")
    config_path = tmp_path / "proj" / "config.yaml"
    text = config_path.read_text(encoding="utf-8")
    for extra, message in (("nonesuch", "not in the schema"), ("invoices", "skip them too")):
        config_path.write_text(text + f"\nload:\n  skip_tables: [{extra}]\n", encoding="utf-8")
        config, issues = check_config(config_path)
        assert config is None and any(message in str(i) for i in issues), [str(i) for i in issues]
    config_path.write_text(text + "\nload:\n  skip_tables: [conflict_checks, Rate_Cards]\n",
                           encoding="utf-8")
    assert load_config(config_path).skip_tables == ["conflict_checks", "Rate_Cards"]


def test_a_good_skip_list_in_the_config_is_kept():
    config = load_config(EXAMPLE)
    assert config.skip_tables == []


# --- SQL Server: skipping ---------------------------------------------------------------------


def test_skipped_tables_are_not_created_or_loaded(safety, legal):
    db = FakeDb()
    ldr, _ = loader(safety, db, skip_tables=["conflict_checks", "dbo.Rate_Cards"])
    result = ldr.load(legal)
    assert "conflict_checks" not in result.rows and "rate_cards" not in result.rows
    assert result.rows["clients"] == 200
    assert not any("conflict_checks" in s or "rate_cards" in s for s in db.statements)
    assert result.details["skipped_tables"] == ["conflict_checks", "rate_cards"]
    assert ("dbo", "conflict_checks") not in db.tables


def test_plan_ddl_drops_every_statement_about_a_skipped_table(legal):
    run, skipped = plan_ddl(legal, frozenset({"conflict_checks"}))
    assert not any("conflict_checks" in s for s in run)
    assert any("conflict_checks" in s and "skip list" in s for s in skipped)
    everything, _ = plan_ddl(legal)
    assert len(everything) > len(run)


def test_skip_in_existing_schema_mode_ignores_missing_and_full_skipped_tables(safety, legal):
    present = [t for t in ALL if t[1] != "conflict_checks"]
    db = FakeDb(tables=present, nonempty=[("dbo", "rate_cards")])
    ldr, _ = loader(safety, db, create_schema=False, skip_tables=["conflict_checks", "rate_cards"])
    assert ldr.load(legal).rows["clients"] == 200
    assert db.rows.get(("dbo", "rate_cards"), 0) == 0


def test_skipping_a_referenced_table_is_refused_before_connecting(safety, legal):
    ldr, connect = loader(safety, FakeDb(), skip_tables=["clients"])
    with pytest.raises(LoadError, match="skip them too"):
        ldr.load(legal)
    assert connect.calls == []


# --- SQL Server: emptying ---------------------------------------------------------------------


def test_emptying_needs_the_locked_setting_and_never_connects_without_it(locked, legal):
    ldr, connect = loader(locked, FakeDb(tables=ALL), create_schema=False, empty_first=True)
    with pytest.raises(LoadError, match="allow_empty_tables"):
        ldr.load(legal)
    with pytest.raises(LoadError, match="allow_empty_tables"):
        ldr.plan(legal)
    assert connect.calls == []


def test_emptying_is_only_for_existing_tables(safety, legal):
    ldr, connect = loader(safety, FakeDb(), empty_first=True)
    with pytest.raises(LoadError, match="already exist"):
        ldr.load(legal)
    assert connect.calls == []


def test_tables_are_emptied_children_first_then_loaded_in_one_transaction(safety, legal):
    db = FakeDb(tables=ALL)
    db.rows = filled(clients=7, matters=5, time_entries=3, offices=2)
    ldr, _ = loader(safety, db, create_schema=False, empty_first=True)
    result = ldr.load(legal)
    order = [t for _, t in db.deleted]
    assert sorted(order) == ["clients", "matters", "offices", "time_entries"]
    assert order[0] == "time_entries" and order[1] == "matters"      # children before parents
    assert result.details["emptied_rows"] == {"time_entries": 3, "matters": 5, "clients": 7,
                                              "offices": 2}
    assert result.rows["clients"] == 200 and db.commits == 1 and db.rollbacks == 0
    first_insert = next(i for i, s in enumerate(db.statements) if s.startswith("INSERT"))
    last_delete = max(i for i, s in enumerate(db.statements) if s.startswith("DELETE"))
    assert last_delete < first_insert
    assert not any(s.startswith(("DROP", "TRUNCATE")) for s in db.statements)


def test_a_failed_load_rolls_the_deletes_back_with_it(safety, legal):
    db = FakeDb(tables=ALL, fail_on="INSERT INTO [dbo].[matters]")
    db.rows = filled(clients=7)
    ldr, _ = loader(safety, db, create_schema=False, empty_first=True)
    with pytest.raises(LoadError, match="rolled back"):
        ldr.load(legal)
    assert db.rollbacks == 1 and db.commits == 0 and db.deleted


def test_without_empty_first_a_table_with_rows_still_stops_the_load(safety, legal):
    db = FakeDb(tables=ALL)
    db.rows = filled(clients=7)
    ldr, _ = loader(safety, db, create_schema=False)
    with pytest.raises(LoadError, match="not empty"):
        ldr.load(legal)
    assert not db.deleted


def test_protected_tables_are_never_deleted(tmp_path, monkeypatch, legal):
    safety = write_safety(tmp_path, monkeypatch, f"sql_server_allowlist: [{SERVER}]\n"
                          "allow_empty_tables: true\nprotected_tables: [dbo.Clients]\n")
    db = FakeDb(tables=ALL)
    db.rows = filled(clients=7, offices=1)
    ldr, _ = loader(safety, db, create_schema=False, empty_first=True)
    with pytest.raises(LoadError, match="clients is protected.*Skip it"):
        ldr.load(legal)
    assert not db.deleted and db.commits == 0
    # skipping a protected table (and what points to it) is the way through
    skip = [*must_also_skip(legal.config.schema, frozenset({"clients"})), "clients"]
    ok_db = FakeDb(tables=ALL)
    ok_db.rows = filled(clients=7, offices=1)
    loader(safety, ok_db, create_schema=False, empty_first=True, skip_tables=skip)[0].load(legal)
    assert ("dbo", "clients") not in ok_db.deleted and ok_db.rows[("dbo", "clients")] == 7


def test_the_migrations_history_table_is_always_protected(legal, safety):
    schema = legal.config.schema
    table = schema.tables["offices"]
    original = table.name
    try:
        object.__setattr__(table, "name", "__EFMigrationsHistory")
        plan_ok = build_empty_plan(legal, frozenset(), safety, {}, "x")
        assert plan_ok.to_empty == []
        with pytest.raises(TableSetError, match="protected"):
            build_empty_plan(legal, frozenset(), safety, {"offices": 4}, "x")
    finally:
        object.__setattr__(table, "name", original)


def test_a_table_outside_the_dataset_holding_rows_that_point_at_it_blocks_emptying(safety, legal):
    db = FakeDb(tables=[*ALL, ("dbo", "audit_log")], nonempty=[("dbo", "audit_log")],
                fks=[("fk_audit_client", "dbo", "audit_log", "dbo", "clients")])
    db.rows = filled(clients=7)
    ldr, _ = loader(safety, db, create_schema=False, empty_first=True)
    with pytest.raises(LoadError, match=r"audit_log holds rows that refer to dbo.clients"):
        ldr.load(legal)
    assert not db.deleted
    # an empty referring table does not matter
    quiet = FakeDb(tables=[*ALL, ("dbo", "audit_log")],
                   fks=[("fk_audit_client", "dbo", "audit_log", "dbo", "clients")])
    quiet.rows = filled(clients=7)
    loader(safety, quiet, create_schema=False, empty_first=True)[0].load(legal)
    assert ("dbo", "clients") in quiet.deleted


def test_a_table_nothing_is_loaded_into_is_neither_emptied_nor_checked(safety):
    config = load_config(EXAMPLE)
    volumes = {**config.volumes, "conflict_checks": 0}
    config = type(config)(**{**config.__dict__, "volumes": volumes})
    data = generate_dataset(config)
    db = FakeDb(tables=ALL)
    db.rows = filled(conflict_checks=9, clients=2)
    loader(safety, db, create_schema=False, empty_first=True)[0].load(data)
    assert ("dbo", "conflict_checks") not in db.deleted and db.rows[("dbo", "conflict_checks")] == 9


def test_the_plan_lists_row_counts_and_changes_nothing(safety, legal):
    db = FakeDb(tables=ALL)
    db.rows = filled(clients=7, matters=5)
    ldr, _ = loader(safety, db, create_schema=False, empty_first=True,
                    skip_tables=["conflict_checks"])
    text = "\n".join(ldr.plan(legal).lines())
    assert "matters: 5 row(s)" in text and "clients: 7 row(s)" in text
    assert "skipped (not created, emptied or loaded): conflict_checks" in text
    assert not db.deleted and not any(s.startswith(("INSERT", "DELETE")) for s in db.statements)


# --- SQLite -------------------------------------------------------------------------------------


@pytest.fixture()
def sqlite_safety(tmp_path, monkeypatch):
    return write_safety(tmp_path, monkeypatch, "allow_empty_tables: true\n")


def counts(path):
    conn = sqlite3.connect(path)
    try:
        return {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in TABLES}
    finally:
        conn.close()


@pytest.fixture()
def db(tmp_path, legal):
    path = tmp_path / "dev.db"
    SqliteLoader(path).load(legal)
    return path


def test_sqlite_skipped_tables_are_not_created_or_loaded(tmp_path, legal):
    path = tmp_path / "skip.db"
    result = SqliteLoader(path, skip_tables=LEAVES).load(legal)
    conn = sqlite3.connect(path)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    assert names == set(TABLES) - set(LEAVES)
    assert result.details["skipped_tables"] == sorted(LEAVES)
    assert set(result.rows) == set(TABLES) - set(LEAVES)


def test_sqlite_skipping_a_referenced_table_is_refused_and_leaves_no_file(tmp_path, legal):
    path = tmp_path / "bad.db"
    with pytest.raises(LoadError, match="skip them too"):
        SqliteLoader(path, skip_tables=["clients"]).load(legal)
    assert not path.exists()


def test_sqlite_existing_schema_loads_into_empty_tables_and_refuses_full_ones(tmp_path, legal, db):
    with pytest.raises(LoadError, match="not empty"):
        SqliteLoader(db, existing_schema=True).load(legal)
    conn = sqlite3.connect(db)
    for name in reversed(TABLES):
        conn.execute(f'DELETE FROM "{name}"')
    conn.commit()
    conn.close()
    result = SqliteLoader(db, existing_schema=True).load(legal)
    assert result.created_tables == [] and counts(db)["clients"] == 200


def test_sqlite_existing_schema_needs_the_file_and_the_tables(tmp_path, legal):
    with pytest.raises(LoadError, match="does not exist"):
        SqliteLoader(tmp_path / "nope.db", existing_schema=True).load(legal)
    assert not (tmp_path / "nope.db").exists()
    path = tmp_path / "half.db"
    sqlite3.connect(path).close()
    with pytest.raises(LoadError, match="does not exist in"):
        SqliteLoader(path, existing_schema=True).load(legal)


def test_sqlite_option_combinations_are_checked_up_front(tmp_path, legal, db, sqlite_safety):
    with pytest.raises(LoadError, match="not both"):
        SqliteLoader(db, existing_schema=True, replace=True).load(legal)
    with pytest.raises(LoadError, match="already exist"):
        SqliteLoader(db, empty_first=True, safety=sqlite_safety).load(legal)
    with pytest.raises(LoadError, match="locked safety settings"):
        SqliteLoader(db, existing_schema=True, empty_first=True).load(legal)


def test_sqlite_emptying_needs_the_locked_setting(tmp_path, monkeypatch, legal, db):
    locked = write_safety(tmp_path, monkeypatch, "")
    before = counts(db)
    with pytest.raises(LoadError, match="allow_empty_tables"):
        SqliteLoader(db, existing_schema=True, empty_first=True, safety=locked).load(legal)
    assert counts(db) == before


def test_sqlite_empty_first_deletes_then_reloads(legal, db, sqlite_safety):
    result = SqliteLoader(db, existing_schema=True, empty_first=True,
                          safety=sqlite_safety).load(legal)
    assert counts(db) == {t: n for t, n in legal.row_counts().items()}
    assert result.details["emptied_rows"]["clients"] == 200
    assert sum(result.details["emptied_rows"].values()) == sum(legal.row_counts().values())


def test_sqlite_failure_after_the_deletes_puts_the_rows_back(legal, db, sqlite_safety, monkeypatch):
    before = counts(db)
    original = SqliteLoader._load_in_transaction

    def boom(self, conn, dataset, ddl, names, skip=frozenset(), create=True):
        original(self, conn, dataset, ddl, names, skip, create)
        raise LoadError("simulated failure")

    monkeypatch.setattr(SqliteLoader, "_load_in_transaction", boom)
    with pytest.raises(LoadError, match="simulated"):
        SqliteLoader(db, existing_schema=True, empty_first=True,
                     safety=sqlite_safety).load(legal)
    assert counts(db) == before


def test_sqlite_protected_tables_stop_the_load(tmp_path, monkeypatch, legal, db):
    safety = write_safety(tmp_path, monkeypatch,
                          "allow_empty_tables: true\nprotected_tables: [clients]\n")
    before = counts(db)
    with pytest.raises(LoadError, match="clients is protected"):
        SqliteLoader(db, existing_schema=True, empty_first=True, safety=safety).load(legal)
    assert counts(db) == before


def test_sqlite_a_table_outside_the_dataset_that_points_at_one_blocks_emptying(
        legal, db, sqlite_safety):
    conn = sqlite3.connect(db)
    conn.execute('CREATE TABLE audit_log (id INTEGER PRIMARY KEY, client_id INTEGER '
                 'REFERENCES "clients"(client_id))')
    conn.execute("INSERT INTO audit_log (client_id) SELECT client_id FROM clients LIMIT 1")
    conn.commit()
    conn.close()
    before = counts(db)
    with pytest.raises(LoadError, match="audit_log holds rows that refer to clients"):
        SqliteLoader(db, existing_schema=True, empty_first=True,
                     safety=sqlite_safety).load(legal)
    assert counts(db) == before


def clear(path, *tables):
    conn = sqlite3.connect(path)
    for name in tables:
        conn.execute(f'DELETE FROM "{name}"')
    conn.commit()
    conn.close()


def test_sqlite_plan_shows_counts_and_changes_nothing(legal, db, sqlite_safety):
    clear(db, "conflict_checks")      # a skipped table holding rows that point at ours blocks
    before = counts(db)
    plan = SqliteLoader(db, existing_schema=True, empty_first=True, safety=sqlite_safety,
                        skip_tables=["conflict_checks"]).plan(legal)
    text = "\n".join(plan.lines())
    assert "clients: 200 row(s)" in text
    assert "skipped (not created, emptied or loaded): conflict_checks" in text
    assert counts(db) == before


def test_sqlite_a_skipped_table_holding_rows_that_point_at_an_emptied_one_blocks(
        legal, db, sqlite_safety):
    before = counts(db)
    with pytest.raises(LoadError, match="holds rows that refer to"):
        SqliteLoader(db, existing_schema=True, empty_first=True, safety=sqlite_safety,
                     skip_tables=["client_contacts"]).plan(legal)
    assert counts(db) == before


def test_sqlite_replace_still_works_as_before(legal, db):
    result = SqliteLoader(db, replace=True).load(legal)
    assert result.rows["clients"] == 200 and len(result.created_tables) == 12


# --- command line -----------------------------------------------------------------------------


def test_cli_empty_first_needs_the_confirmation_and_then_does_it(tmp_path, monkeypatch, legal,
                                                                 db, capsys):
    write_safety(tmp_path, monkeypatch, "allow_empty_tables: true\n")
    monkeypatch.chdir(tmp_path)
    args = ["load", str(EXAMPLE), "--sqlite", str(db), "--existing-schema", "--empty-first"]
    before = counts(db)
    assert main(args) == 2
    out = capsys.readouterr()
    assert "rows that would be deleted first" in out.out and "--confirm-database dev.db" in out.err
    assert main([*args, "--confirm-database", "wrong.db"]) == 2
    assert counts(db) == before
    assert main([*args, "--confirm-database", "dev.db"]) == 0
    assert "emptied" in capsys.readouterr().out


def test_cli_plan_stops_after_showing_the_plan(tmp_path, monkeypatch, db, capsys):
    write_safety(tmp_path, monkeypatch, "allow_empty_tables: true\n")
    clear(db, "conflict_checks")
    before = counts(db)
    code = main(["load", str(EXAMPLE), "--sqlite", str(db), "--existing-schema",
                 "--empty-first", "--plan", "--skip-table", "conflict_checks"])
    out = capsys.readouterr().out
    assert code == 0 and "clients: 200 row(s)" in out and "skipped" in out
    assert counts(db) == before


def test_cli_refuses_emptying_when_the_setting_is_off(tmp_path, monkeypatch, db, capsys):
    write_safety(tmp_path, monkeypatch, "")
    code = main(["load", str(EXAMPLE), "--sqlite", str(db), "--existing-schema", "--empty-first",
                 "--confirm-database", "dev.db"])
    assert code == 1 and "allow_empty_tables" in capsys.readouterr().err


def test_cli_skip_table_on_sql_server_combines_with_the_config(tmp_path, monkeypatch, capsys):
    write_safety(tmp_path, monkeypatch, f"sql_server_allowlist: [{SERVER}]\n")
    fake = FakeDb()
    monkeypatch.setattr(sqlserver_module, "_default_connect", Connector(fake))
    monkeypatch.setattr(cli, "_credential", lambda args: FakeCredential())
    monkeypatch.chdir(tmp_path)
    code = main(["load", str(EXAMPLE), "--sqlserver", SERVER, "--database", "devdb",
                 "--skip-table", "conflict_checks", "--skip-table", "rate_cards"])
    assert code == 0, capsys.readouterr().err
    assert ("dbo", "conflict_checks") not in fake.tables and ("dbo", "clients") in fake.tables
