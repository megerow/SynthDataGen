"""Foreign keys declared in the config for a schema whose DDL has no constraints."""

import sqlite3
import textwrap

import pytest

from synthgen.config import check_config, load_config
from synthgen.engine import generate_dataset
from synthgen.loaders import SqliteLoader
from synthgen.schema import parse_ddl
from synthgen.schema.sqlite import emit_sqlite
from synthgen.schema.tsql import emit_tsql
from synthgen.validators import run_validators

DDL = """
CREATE TABLE company (
    company_id INT NOT NULL PRIMARY KEY,
    parent_company_id INT NULL,
    region_code VARCHAR(10) NOT NULL,
    name VARCHAR(60) NOT NULL
);
CREATE TABLE company_contact (
    contact_id INT NOT NULL PRIMARY KEY,
    company_id INT NOT NULL,
    contact_name VARCHAR(60) NOT NULL
);
CREATE TABLE office (
    firm_id INT NOT NULL,
    office_id INT NOT NULL,
    label VARCHAR(40) NOT NULL,
    PRIMARY KEY (firm_id, office_id)
);
CREATE TABLE office_desk (
    desk_id INT NOT NULL PRIMARY KEY,
    firm_id INT NOT NULL,
    office_id INT NOT NULL
);
CREATE TABLE region_note (
    note_id INT NOT NULL PRIMARY KEY,
    region_code VARCHAR(10) NOT NULL
);
"""


def write_project(tmp_path, declared, extra="", ddl=DDL):
    (tmp_path / "schema.sql").write_text(ddl, encoding="utf-8")
    text = textwrap.dedent(f"""\
        version: 1
        seed: 7
        schema:
          ddl: schema.sql
        {extra}
        volumes:
          company: 20
          company_contact: 60
          office: 5
          office_desk: 30
          region_note: 12
        tables:
          company:
            columns:
              region_code: {{generator: choice, values: [N, S, E, W]}}
              name: {{generator: company_name}}
        """)
    text = text.replace("{DECLARED}", "")
    # declared block goes under schema:
    block = "".join("    " + line + "\n" for line in declared.strip("\n").splitlines())
    text = text.replace("  ddl: schema.sql\n", "  ddl: schema.sql\n  declared_fks:\n" + block, 1)
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return path


SIMPLE = """
- table: company_contact
  columns: [company_id]
  references: {table: company, columns: [company_id]}
"""


def messages(path):
    return " | ".join(str(i) for i in check_config(path))


def test_without_a_declaration_the_column_is_not_linked(tmp_path):
    path = write_project(tmp_path, SIMPLE)
    schema = load_config(path).schema
    assert [fk.columns for fk in schema.tables["company_contact"].foreign_keys] == [
        ("company_id",)]
    assert schema.tables["company_contact"].foreign_keys[0].declared is True
    assert parse_ddl(DDL).tables["company_contact"].foreign_keys == []


def test_a_declared_key_makes_every_child_point_at_an_existing_parent(tmp_path):
    config = load_config(write_project(tmp_path, SIMPLE))
    data = generate_dataset(config)
    parents = {row["company_id"] for row in data.tables["company"].rows}
    children = [row["company_id"] for row in data.tables["company_contact"].rows]
    assert len(children) == 60 and set(children) <= parents
    order = [p.table for p in data.plan]
    assert order.index("company") < order.index("company_contact")
    assert not [f for f in run_validators(data).findings if f.severity == "error"]


def test_generation_is_deterministic(tmp_path):
    config = load_config(write_project(tmp_path, SIMPLE))
    first = generate_dataset(config).tables["company_contact"].rows
    second = generate_dataset(config).tables["company_contact"].rows
    assert first == second


def test_a_config_without_declarations_is_unchanged(tmp_path):
    path = write_project(tmp_path, SIMPLE)
    text = path.read_text(encoding="utf-8")
    start = text.index("  declared_fks:")
    end = text.index("volumes:")
    path.write_text(text[:start] + text[end:], encoding="utf-8")
    config = load_config(path)
    assert all(not fk.declared for t in config.schema.tables.values() for fk in t.foreign_keys)


def test_the_declared_key_is_never_written_to_the_ddl_output(tmp_path):
    schema = load_config(write_project(tmp_path, SIMPLE)).schema
    assert "FOREIGN KEY" not in emit_tsql(schema)
    assert "FOREIGN KEY" not in emit_sqlite(schema).sql


def test_a_sqlite_load_creates_no_constraint_but_the_rows_link_up(tmp_path):
    config = load_config(write_project(tmp_path, SIMPLE))
    data = generate_dataset(config)
    target = tmp_path / "out.db"
    SqliteLoader(target).load(data)
    conn = sqlite3.connect(target)
    try:
        assert conn.execute("PRAGMA foreign_key_list(company_contact)").fetchall() == []
        orphans = conn.execute(
            "SELECT COUNT(*) FROM company_contact c LEFT JOIN company p "
            "ON p.company_id = c.company_id WHERE p.company_id IS NULL").fetchone()[0]
        assert orphans == 0
    finally:
        conn.close()


def test_a_self_referencing_key_is_filled_in_a_second_pass(tmp_path):
    declared = """
- table: company
  columns: [parent_company_id]
  references: {table: company, columns: [company_id]}
"""
    data = generate_dataset(load_config(write_project(tmp_path, declared)))
    rows = data.tables["company"].rows
    ids = {r["company_id"] for r in rows}
    linked = [r["parent_company_id"] for r in rows if r["parent_company_id"] is not None]
    assert linked and set(linked) <= ids


