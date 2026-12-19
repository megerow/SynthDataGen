"""Leaving tables and columns out of a project: what is allowed, what is refused and why."""

import sqlite3
import textwrap
from pathlib import Path

import pytest

from synthgen.config import check_config, load_config
from synthgen.engine import generate_dataset
from synthgen.loaders import SqliteLoader

DDL = """
CREATE TABLE people (
    id INT NOT NULL PRIMARY KEY,
    name NVARCHAR(50) NOT NULL,
    nick NVARCHAR(20) NULL,
    email NVARCHAR(60) NULL UNIQUE,
    note NVARCHAR(80) NULL,
    code NVARCHAR(10) NULL,
    region NVARCHAR(10) NULL,
    audit_by NVARCHAR(20) NOT NULL DEFAULT 'x',
    CONSTRAINT ck_code CHECK (code IS NULL OR LEN(code) > 1)
);
CREATE TABLE pets (
    id INT NOT NULL PRIMARY KEY,
    owner_id INT NOT NULL REFERENCES people (id),
    kind NVARCHAR(20) NULL
);
CREATE TABLE audit_log (id INT NOT NULL PRIMARY KEY, what NVARCHAR(20) NULL);
CREATE TABLE people_backup (id INT NOT NULL PRIMARY KEY, name NVARCHAR(50) NULL);
"""

BASE = """\
version: 1
seed: 3
schema: {ddl: schema.sql}
volumes: {people: 5, pets: 8, audit_log: 4, people_backup: 3}
"""


def make(tmp_path: Path, extra: str = "") -> Path:
    (tmp_path / "schema.sql").write_text(DDL, encoding="utf-8")
    path = tmp_path / "config.yaml"
    path.write_text(BASE + extra, encoding="utf-8")
    return path


def check(tmp_path: Path, extra: str = ""):
    config, issues = check_config(make(tmp_path, textwrap.dedent(extra)))
    return config, " | ".join(i.message for i in issues if i.severity == "error")


def test_nothing_is_left_out_unless_asked(tmp_path):
    config, errors = check(tmp_path)
    assert not errors and len(config.schema.tables) == 4
    assert config.excluded_tables == [] and config.excluded_columns == []


def test_a_table_with_no_dependants_is_left_out_everywhere_downstream(tmp_path):
    config, errors = check(tmp_path, "exclude_tables: [audit_log, people_backup]\n")
    assert not errors
    assert sorted(config.schema.tables) == ["people", "pets"]
    assert config.excluded_tables == ["audit_log", "people_backup"]
    data = generate_dataset(config)
    assert sorted(data.tables) == ["people", "pets"]


def test_settings_for_an_excluded_table_are_ignored_not_errors_and_come_back(tmp_path):
    body = """\
        tables:
          audit_log:
            columns:
              what: {generator: constant, value: x}
        rules:
          - {name: r1, table: audit_log, expression: "what IS NOT NULL"}
        """
    on, errors = check(tmp_path, "exclude_tables: [audit_log]\n" + textwrap.dedent(body))
    assert not errors and on.ignored_settings >= 2
    off, errors = check(tmp_path, textwrap.dedent(body))
    assert "audit_log" in off.schema.tables and off.ignored_settings == 0


def test_a_table_other_tables_point_to_is_refused_with_the_names(tmp_path):
    config, errors = check(tmp_path, "exclude_tables: [people]\n")
    assert config is None
    assert "people cannot be left out while pets points to it" in errors


def test_the_table_and_its_dependants_can_go_together(tmp_path):
    config, errors = check(tmp_path, "exclude_tables: [people, pets]\n")
    assert not errors and sorted(config.schema.tables) == ["audit_log", "people_backup"]


def test_an_unknown_table_is_refused_with_a_hint(tmp_path):
    _, errors = check(tmp_path, "exclude_tables: [audit_lg]\n")
    assert "not in the schema" in errors and "audit_log" in errors


