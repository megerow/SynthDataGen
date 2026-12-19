import sqlite3
from pathlib import Path

import pytest

from synthgen.schema import parse_ddl, parse_ddl_file
from synthgen.schema.model import Column
from synthgen.schema.sqlite import emit_sqlite, sqlite_type

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "schema.sql"


@pytest.fixture(scope="module")
def legal_ddl():
    return emit_sqlite(parse_ddl_file(EXAMPLE))


@pytest.fixture()
def db(legal_ddl):
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(legal_ddl.sql)
    yield conn
    conn.close()


@pytest.mark.parametrize(
    ("data_type", "expected"),
    [("INT", "INTEGER"), ("BIT", "INTEGER"), ("DECIMAL", "NUMERIC"), ("NVARCHAR", "TEXT"),
     ("DATE", "TEXT"), ("DATETIMEOFFSET", "TEXT"), ("UNIQUEIDENTIFIER", "TEXT"),
     ("VARBINARY", "BLOB"), ("FLOAT", "REAL")],
)
def test_type_mapping(data_type, expected):
    assert sqlite_type(Column("c", data_type)) == expected


def test_unknown_type_is_none():
    assert sqlite_type(Column("c", "GEOGRAPHY")) is None


def test_legal_schema_emits_without_warnings(legal_ddl):
    assert legal_ddl.warnings == []


def test_all_tables_created(db):
    names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert len(names) == 12
    assert {"clients", "time_entries", "matter_timekeepers"} <= names


def test_foreign_keys_are_declared(db):
    fks = db.execute("PRAGMA foreign_key_list(time_entries)").fetchall()
    targets = {row[2] for row in fks}
    assert targets == {"matter_timekeepers", "invoice_lines"}


def test_check_constraint_is_enforced(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO clients (client_id, client_number, name, status, opened_on) "
            "VALUES (1, 'C-1', 'Example Client', 'bogus', '2020-01-01')"
        )


def test_foreign_key_is_enforced_when_pragma_on(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO client_contacts (contact_id, client_id, full_name, is_primary) "
            "VALUES (1, 999, 'Pat Example', 1)"
        )


def test_valid_rows_insert_and_composite_pk_works(db):
    db.execute("INSERT INTO practice_groups VALUES (1, 'Example Group')")
    db.execute("INSERT INTO offices VALUES (1, 'Example Office', 'Exampleville', 'ZZ')")
    db.execute("INSERT INTO clients VALUES (1, 'C-1', 'Example Client', NULL, 'active', "
               "'2020-01-01', NULL)")
    db.execute("INSERT INTO timekeepers VALUES (1, 'E1', 'Sam Example', 'partner', 1, 1, "
               "'2010-01-01', NULL)")
    db.execute("INSERT INTO matters VALUES (1, 1, 'M-1', 'Example matter', NULL, 'advisory', "
               "'hourly', 1, 1, 'open', '2021-01-01', NULL)")
    db.execute("INSERT INTO matter_timekeepers VALUES (1, 1, 'lead', '2021-01-01')")
    with pytest.raises(sqlite3.IntegrityError):  # duplicate composite key
        db.execute("INSERT INTO matter_timekeepers VALUES (1, 1, 'lead', '2021-01-01')")


def test_schema_qualified_names_are_flattened():
    out = emit_sqlite(parse_ddl("CREATE TABLE billing.invoices (id INT NOT NULL PRIMARY KEY);"))
    assert 'CREATE TABLE "billing__invoices"' in out.sql
    sqlite3.connect(":memory:").executescript(out.sql)


def test_unmapped_type_falls_back_to_text_with_warning():
    out = emit_sqlite(parse_ddl("CREATE TABLE a (id INT NOT NULL PRIMARY KEY, g GEOGRAPHY NULL);"))
    assert any("GEOGRAPHY" in w for w in out.warnings)
    sqlite3.connect(":memory:").executescript(out.sql)


def test_default_expression_is_transpiled():
    out = emit_sqlite(parse_ddl(
        "CREATE TABLE a (id INT NOT NULL PRIMARY KEY, flag BIT NOT NULL DEFAULT 0);"
    ))
    conn = sqlite3.connect(":memory:")
    conn.executescript(out.sql)
    conn.execute("INSERT INTO a (id) VALUES (1)")
    assert conn.execute("SELECT flag FROM a").fetchone() == (0,)


def test_cyclic_schema_still_emits():
    out = emit_sqlite(parse_ddl("""
        CREATE TABLE a (id INT NOT NULL PRIMARY KEY, b_id INT NULL REFERENCES b (id));
        CREATE TABLE b (id INT NOT NULL PRIMARY KEY, a_id INT NULL REFERENCES a (id));
    """))
    sqlite3.connect(":memory:").executescript(out.sql)
