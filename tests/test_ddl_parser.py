from pathlib import Path

import pytest

from synthgen.schema import parse_ddl, parse_ddl_file
from synthgen.schema.model import MAX_LENGTH

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "schema.sql"


@pytest.fixture(scope="module")
def legal():
    return parse_ddl_file(EXAMPLE)


def test_example_schema_has_twelve_tables_and_no_warnings(legal):
    assert len(legal.tables) == 12
    assert legal.warnings == []


def test_columns_types_and_nullability(legal):
    matters = legal.table("matters")
    assert matters.column("title").data_type == "NVARCHAR"
    assert matters.column("title").length == 300
    assert matters.column("title").nullable is False
    assert matters.column("description").nullable is True
    rate = legal.table("rate_cards").column("hourly_rate")
    assert (rate.data_type, rate.precision, rate.scale) == ("DECIMAL", 10, 2)


def test_primary_keys_including_composite(legal):
    assert legal.table("clients").primary_key == ("client_id",)
    assert legal.table("matter_timekeepers").primary_key == ("matter_id", "timekeeper_id")
    assert legal.table("clients").column("client_id").nullable is False


def test_self_referencing_foreign_key(legal):
    fks = {fk.name: fk for fk in legal.table("clients").foreign_keys}
    parent = fks["fk_clients_parent"]
    assert parent.columns == ("parent_client_id",)
    assert parent.ref_table == "clients"
    assert parent.ref_columns == ("client_id",)


def test_composite_foreign_key(legal):
    fks = {fk.name: fk for fk in legal.table("time_entries").foreign_keys}
    composite = fks["fk_time_entries_mt"]
    assert composite.is_composite
    assert composite.ref_table == "matter_timekeepers"
    assert composite.ref_columns == ("matter_id", "timekeeper_id")


def test_unique_and_check_constraints(legal):
    clients = legal.table("clients")
    assert any(u.columns == ("client_number",) for u in clients.uniques)
    names = {c.name for c in clients.checks}
    assert {"ck_clients_status", "ck_clients_dates"} <= names
    status = next(c for c in clients.checks if c.name == "ck_clients_status")
    assert "active" in status.expression


def test_every_foreign_key_resolves(legal):
    for table in legal.tables.values():
        for fk in table.foreign_keys:
            assert fk.ref_table in legal.tables
            assert len(fk.ref_columns) == len(fk.columns)


def test_inline_constraints_and_defaults():
    schema = parse_ddl("""
        CREATE TABLE a (id INT PRIMARY KEY, code VARCHAR(5) UNIQUE NOT NULL,
                        flag BIT NOT NULL DEFAULT 0);
        CREATE TABLE b (id INT NOT NULL, a_id INT REFERENCES a (id),
                        CONSTRAINT pk_b PRIMARY KEY (id));
    """)
    a, b = schema.table("a"), schema.table("b")
    assert a.primary_key == ("id",)
    assert a.column("id").nullable is False
    assert a.uniques[0].columns == ("code",)
    assert a.column("flag").default == "0"
    assert b.foreign_keys[0].ref_table == "a"
    assert b.foreign_keys[0].ref_columns == ("id",)


def test_fk_without_referenced_columns_defaults_to_target_pk():
    schema = parse_ddl("""
        CREATE TABLE a (id INT NOT NULL PRIMARY KEY);
        CREATE TABLE b (id INT NOT NULL PRIMARY KEY, a_id INT NULL REFERENCES a);
    """)
    assert schema.table("b").foreign_keys[0].ref_columns == ("id",)


def test_alter_table_add_foreign_key_and_go_separators():
    schema = parse_ddl("""
        CREATE TABLE a (id INT NOT NULL PRIMARY KEY)
        GO
        CREATE TABLE b (id INT NOT NULL PRIMARY KEY, a_id INT NOT NULL)
        GO
        ALTER TABLE b ADD CONSTRAINT fk_b_a FOREIGN KEY (a_id) REFERENCES a (id)
        GO
    """)
    fk = schema.table("b").foreign_keys[0]
    assert (fk.name, fk.columns, fk.ref_table) == ("fk_b_a", ("a_id",), "a")
    assert schema.warnings == []


def test_nvarchar_max_is_sentinel():
    schema = parse_ddl("CREATE TABLE a (id INT NOT NULL PRIMARY KEY, body NVARCHAR(MAX) NULL);")
    assert schema.table("a").column("body").length == MAX_LENGTH


def test_non_default_schema_is_part_of_the_name():
    schema = parse_ddl("""
        CREATE TABLE billing.invoices (id INT NOT NULL PRIMARY KEY);
        CREATE TABLE dbo.clients (id INT NOT NULL PRIMARY KEY);
    """)
    assert "billing.invoices" in schema.tables
    assert "clients" in schema.tables


def test_unsupported_statements_are_reported_not_silently_skipped():
    schema = parse_ddl("""
        CREATE TABLE a (id INT NOT NULL PRIMARY KEY);
        CREATE VIEW v AS SELECT id FROM a;
        CREATE PROCEDURE p AS SELECT 1;
    """)
    assert list(schema.tables) == ["a"]
    assert len(schema.warnings) == 2
    assert all("unsupported statement skipped" in str(w) for w in schema.warnings)


