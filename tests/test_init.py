import shutil
from pathlib import Path

import pytest
import yaml

from synthgen.checks import allowed_values
from synthgen.cli import main
from synthgen.config import check_config, load_config
from synthgen.engine import generate_dataset
from synthgen.scaffold.heuristics import snake, suggest, words
from synthgen.scaffold.init import build_starter_config, write_starter_config
from synthgen.schema import parse_ddl, parse_ddl_file
from synthgen.schema.model import Column
from synthgen.validators import run_validators

EXAMPLES = Path(__file__).parent.parent / "examples"


def scaffold_project(tmp_path, example):
    project = tmp_path / example
    project.mkdir()
    shutil.copy(EXAMPLES / example / "schema.sql", project / "schema.sql")
    scaffold = write_starter_config(project / "schema.sql", project / "config.yaml")
    return project, scaffold


# --- the generated config actually works ----------------------------


@pytest.mark.parametrize("example", ["legal_schema", "patents", "ssms_style"])
def test_the_starter_config_validates_generates_and_passes_every_check(tmp_path, example):
    project, scaffold = scaffold_project(tmp_path, example)
    config, issues = check_config(project / "config.yaml")
    assert [str(i) for i in issues if i.severity == "error"] == []
    dataset = generate_dataset(config)
    report = run_validators(dataset)
    assert report.passed, [str(f) for f in report.errors]
    assert scaffold.guessed > 0 and sum(dataset.row_counts().values()) > 0


def test_a_config_schema_copy_is_written_next_to_the_config(tmp_path):
    project, _ = scaffold_project(tmp_path, "patents")
    text = (project / "config.yaml").read_text(encoding="utf-8")
    assert text.startswith("# yaml-language-server: $schema=./config.schema.json")
    assert (project / "config.schema.json").is_file()


def test_the_starter_is_commented_and_valid_yaml(tmp_path):
    project, _ = scaffold_project(tmp_path, "patents")
    text = (project / "config.yaml").read_text(encoding="utf-8")
    assert "STARTER CONFIG" in text and "# name suggests" in text
    data = yaml.safe_load(text)
    assert data["version"] == 1 and "volumes" in data and "tables" in data


def test_volumes_grow_from_parents_to_children(tmp_path):
    schema = parse_ddl_file(EXAMPLES / "patents" / "schema.sql")
    text = build_starter_config(schema, tmp_path / "s.sql", tmp_path / "c.yaml").text
    volumes = yaml.safe_load(text)["volumes"]
    assert volumes["applicants"] == volumes["inventors"] == 25
    assert volumes["applications"] == 100
    assert volumes["claims"] == volumes["fees"] == 400


# --- the guesses ----------------------------


def test_guesses_for_the_patents_schema(tmp_path):
    project, _ = scaffold_project(tmp_path, "patents")
    columns = {t: c["columns"] for t, c in
               yaml.safe_load((project / "config.yaml").read_text(encoding="utf-8"))["tables"]
               .items()}
    assert columns["applicants"]["legal_name"]["generator"] == "company_name"
    assert columns["applicants"]["country"]["generator"] == "country_code"
    assert columns["applicants"]["contact_email"]["generator"] == "email"
    assert columns["inventors"]["full_name"]["generator"] == "person_name"
    assert columns["inventors"]["city"]["generator"] == "city_name"
    assert columns["applications"]["abstract"]["generator"] == "text"
    assert columns["applications"]["application_number"]["generator"] == "pattern"
    assert columns["claims"]["is_independent"]["generator"] == "boolean"
    assert columns["fees"]["amount"]["generator"] == "decimal_range"
    assert columns["office_actions"]["response_due_on"]["generator"] == "date_offset"
    assert columns["office_actions"]["response_due_on"]["from"] == "mailed_on"
    # keys, foreign keys, identity columns, and CHECK-listed columns are left to the engine
    assert "application_id" not in columns["applications"]
    assert "applicant_id" not in columns["applications"] and "status" not in columns["applications"]
    assert "applicant_id" not in columns["applicants"]


def test_nullable_columns_get_a_null_rate_and_keys_do_not(tmp_path):
    project, _ = scaffold_project(tmp_path, "patents")
    columns = yaml.safe_load((project / "config.yaml").read_text(encoding="utf-8"))[
        "tables"]["applications"]["columns"]
    assert columns["abstract"]["null_rate"] == 0.15
    assert "null_rate" not in columns["application_number"]
    assert "null_rate" not in columns["filing_date"]


def test_identifier_patterns_fit_the_column_length():
    table = parse_ddl("CREATE TABLE t (code VARCHAR(5) NOT NULL PRIMARY KEY, "
                      "ref VARCHAR(2) NOT NULL);").table("t")
    code = suggest(table, table.column("code"), is_key=True, start_column=None)
    assert code.generator == "pattern" and len(code.params["pattern"].format(n=1)) <= 5
    assert suggest(table, table.column("ref"), is_key=True, start_column=None) is None


@pytest.mark.parametrize(("name", "expected"), [
    ("AccountName", ["account", "name"]), ("account_name", ["account", "name"]),
    ("billing-code", ["billing", "code"]), ("URL2Go", ["url2", "go"]),
])
def test_name_splitting(name, expected):
    assert words(name) == expected
    assert snake("AccountName") == "account_name"


def test_unsuitable_types_are_never_given_a_generator():
    table = parse_ddl("CREATE TABLE t (id INT NOT NULL PRIMARY KEY, email INT NULL, "
                      "amount VARCHAR(10) NULL);").table("t")
    # 'email' on an INT column is not text: the heuristic must not produce an email generator
    assert suggest(table, table.column("email"), is_key=False, start_column=None) is None
    assert suggest(table, table.column("amount"), is_key=False, start_column=None) is None


