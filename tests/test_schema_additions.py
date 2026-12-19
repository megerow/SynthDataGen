"""Tables and columns added in the settings: merged into the schema, refused when unsafe, and
written back out as T-SQL that parses to the same model."""

from pathlib import Path

import pytest

from synthgen.config import check_config
from synthgen.engine import generate_dataset
from synthgen.schema import parse_ddl

DDL = """
CREATE TABLE PB.Company (CompanyID INT NOT NULL PRIMARY KEY, Name NVARCHAR(40) NULL);
CREATE TABLE PB.Deal (DealID INT NOT NULL PRIMARY KEY, CompanyID INT NOT NULL REFERENCES
    PB.Company (CompanyID));
"""
BLANK = "-- Blank project: tables are added in the project settings.\n"
BASE = "version: 1\nseed: 3\nschema:\n  ddl: schema.sql\n"
ADDED = """\
  added:
    tables:
      Matter:
        columns:
          - {name: MatterID, type: INT, identity: true}
          - {name: Title, type: NVARCHAR, length: 120, nullable: false, default: "''"}
          - {name: CompanyID, type: INT}
          - {name: Opened, type: DATE}
        primary_key: [MatterID]
        unique: [[Title]]
        links:
          - {columns: [CompanyID], references: {table: PB.Company, columns: [CompanyID]}}
    columns:
      PB.Company:
        - {name: Region, type: NVARCHAR, length: 40}
        - {name: Tier, type: INT, nullable: false, default: "1"}
"""
TAIL = "volumes: {}\ndefault_volume: 6\n"


def make(tmp_path: Path, added: str = ADDED, ddl: str = DDL, tail: str = TAIL):
    (tmp_path / "schema.sql").write_text(ddl, encoding="utf-8")
    path = tmp_path / "config.yaml"
    path.write_text(BASE + added + tail, encoding="utf-8")
    config, issues = check_config(path)
    return config, " | ".join(i.message for i in issues if i.severity == "error")


def test_nothing_changes_without_additions(tmp_path):
    config, errors = make(tmp_path, added="")
    assert not errors and config.added.any is False and config.ddl_extra == ""
    assert config.ddl_text().strip() == DDL.strip()


def test_new_tables_and_columns_join_the_schema_like_any_other(tmp_path):
    config, errors = make(tmp_path)
    assert not errors, errors
    matter = config.schema.tables["Matter"]
    assert [c.name for c in matter.columns] == ["MatterID", "Title", "CompanyID", "Opened"]
    assert matter.primary_key == ("MatterID",) and matter.column("MatterID").identity
    assert not matter.column("MatterID").nullable and not matter.column("Title").nullable
    assert matter.column("Title").length == 120 and matter.column("Title").default == "''"
    assert [fk.ref_table for fk in matter.foreign_keys] == ["PB.Company"]
    assert not matter.foreign_keys[0].declared
    company = config.schema.tables["PB.Company"]
    assert [c.name for c in company.columns] == ["CompanyID", "Name", "Region", "Tier"]
    assert config.added.tables == ["Matter"] and config.added.columns == {
        "PB.Company": ["Region", "Tier"]}
    data = generate_dataset(config)
    assert len(data.tables["Matter"].rows) == 6
    parents = {r["CompanyID"] for r in data.tables["PB.Company"].rows}
    assert {r["CompanyID"] for r in data.tables["Matter"].rows} <= parents | {None}
    assert all("Region" in r and "Tier" in r for r in data.tables["PB.Company"].rows)


def test_the_script_for_the_additions_reads_back_to_the_same_model(tmp_path):
    config, _ = make(tmp_path)
    text = config.ddl_text()
    assert text.startswith(DDL.strip()) or DDL.strip() in text
    assert "ALTER TABLE [PB].[Company] ADD [Region]" in text and "CREATE TABLE [Matter]" in text
    again = parse_ddl(text)
    assert set(again.tables) == set(config.schema.tables)
    for key, table in config.schema.tables.items():
        other = again.tables[key]
        assert [(c.name, c.data_type, c.nullable, c.identity) for c in other.columns] == \
            [(c.name, c.data_type, c.nullable, c.identity) for c in table.columns], key
        assert other.primary_key == table.primary_key
        assert {(fk.columns, fk.ref_table) for fk in other.foreign_keys} == \
            {(fk.columns, fk.ref_table) for fk in table.foreign_keys}


def test_a_blank_project_is_only_what_was_added(tmp_path):
    added = """\
  added:
    tables:
      Client:
        columns: [{name: ClientID, type: INT, identity: true}, {name: Name, type: VARCHAR}]
        primary_key: [ClientID]
      Matter:
        columns: [{name: MatterID, type: INT, identity: true}, {name: ClientID, type: INT}]
        primary_key: [MatterID]
        links: [{columns: [ClientID], references: {table: Client, columns: [ClientID]}}]
"""
    config, errors = make(tmp_path, added, ddl=BLANK)
    assert not errors, errors
    assert sorted(config.schema.tables) == ["Client", "Matter"]
    text = config.ddl_text()
    assert text.index("CREATE TABLE [Client]") < text.index("CREATE TABLE [Matter]")
    assert set(parse_ddl(text).tables) == {"Client", "Matter"}
    assert len(generate_dataset(config).tables["Matter"].rows) == 6


