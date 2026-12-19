from pathlib import Path

import pytest

from fakes_sqlserver import Connector, FakeCredential, FakeDb
from synthgen.config import load_config
from synthgen.engine import generate_dataset
from synthgen.loaders.sqlserver import SqlServerLoader, SqlServerTarget
from synthgen.safety import load_safety
from synthgen.schema import parse_ddl, parse_ddl_file
from synthgen.schema.diff import diff_schemas
from synthgen.schema.tsql import emit_tsql
from synthgen.writers import write_sql

SSMS_DIR = Path(__file__).parent.parent / "examples" / "ssms_style"
SERVER = "sandbox-sql.database.windows.net"


@pytest.fixture(scope="module")
def dataset():
    return generate_dataset(load_config(SSMS_DIR / "config.yaml"))


@pytest.fixture()
def allowed(tmp_path, monkeypatch):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(f"sql_server_allowlist: [{SERVER}]\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    return load_safety()


def test_the_parser_flags_identity_columns():
    schema = parse_ddl_file(SSMS_DIR / "schema.sql")
    assert schema.table("Accounts").column("AccountId").identity is True
    assert schema.table("Accounts").column("AccountName").identity is False
    assert schema.table("Entries").has_identity and not parse_ddl(
        "CREATE TABLE t (id INT NOT NULL PRIMARY KEY);").table("t").has_identity


def test_identity_survives_a_round_trip_through_emitted_tsql():
    schema = parse_ddl_file(SSMS_DIR / "schema.sql")
    text = emit_tsql(schema)
    assert "IDENTITY(1,1)" in text
    again = parse_ddl(text)
    assert again.table("Accounts").column("AccountId").identity is True
    assert diff_schemas(schema, again) == []


def test_the_example_with_identity_keys_generates_and_validates(dataset):
    assert [r["AccountId"] for r in dataset.tables["Accounts"].rows] == list(range(1, 21))
    assert "RowVer" not in dataset.tables["Accounts"].columns  # rowversion is left out


def test_loader_turns_identity_insert_on_around_each_table_one_at_a_time(dataset, allowed):
    db = FakeDb()
    loader = SqlServerLoader(SqlServerTarget(SERVER, "devdb"), allowed, FakeCredential(),
                             connect=Connector(db))
    loader.load(dataset)
    statements = db.statements
    flips = [(i, s) for i, s in enumerate(statements) if "IDENTITY_INSERT" in s]
    assert [s for _, s in flips] == [
        "SET IDENTITY_INSERT [dbo].[Accounts] ON", "SET IDENTITY_INSERT [dbo].[Accounts] OFF",
        "SET IDENTITY_INSERT [dbo].[Entries] ON", "SET IDENTITY_INSERT [dbo].[Entries] OFF"]
    index = {s: i for i, s in flips}
    first_account_insert = next(i for i, s in enumerate(statements)
                                if s.startswith("INSERT INTO [dbo].[Accounts]"))
    first_entry_insert = next(i for i, s in enumerate(statements)
                              if s.startswith("INSERT INTO [dbo].[Entries]"))
    assert index["SET IDENTITY_INSERT [dbo].[Accounts] ON"] < first_account_insert
    assert first_account_insert < index["SET IDENTITY_INSERT [dbo].[Accounts] OFF"]
    # never two tables ON at once: Accounts is switched OFF before Entries is switched ON
    assert (index["SET IDENTITY_INSERT [dbo].[Accounts] OFF"]
            < index["SET IDENTITY_INSERT [dbo].[Entries] ON"] < first_entry_insert)


def test_tables_without_identity_columns_are_not_touched(tmp_path, allowed):
    (tmp_path / "s.sql").write_text("CREATE TABLE t (id INT NOT NULL PRIMARY KEY);",
                                    encoding="utf-8")
    (tmp_path / "c.yaml").write_text(
        "version: 1\nseed: 1\nschema: {ddl: s.sql}\nvolumes: {t: 3}\n", encoding="utf-8")
    db = FakeDb()
    SqlServerLoader(SqlServerTarget(SERVER, "d"), allowed, FakeCredential(),
                    connect=Connector(db)).load(generate_dataset(load_config(tmp_path / "c.yaml")))
    assert not any("IDENTITY_INSERT" in s for s in db.statements)


def test_identity_insert_is_switched_off_even_when_the_load_fails(dataset, allowed):
    db = FakeDb(fail_on="INSERT INTO [dbo].[Entries]")
    loader = SqlServerLoader(SqlServerTarget(SERVER, "devdb"), allowed, FakeCredential(),
                             connect=Connector(db))
    with pytest.raises(Exception, match="rolled back"):
        loader.load(dataset)
    assert db.rollbacks == 1  # the transaction (and the session setting with it) is undone


def test_sql_script_brackets_identity_tables_with_identity_insert(dataset, tmp_path):
    text = write_sql(dataset, tmp_path / "data.sql").read_text(encoding="utf-8")
    assert text.index("SET IDENTITY_INSERT [Accounts] ON") < text.index("INSERT INTO [Accounts]")
    assert text.index("INSERT INTO [Accounts]") < text.index("SET IDENTITY_INSERT [Accounts] OFF")
    assert text.index("SET IDENTITY_INSERT [Accounts] OFF") < text.index(
        "SET IDENTITY_INSERT [Entries] ON")
    assert text.rstrip().endswith("SET IDENTITY_INSERT [Entries] OFF;")