def test_statements_without_effect_on_data_are_ignored_quietly():
    schema = parse_ddl("""
        USE [SomeDb]
        GO
        SET ANSI_NULLS ON
        GO
        CREATE TABLE a (id INT NOT NULL PRIMARY KEY, n INT NULL);
        CREATE NONCLUSTERED INDEX ix_a ON a (n DESC);
        ALTER TABLE a CHECK CONSTRAINT ALL;
        EXEC sys.sp_addextendedproperty @name = N'x', @value = N'y';
    """)
    assert list(schema.tables) == ["a"] and schema.warnings == []


def test_a_unique_index_becomes_a_unique_constraint_and_an_unreadable_filter_warns():
    schema = parse_ddl("""
        CREATE TABLE a (id INT NOT NULL PRIMARY KEY, code VARCHAR(5) NOT NULL, tag INT NULL);
        CREATE UNIQUE NONCLUSTERED INDEX ux_code ON a (code ASC);
        CREATE UNIQUE INDEX ux_tag ON a (tag) WHERE tag IS NOT NULL;
        CREATE UNIQUE INDEX ux_open ON a (code) WHERE tag = 1;
    """)
    # "WHERE tag IS NOT NULL" is enforced among the rows that have a value; "WHERE tag = 1" cannot
    # be evaluated by the generator, so it only warns.
    assert [(u.name, u.columns, u.ignore_nulls) for u in schema.table("a").uniques] == [
        ("ux_code", ("code",), False), ("ux_tag", ("tag",), True)]
    assert sum("filtered" in str(w) for w in schema.warnings) == 1


def test_semicolons_inside_comments_and_strings_do_not_split_statements():
    schema = parse_ddl("""
        -- a comment; with a semicolon
        /* and a block; comment */
        CREATE TABLE a (id INT NOT NULL PRIMARY KEY, s VARCHAR(5) NOT NULL DEFAULT 'a;b');
    """)
    assert list(schema.tables) == ["a"] and schema.warnings == []
    assert schema.table("a").column("s").default == "'a;b'"


def test_an_unreadable_table_is_named_in_a_warning_not_dropped_silently():
    schema = parse_ddl(
        "CREATE TABLE broken (id INT NOT NULL, INDEX ix NONCLUSTERED COLUMNSTORE (id));\n"
        "CREATE TABLE ok (id INT);")
    assert "ok" in schema.tables and "broken" not in schema.tables
    assert any("broken" in str(w) and "LEFT OUT" in str(w) for w in schema.warnings)


def test_rowversion_columns_are_left_out_with_a_warning():
    schema = parse_ddl("CREATE TABLE a (id INT NOT NULL PRIMARY KEY, rv TIMESTAMP NOT NULL);")
    assert schema.table("a").column_names == ["id"]
    assert any("rowversion" in str(w) for w in schema.warnings)


def test_datetime2_precision_is_not_a_length():
    schema = parse_ddl("CREATE TABLE a (id INT NOT NULL PRIMARY KEY, d DATETIME2(7) NULL);")
    column = schema.table("a").column("d")
    assert column.data_type == "DATETIME2" and column.length is None


SSMS = Path(__file__).parent.parent / "examples" / "ssms_style" / "schema.sql"


def test_ssms_generated_script_is_read_completely():
    schema = parse_ddl_file(SSMS)
    assert list(schema.tables) == ["Accounts", "Entries"]
    accounts, entries = schema.table("Accounts"), schema.table("Entries")
    assert accounts.primary_key == ("AccountId",) and entries.primary_key == ("EntryId",)
    assert accounts.column("Notes").length == -1  # nvarchar(max)
    assert "RowVer" not in accounts.column_names
    fk = entries.foreign_keys[0]
    assert (fk.name, fk.columns, fk.ref_table, fk.ref_columns) == (
        "FK_Entries_Accounts", ("AccountId",), "Accounts", ("AccountId",))
    assert [c.name for c in entries.checks] == ["CK_Entries_Kind"]
    assert entries.column("CreatedAt").default == "(getdate())"
    warnings = " ".join(str(w) for w in schema.warnings)
    assert "IDENTITY" in warnings and "rowversion" in warnings
    assert "LEFT OUT" not in warnings


def test_identity_column_produces_warning():
    schema = parse_ddl("CREATE TABLE a (id INT IDENTITY(1,1) NOT NULL PRIMARY KEY);")
    assert any("IDENTITY" in str(w) for w in schema.warnings)


def test_computed_column_is_excluded_with_warning():
    schema = parse_ddl(
        "CREATE TABLE a (id INT NOT NULL PRIMARY KEY, x INT NOT NULL, y AS (x * 2));"
    )
    assert schema.table("a").column_names == ["id", "x"]
    assert any("computed column" in str(w) for w in schema.warnings)


def test_dangling_foreign_key_is_reported():
    schema = parse_ddl("CREATE TABLE b (id INT NOT NULL PRIMARY KEY, a_id INT REFERENCES a (id));")
    assert any("unknown table" in str(w) for w in schema.warnings)