def test_allowed_columns_are_removed_and_their_settings_ignored(tmp_path):
    config, errors = check(tmp_path, """\
        tables:
          people:
            exclude_columns: [nick, note, audit_by]
            columns:
              note: {generator: constant, value: n}
        """)
    assert not errors
    names = config.schema.tables["people"].column_names
    assert "nick" not in names and "note" not in names and "audit_by" not in names
    assert "name" in names and "id" in names
    assert config.excluded_columns == ["people.audit_by", "people.nick", "people.note"]
    assert "note" not in config.tables.get("people", {}) and config.ignored_settings >= 1
    rows = generate_dataset(config).tables["people"].rows
    assert rows and all(len(row) == len(names) for row in rows)


@pytest.mark.parametrize("column, reason", [
    ("id", "primary key"),
    ("name", "NOT NULL with no default"),
    ("email", "unique constraint"),
    ("code", "CHECK constraint"),
])
def test_protected_people_columns_are_refused_with_the_reason(tmp_path, column, reason):
    config, errors = check(tmp_path, f"tables:\n  people:\n    exclude_columns: [{column}]\n")
    assert config is None
    assert f"people.{column} cannot be left out" in errors and reason in errors


def test_a_foreign_key_column_is_refused_on_either_side(tmp_path):
    _, child = check(tmp_path, "tables:\n  pets:\n    exclude_columns: [owner_id]\n")
    assert "foreign key" in child
    # the parent's key is also its primary key; the reason shown is the first that applies
    _, parent = check(tmp_path, "tables:\n  people:\n    exclude_columns: [id]\n")
    assert "cannot be left out" in parent


def test_a_column_used_by_a_rule_or_another_columns_setting_is_refused(tmp_path):
    _, rule = check(tmp_path, """\
        rules:
          - {name: needs_region, table: people, expression: "region IS NULL OR code IS NOT NULL"}
        tables:
          people:
            exclude_columns: [region]
        """)
    assert "used by the rule 'needs_region'" in rule
    _, setting = check(tmp_path, """\
        tables:
          people:
            exclude_columns: [nick]
            columns:
              email: {generator: email, first_name: nick, last_name: name}
        """)
    assert "named by the setting of column people.email" in setting


def test_a_column_of_an_excluded_table_is_not_judged_on_its_own(tmp_path):
    config, errors = check(tmp_path, """\
        exclude_tables: [people_backup]
        tables:
          people_backup:
            exclude_columns: [id]
        """)
    assert not errors and "people_backup" not in config.schema.tables


def test_an_excluded_column_the_database_fills_itself_on_an_existing_table(tmp_path):
    config, errors = check(tmp_path, """\
        exclude_tables: [audit_log, people_backup]
        tables:
          people:
            exclude_columns: [nick, audit_by]
        """)
    assert not errors
    db = tmp_path / "dev.db"
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE people (id INT NOT NULL PRIMARY KEY, name TEXT NOT NULL, nick TEXT NULL,
            email TEXT NULL UNIQUE, note TEXT NULL, code TEXT NULL, region TEXT NULL,
            audit_by TEXT NOT NULL DEFAULT 'x');
        CREATE TABLE pets (id INT NOT NULL PRIMARY KEY, owner_id INT NOT NULL, kind TEXT NULL);
    """)
    conn.commit()
    conn.close()
    SqliteLoader(db, existing_schema=True).load(generate_dataset(config))
    rows = sqlite3.connect(db).execute("SELECT nick, audit_by FROM people").fetchall()
    assert rows and all(nick is None and by == "x" for nick, by in rows)


def test_the_example_project_is_unchanged_by_the_feature():
    example = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"
    config = load_config(example)
    assert config.excluded_tables == [] and config.ignored_settings == 0


def test_a_table_left_out_is_not_created_by_the_sql_server_load_either(tmp_path):
    from synthgen.loaders.sqlserver import plan_ddl
    config, errors = check(tmp_path, "exclude_tables: [audit_log]\n")
    assert not errors
    run, skipped = plan_ddl(generate_dataset(config))
    text = "\n".join(run)
    assert "people_backup" in text and "audit_log" not in text
    assert any("audit_log" in note for note in skipped)