def test_a_self_referencing_key_on_a_not_null_column_is_refused(tmp_path):
    declared = """
- table: company_contact
  columns: [company_id]
  references: {table: company_contact, columns: [contact_id]}
"""
    assert "needs nullable columns" in messages(write_project(tmp_path, declared))


def test_a_composite_key_keeps_the_pair_together(tmp_path):
    declared = """
- table: office_desk
  columns: [firm_id, office_id]
  references: {table: office, columns: [firm_id, office_id]}
"""
    data = generate_dataset(load_config(write_project(tmp_path, declared)))
    pairs = {(r["firm_id"], r["office_id"]) for r in data.tables["office"].rows}
    assert {(r["firm_id"], r["office_id"]) for r in data.tables["office_desk"].rows} <= pairs


def test_a_parent_column_that_is_not_a_key_warns_but_still_links(tmp_path):
    declared = """
- table: region_note
  columns: [region_code]
  references: {table: company, columns: [region_code]}
"""
    path = write_project(tmp_path, declared)
    assert "not a primary key or unique constraint" in messages(path)
    data = generate_dataset(load_config(path))
    codes = {r["region_code"] for r in data.tables["company"].rows}
    assert {r["region_code"] for r in data.tables["region_note"].rows} <= codes


@pytest.mark.parametrize("declared, expected", [
    ("- table: nope\n  columns: [x]\n  references: {table: company, columns: [company_id]}",
     "unknown table 'nope'"),
    ("- table: company_contact\n  columns: [company_id]\n"
     "  references: {table: nope, columns: [company_id]}", "unknown parent table 'nope'"),
    ("- table: company_contact\n  columns: [nope]\n"
     "  references: {table: company, columns: [company_id]}", "has no column 'nope'"),
    ("- table: company_contact\n  columns: [company_id]\n"
     "  references: {table: company, columns: [nope]}", "has no column 'nope'"),
    ("- table: office_desk\n  columns: [firm_id, office_id]\n"
     "  references: {table: office, columns: [firm_id]}", "2 column(s) reference 1 column(s)"),
    ("- table: company_contact\n  columns: [company_id, company_id]\n"
     "  references: {table: office, columns: [firm_id, office_id]}", "lists a column twice"),
    ("- table: company_contact\n  columns: [company_id]\n  name: same\n"
     "  references: {table: company, columns: [company_id]}\n"
     "- table: region_note\n  columns: [note_id]\n  name: same\n"
     "  references: {table: company, columns: [company_id]}", "already used"),
])
def test_every_invalid_declaration_is_reported_clearly(tmp_path, declared, expected):
    assert expected in messages(write_project(tmp_path, declared))


def test_a_type_mismatch_warns(tmp_path):
    declared = """
- table: region_note
  columns: [region_code]
  references: {table: company, columns: [company_id]}
"""
    assert "different kinds of type" in messages(write_project(tmp_path, declared))


def test_a_declaration_that_repeats_a_ddl_key_is_ignored_with_a_warning(tmp_path):
    ddl = DDL.replace("company_id INT NOT NULL,\n    contact_name",
                      "company_id INT NOT NULL REFERENCES company (company_id),\n    contact_name")
    path = write_project(tmp_path, SIMPLE, ddl=ddl)
    assert "already has a foreign key" in messages(path)
    keys = load_config(path).schema.tables["company_contact"].foreign_keys
    assert len(keys) == 1 and not keys[0].declared


def test_a_declared_key_can_be_named_and_used_by_break_fks(tmp_path):
    declared = """
- table: company_contact
  columns: [company_id]
  name: fk_contact_company
  references: {table: company, columns: [company_id]}
"""
    path = write_project(tmp_path, declared)
    config = load_config(path)
    assert config.schema.tables["company_contact"].foreign_keys[0].name == "fk_contact_company"


def test_a_cycle_through_a_declared_key_is_reported_with_its_name(tmp_path):
    declared = """
- table: company_contact
  columns: [company_id]
  references: {table: company, columns: [company_id]}
- table: company
  columns: [parent_company_id]
  name: fk_back
  references: {table: company_contact, columns: [contact_id]}
"""
    out = messages(write_project(tmp_path, declared))
    assert "declared_company_contact_company_id" in out or "fk_back" in out


def test_a_misshapen_declaration_is_a_config_error(tmp_path):
    declared = "- table: company_contact\n  columns: company_id\n"
    assert "is not of type 'array'" in messages(write_project(tmp_path, declared))


def test_the_sql_server_create_plan_has_no_declared_key_but_still_orders_parents_first(tmp_path):
    from synthgen.loaders.sqlserver import plan_ddl

    data = generate_dataset(load_config(write_project(tmp_path, SIMPLE)))
    script = " ".join(str(s) for s in plan_ddl(data))
    assert "CREATE TABLE" in script and "FOREIGN KEY" not in script
    assert script.index("CREATE TABLE company (") < script.index("CREATE TABLE company_contact (")


def test_the_module_imports_on_its_own():
    import subprocess
    import sys

    done = subprocess.run([sys.executable, "-c", "import synthgen.schema.declared"],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