@pytest.mark.parametrize("fragment, words", [
    ("tables: {'bad name': {columns: [{name: a, type: INT}]}}", "not a usable table name"),
    ("tables: {Matter: {columns: [{name: 'a b', type: INT}]}}", "does not match"),
    ("tables: {'PB.Company': {columns: [{name: a, type: INT}]}}", "already exists"),
    ("tables: {M: {columns: [{name: a, type: GEOGRAPHY}]}}", "is not one of"),
    ("tables: {M: {columns: [{name: a, type: INT, default: 'DROP TABLE x'}]}}", "default must be"),
    ("tables: {M: {columns: [{name: a, type: VARCHAR, identity: true}]}}", "identity column"),
    ("tables: {M: {columns: [{name: a, type: INT}, {name: A, type: INT}]}}", "appears twice"),
    ("tables: {M: {columns: [{name: a, type: INT}], primary_key: [zz]}}", "has no column 'zz'"),
    ("tables: {M: {columns: [{name: a, type: INT}], links: [{columns: [a], references: "
     "{table: Nope, columns: [x]}}]}}", "no table 'Nope'"),
    ("tables: {M: {columns: [{name: a, type: VARCHAR}], links: [{columns: [a], references: "
     "{table: PB.Company, columns: [CompanyID]}}]}}", "different kinds of type"),
    ("tables: {M: {columns: [{name: a, type: INT}], links: [{columns: [a], references: "
     "{table: PB.Deal, columns: [CompanyID]}}]}}", "have a primary key or unique key"),
    ("columns: {'PB.Company': [{name: Name, type: INT}]}", "already has a column"),
    ("columns: {'PB.Company': [{name: X, type: INT, nullable: false}]}",
     "nullable or give it a default"),
    ("columns: {'PB.Company': [{name: X, type: INT, identity: true}]}", "identity column cannot"),
    ("columns: {Nope: [{name: X, type: INT}]}", "no table 'Nope' in the DDL"),
])
def test_unsafe_or_wrong_additions_are_refused_and_say_why(tmp_path, fragment, words):
    config, errors = make(tmp_path, f"  added: {{{fragment}}}\n")
    assert config is None and words in errors, errors


def test_additions_can_be_left_out_like_other_tables_and_columns(tmp_path):
    config, errors = make(tmp_path, ADDED + "")
    assert not errors
    path = tmp_path / "config.yaml"
    path.write_text(path.read_text(encoding="utf-8")
                    + "exclude_tables: [Matter]\ntables:\n  PB.Company:\n    exclude_columns: "
                    "[Region]\n", encoding="utf-8")
    config, issues = check_config(path)
    assert not [i for i in issues if i.severity == "error"]
    assert "Matter" not in config.schema.tables and "Region" not in \
        config.schema.tables["PB.Company"].column_names
    assert "Matter" not in config.ddl_extra and "[Region]" not in config.ddl_extra
    assert "[Tier]" in config.ddl_extra


def test_added_tables_reach_the_files_the_scripts_and_a_sqlite_load(tmp_path):
    import sqlite3

    from synthgen.loaders import SqliteLoader
    from synthgen.writers import export_dataset
    added = """\
  added:
    tables:
      Client:
        columns: [{name: ClientID, type: INT, identity: true}, {name: Name, type: VARCHAR}]
        primary_key: [ClientID]
      Matter:
        columns: [{name: MatterID, type: INT, identity: true}, {name: ClientID, type: INT},
                  {name: Fee, type: DECIMAL, precision: 12, scale: 2}]
        primary_key: [MatterID]
        links: [{columns: [ClientID], references: {table: Client, columns: [ClientID]}}]
"""
    config, errors = make(tmp_path, added, ddl=BLANK)
    assert not errors, errors
    data = generate_dataset(config)
    out = tmp_path / "out"
    export_dataset(data, out, ("csv", "json", "sql", "xlsx"))
    found = {str(p.relative_to(out)).replace("\\", "/") for p in out.rglob("*") if p.is_file()}
    assert {"csv/Client.csv", "csv/Matter.csv", "dataset.xlsx"} <= found, found
    sqlserver = next(p for p in out.rglob("schema.sqlserver.sql")).read_text(encoding="utf-8")
    assert "CREATE TABLE [Client]" in sqlserver and "CREATE TABLE [Matter]" in sqlserver
    db = tmp_path / "dev.db"
    SqliteLoader(db).load(data)
    conn = sqlite3.connect(db)
    assert conn.execute('SELECT COUNT(*) FROM "Matter"').fetchone()[0] == 6
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_the_audit_manifest_records_a_hash_of_the_added_script(tmp_path):
    import hashlib

    from synthgen.audit import build_manifest
    from synthgen.safety import load_safety
    from synthgen.validators import run_validators

    def manifest(config):
        data, safety = generate_dataset(config), load_safety()
        return build_manifest(data, run_validators(data, safety), safety)["config"]

    config, _ = make(tmp_path)
    (tmp_path / "plain").mkdir()
    plain, _ = make(tmp_path / "plain", added="")
    assert manifest(config)["added_ddl_sha256"] == hashlib.sha256(
        config.ddl_extra.encode("utf-8")).hexdigest()
    assert "added_ddl_sha256" not in manifest(plain)
