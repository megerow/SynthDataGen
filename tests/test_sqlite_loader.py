import copy
import json
import sqlite3
import textwrap
from decimal import Decimal
from pathlib import Path

import pytest

from synthgen.cli import main
from synthgen.config import load_config
from synthgen.engine import generate_dataset
from synthgen.loaders import LoadError, SqliteLoader

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"


@pytest.fixture(scope="module")
def legal():
    return generate_dataset(load_config(EXAMPLE))


def count(db, table):
    return sqlite3.connect(db).execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]


def test_loads_every_table_with_matching_counts_and_no_fk_violations(legal, tmp_path):
    db = tmp_path / "dev.db"
    result = SqliteLoader(db).load(legal)
    assert result.rows == legal.row_counts()
    for table, n in legal.row_counts().items():
        assert count(db, table) == n
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA foreign_keys=ON")
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_values_arrive_intact(legal, tmp_path):
    db = tmp_path / "dev.db"
    SqliteLoader(db).load(legal)
    conn = sqlite3.connect(db)
    first = legal.tables["time_entries"].rows[0]
    row = conn.execute('SELECT hours, rate, work_date, narrative FROM time_entries '
                       'WHERE time_entry_id = ?', (first["time_entry_id"],)).fetchone()
    assert Decimal(str(row[0])) == first["hours"] and Decimal(str(row[1])) == first["rate"]
    assert row[2] == first["work_date"].isoformat() and row[3] == first["narrative"]


def test_foreign_keys_are_enforced_in_the_created_database(legal, tmp_path):
    db = tmp_path / "dev.db"
    SqliteLoader(db).load(legal)
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA foreign_keys=ON")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO client_contacts (contact_id, client_id, full_name, is_primary) "
                     "VALUES (999999, 999999, 'x', 0)")


def test_existing_tables_are_refused_unless_replace(legal, tmp_path):
    db = tmp_path / "dev.db"
    SqliteLoader(db).load(legal)
    with pytest.raises(LoadError, match="already has table"):
        SqliteLoader(db).load(legal)
    assert count(db, "clients") == 200  # untouched by the refused attempt
    SqliteLoader(db, replace=True).load(legal)
    assert count(db, "clients") == 200


def test_replace_only_touches_tables_the_dataset_defines(legal, tmp_path):
    db = tmp_path / "dev.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE my_notes (id INTEGER PRIMARY KEY, note TEXT)")
    conn.execute("INSERT INTO my_notes VALUES (1, 'keep me')")
    conn.commit()
    conn.close()
    SqliteLoader(db).load(legal)  # a different, unrelated table does not block loading
    SqliteLoader(db, replace=True).load(legal)
    assert sqlite3.connect(db).execute("SELECT note FROM my_notes").fetchall() == [("keep me",)]


def test_failed_load_rolls_back_and_removes_a_file_it_created(legal, tmp_path):
    bad = copy.deepcopy(legal)
    bad.tables["clients"].rows[5]["status"] = "not-allowed"
    db = tmp_path / "fresh.db"
    with pytest.raises(LoadError, match="rolled back"):
        SqliteLoader(db).load(bad)
    assert not db.exists()


def test_failed_replace_leaves_the_original_database_intact(legal, tmp_path):
    db = tmp_path / "dev.db"
    SqliteLoader(db).load(legal)
    bad = copy.deepcopy(legal)
    bad.tables["clients"].rows[5]["status"] = "not-allowed"
    with pytest.raises(LoadError):
        SqliteLoader(db, replace=True).load(bad)
    assert count(db, "clients") == 200 and count(db, "time_entries") == 12000


@pytest.mark.parametrize("path", ["\\\\server\\share\\dev.db", "//server/share/dev.db",
                                  "file:dev.db?mode=rwc", "http://host/dev.db"])
def test_network_paths_and_uris_are_refused(path):
    with pytest.raises(LoadError, match="local file path"):
        SqliteLoader(path)


def test_memory_database_is_allowed(legal):
    result = SqliteLoader(":memory:").load(legal)
    assert result.rows["clients"] == 200


def test_cycle_with_deferred_keys_loads_via_updates(tmp_path):
    (tmp_path / "s.sql").write_text(textwrap.dedent("""
        CREATE TABLE a (id INT NOT NULL PRIMARY KEY, b_id INT NULL,
            CONSTRAINT fk_a_b FOREIGN KEY (b_id) REFERENCES b (id));
        CREATE TABLE b (id INT NOT NULL PRIMARY KEY, a_id INT NOT NULL,
            CONSTRAINT fk_b_a FOREIGN KEY (a_id) REFERENCES a (id));
        """), encoding="utf-8")
    (tmp_path / "c.yaml").write_text(
        "version: 1\nseed: 3\nschema: {ddl: s.sql, break_fks: [fk_a_b]}\nvolumes: {a: 6, b: 6}\n",
        encoding="utf-8")
    ds = generate_dataset(load_config(tmp_path / "c.yaml"))
    result = SqliteLoader(tmp_path / "x.db").load(ds)
    assert result.updates == 6
    conn = sqlite3.connect(tmp_path / "x.db")
    assert conn.execute("SELECT COUNT(*) FROM a WHERE b_id IS NULL").fetchone()[0] == 0


def test_cli_load_creates_database_and_manifest(tmp_path, capsys):
    db = tmp_path / "dev.db"
    assert main(["load", str(EXAMPLE), "--sqlite", str(db)]) == 0
    assert "loaded 18909 rows" in capsys.readouterr().out
    manifest = json.loads((tmp_path / "dev.db.manifest.json").read_text(encoding="utf-8"))
    assert manifest["target"]["type"] == "sqlite"
    assert manifest["target"]["file"] == "dev.db"
    assert len(manifest["target"]["created_tables"]) == 12
    assert main(["load", str(EXAMPLE), "--sqlite", str(db)]) == 1
    assert "already has table" in capsys.readouterr().err
    assert main(["load", str(EXAMPLE), "--sqlite", str(db), "--replace"]) == 0
    assert main(["load", str(EXAMPLE)]) == 2


def test_tsql_only_defaults_do_not_stop_the_sqlite_tables_being_created():
    """SSMS scripts give defaults like N'text', CONVERT(...) and sysutcdatetime(); SQLite must
    still get the table (a default it cannot read is dropped, the loader supplies every value)."""
    import sqlite3

    from synthgen.schema import parse_ddl
    from synthgen.schema.sqlite import emit_sqlite

    ddl = ("CREATE TABLE dbo.T (Id INT NOT NULL PRIMARY KEY, Mode NVARCHAR(20) NOT NULL,"
           " Made DATETIME2 NOT NULL, Flag BIT NOT NULL, Kind NVARCHAR(10) NOT NULL);\n"
           "ALTER TABLE dbo.T ADD DEFAULT (N'binary') FOR Mode;\n"
           "ALTER TABLE dbo.T ADD DEFAULT (sysutcdatetime()) FOR Made;\n"
           "ALTER TABLE dbo.T ADD DEFAULT (CONVERT([bit],(1))) FOR Flag;\n"
           "ALTER TABLE dbo.T ADD DEFAULT (newid()) FOR Kind;\n")
    emitted = emit_sqlite(parse_ddl(ddl))
    with sqlite3.connect(":memory:") as db:
        db.executescript(emitted.sql)                      # must not raise a syntax error
        db.execute("INSERT INTO T (Id, Mode, Made, Flag, Kind) VALUES (1, 'a', 'b', 1, 'c')")
    assert "N'binary'" not in emitted.sql