def test_unique_name_like_columns_are_flagged_for_a_look(tmp_path):
    ddl = tmp_path / "s.sql"
    ddl.write_text("CREATE TABLE people (id INT NOT NULL PRIMARY KEY, "
                   "full_name NVARCHAR(50) NOT NULL UNIQUE);", encoding="utf-8")
    scaffold = write_starter_config(ddl, tmp_path / "c.yaml")
    assert any("must be unique" in n and "full_name" in n for n in scaffold.notes)
    assert "# TODO" in (tmp_path / "c.yaml").read_text(encoding="utf-8")


def test_composite_unique_keys_are_not_mistaken_for_single_column_uniqueness(tmp_path):
    ddl = tmp_path / "s.sql"
    ddl.write_text("CREATE TABLE t (id INT NOT NULL PRIMARY KEY, a NVARCHAR(30) NOT NULL, "
                   "b INT NOT NULL, CONSTRAINT u UNIQUE (a, b));", encoding="utf-8")
    assert write_starter_config(ddl, tmp_path / "c.yaml").notes == []


# --- allowed values read from CHECK constraints ----------------------------


@pytest.mark.parametrize(("expression", "column", "expected"), [
    ("status IN ('a','b')", "status", ["a", "b"]),
    ("([status]='a' OR [status]='b')", "status", ["a", "b"]),
    ("(([Kind]='debit' OR [Kind]='credit'))", "Kind", ["debit", "credit"]),
    ("n IN (1, 2, 3)", "n", [1, 2, 3]),
    ("([lvl]=(1) OR [lvl]=(-2))", "lvl", [1, -2]),
    ("x IS NULL OR x IN ('a', 'b')", "x", ["a", "b"]),
    ("a = 'x' OR b = 'y'", "a", []),
    ("status > 'a'", "status", []),
    ("closed_on IS NULL OR closed_on >= opened_on", "closed_on", []),
    ("not valid sql ((", "x", []),
])
def test_allowed_values_from_check_constraints(expression, column, expected):
    assert allowed_values(expression, column) == expected


# --- CLI ----------------------------


def test_cli_init_writes_the_config_and_explains_next_steps(tmp_path, capsys):
    ddl = tmp_path / "schema.sql"
    shutil.copy(EXAMPLES / "patents" / "schema.sql", ddl)
    assert main(["init", "--ddl", str(ddl)]) == 0
    out = capsys.readouterr().out
    assert "wrote" in out and "next: synthgen validate-config" in out
    assert main(["validate-config", str(tmp_path / "config.yaml")]) == 0
    load_config(tmp_path / "config.yaml")


def test_cli_init_refuses_to_overwrite_without_force(tmp_path, capsys):
    ddl = tmp_path / "schema.sql"
    shutil.copy(EXAMPLES / "patents" / "schema.sql", ddl)
    out = tmp_path / "config.yaml"
    out.write_text("keep", encoding="utf-8")
    assert main(["init", "--ddl", str(ddl)]) == 1
    assert out.read_text(encoding="utf-8") == "keep"
    assert "--force" in capsys.readouterr().err
    assert main(["init", "--ddl", str(ddl), "--force", "--seed", "7"]) == 0
    assert "seed: 7" in out.read_text(encoding="utf-8")
    assert main(["init", "--ddl", str(tmp_path / "missing.sql")]) == 1


def test_cli_init_reports_schema_problems_but_still_writes_a_config(tmp_path, capsys):
    ddl = tmp_path / "schema.sql"
    shutil.copy(EXAMPLES / "awkward_schema" / "schema.sql", ddl)
    assert main(["init", "--ddl", str(ddl)]) == 0
    captured = capsys.readouterr()
    assert "problem(s) in the schema must be fixed first" in captured.err
    assert (tmp_path / "config.yaml").is_file()
    assert "cycle" in (tmp_path / "config.yaml").read_text(encoding="utf-8")


def test_guess_columns_keep_their_declared_types():
    # every suggestion must suit its column type, for every example schema
    for example in ("legal_schema", "patents", "ssms_style", "awkward_schema"):
        schema = parse_ddl_file(EXAMPLES / example / "schema.sql")
        for table in schema.tables.values():
            for column in table.columns:
                found = suggest(table, column, is_key=False, start_column=None)
                if found is None:
                    continue
                from synthgen.config.generators import GENERATORS, type_category

                spec = GENERATORS[found.generator]
                assert type_category(column.data_type) in spec.categories, (
                    example, table.name, column.name, found.generator)


def test_column_dataclass_has_the_default_the_scaffold_relies_on():
    assert Column("c", "INT").identity is False


@pytest.mark.parametrize(("column", "generator", "params"), [
    ("first_name", "given_name", {}), ("middle_name", "given_name", {}),
    ("FirstName", "given_name", {}), ("forename", "given_name", {}),
    ("middle_initial", "given_name", {"initial": True}),
    ("last_name", "last_name", {}), ("surname", "last_name", {}),
    ("LastName", "last_name", {}), ("family_name", "last_name", {}),
])
def test_split_name_columns_get_name_generators(column, generator, params):
    table = parse_ddl(f"CREATE TABLE people (id INT NOT NULL PRIMARY KEY, "
                      f"{column} NVARCHAR(40) NULL);").table("people")
    got = suggest(table, table.column(column), is_key=False, start_column=None)
    assert got.generator == generator and got.params == params
