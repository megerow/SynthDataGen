"""DDL from other databases uses type names SQL Server lacks (UTINYINT, BOOLEAN...). They are
read as the SQL Server type that holds the same values, said so in the schema check, and
generate fine."""

import pytest

from synthgen.cli import main
from synthgen.schema import parse_ddl
from synthgen.schema.ddl_parser import TYPE_ALIASES
from synthgen.schema.report import build_report

DDL = """
CREATE TABLE dbo.Message (
    MessageId INT NOT NULL PRIMARY KEY,
    Status UTINYINT NOT NULL,
    Priority USMALLINT NOT NULL,
    Retries UINT NULL,
    Flag BOOLEAN NOT NULL,
    Body NVARCHAR(100) NULL
);
"""


def test_foreign_type_names_are_read_as_the_sql_server_type_that_fits():
    columns = {c.name: c.data_type for c in parse_ddl(DDL).tables["Message"].columns}
    assert columns["Status"] == "TINYINT" and columns["Priority"] == "INT"
    assert columns["Retries"] == "BIGINT" and columns["Flag"] == "BIT"
    assert set(TYPE_ALIASES) >= {"UTINYINT", "USMALLINT", "UINT", "UBIGINT", "MEDIUMINT", "BOOLEAN"}


def test_the_schema_check_says_so_and_does_not_block():
    schema = parse_ddl(DDL)
    report = build_report(schema, ddl_text=DDL)
    notes = [i for i in report.items if i.topic == "type treated as another"]
    assert len(notes) == 4 and all(i.level == "note" for i in notes)
    assert "treated as TINYINT" in notes[0].message and "SQL Server" in notes[0].advice
    assert not [i for i in report.items if i.topic == "needs a generator"]
    assert not report.has_problems


def test_data_generates_and_validates_for_those_columns(tmp_path, capsys):
    ddl = tmp_path / "schema.sql"
    ddl.write_text(DDL, encoding="utf-8")
    config = tmp_path / "config.yaml"
    assert main(["init", "--ddl", str(ddl), "--out", str(config)]) == 0
    text = config.read_text(encoding="utf-8").replace("volumes: {}", "volumes: {}")
    config.write_text(text, encoding="utf-8")
    assert main(["validate", str(config)]) == 0
    assert "PASSED" in capsys.readouterr().out


@pytest.mark.parametrize("declared", ["UTINYINT", "BOOLEAN"])
def test_a_not_null_column_of_such_a_type_no_longer_needs_a_generator(declared):
    schema = parse_ddl(f"CREATE TABLE dbo.T (Id INT NOT NULL PRIMARY KEY, S {declared} NOT NULL);")
    report = build_report(schema)
    assert not [i for i in report.items if "no sensible default" in i.message]


# --- defaults must fit the column; a status limited to 0-4 or 9 ----------------------------------


def _generate(tmp_path, ddl, columns_yaml=""):
    from synthgen.config import load_config
    from synthgen.engine import generate_dataset

    (tmp_path / "s.sql").write_text(ddl, encoding="utf-8")
    config = tmp_path / "c.yaml"
    assert main(["init", "--ddl", str(tmp_path / "s.sql"), "--out", str(config)]) == 0
    if columns_yaml:
        text = config.read_text(encoding="utf-8").replace(
            "edge_cases:", f"tables:\n  Message:\n    columns:\n{columns_yaml}\n\nedge_cases:")
        config.write_text(text, encoding="utf-8")
    return generate_dataset(load_config(config)).tables["Message"].rows


def test_default_values_fit_small_integer_and_decimal_columns(tmp_path):
    rows = _generate(tmp_path, "CREATE TABLE dbo.Message (MessageId INT NOT NULL PRIMARY KEY, "
                     "Tiny TINYINT NOT NULL, Small SMALLINT NOT NULL, "
                     "Money5 DECIMAL(5,2) NOT NULL, Digit DECIMAL(2,0) NOT NULL);")
    assert all(0 <= r["Tiny"] <= 255 and r["Money5"] < 1000 and r["Digit"] < 100 for r in rows)


def test_a_status_limited_to_0_to_4_or_9_as_a_list(tmp_path):
    rows = _generate(tmp_path, DDL,
                     "      Status: {generator: choice, values: [0, 1, 2, 3, 4, 9]}\n"
                     "      Priority: {generator: int_range, min: 0, max: 100}\n"
                     "      Retries: {generator: int_range, min: 0, max: 5}")
    assert {r["Status"] for r in rows} <= {0, 1, 2, 3, 4, 9}
    assert len({r["Status"] for r in rows}) > 1


def test_weights_typed_in_the_settings_form_give_numbers_not_text(tmp_path):
    # the form stores a weight map's keys as text; a number column must still get numbers
    rows = _generate(tmp_path, DDL,
                     '      Status: {generator: choice, values: {"0": 0.4, "1": 0.2, '
                     '"2": 0.15, "3": 0.1, "4": 0.1, "9": 0.05}}\n'
                     "      Priority: {generator: int_range, min: 0, max: 100}\n"
                     "      Retries: {generator: int_range, min: 0, max: 5}")
    values = {r["Status"] for r in rows}
    assert values <= {0, 1, 2, 3, 4, 9} and all(isinstance(v, int) for v in values)


def test_a_non_numeric_choice_for_a_number_column_is_a_clear_error(tmp_path):
    from synthgen.engine import GenerationError

    with pytest.raises(GenerationError, match="is not a number"):
        _generate(tmp_path, DDL, "      Status: {generator: choice, values: [low, high]}")
