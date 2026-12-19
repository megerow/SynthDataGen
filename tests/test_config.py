import textwrap
from pathlib import Path

import pytest

from synthgen.config import ConfigError, check_config, load_config
from synthgen.config.schema_build import SCHEMA_PATH, render

ROOT = Path(__file__).parent.parent
EXAMPLE = ROOT / "examples" / "legal_schema" / "config.yaml"

DDL = """
CREATE TABLE people (
    id INT NOT NULL PRIMARY KEY,
    name NVARCHAR(50) NOT NULL,
    age INT NULL,
    born DATE NULL,
    opened_on DATE NULL,
    closed_on DATE NULL
);
CREATE TABLE pets (
    id INT NOT NULL PRIMARY KEY,
    owner_id INT NOT NULL REFERENCES people (id),
    nickname VARCHAR(20) NULL
);
"""


def write(tmp_path: Path, body: str, ddl: str = DDL) -> Path:
    (tmp_path / "schema.sql").write_text(ddl, encoding="utf-8")
    cfg = tmp_path / "config.yaml"
    cfg.write_text(textwrap.dedent(body), encoding="utf-8")
    return cfg


BASE = """\
version: 1
seed: 1
schema: {ddl: schema.sql}
volumes: {people: 10, pets: 20}
"""


def errors(path: Path):
    config, issues = check_config(path)
    return config, [i for i in issues if i.severity == "error"]


def messages(issues):
    return " | ".join(i.message for i in issues)


def test_example_config_is_valid():
    config, issues = check_config(EXAMPLE)
    assert config is not None
    assert [i for i in issues if i.severity == "error"] == []
    assert config.seed == 20261112
    assert config.volume_for("clients") == 200


def test_published_schema_is_in_sync_with_generators():
    assert SCHEMA_PATH.read_text(encoding="utf-8") == render(), (
        "schema/config.schema.json is stale: run `synthgen config-schema --write`"
    )


def test_minimal_config_loads(tmp_path):
    config = load_config(write(tmp_path, BASE))
    assert config.volumes == {"people": 10, "pets": 20}
    assert set(config.schema.tables) == {"people", "pets"}


def test_unknown_top_level_setting_reports_its_line(tmp_path):
    cfg = write(tmp_path, BASE + "colour: blue\n")
    _, errs = errors(cfg)
    assert len(errs) == 1
    assert "unknown setting 'colour'" in errs[0].message
    assert errs[0].line == 5


def test_missing_required_setting(tmp_path):
    _, errs = errors(write(tmp_path, "version: 1\nseed: 1\nschema: {ddl: schema.sql}\n"))
    assert "'volumes' is required" in messages(errs)


def test_invalid_yaml_reports_line(tmp_path):
    cfg = write(tmp_path, "version: 1\nseed: [1, 2\nvolumes: {}\n")
    config, errs = errors(cfg)
    assert config is None
    assert errs[0].message.startswith("invalid YAML")
    assert errs[0].line is not None


def test_generator_parameter_errors_are_located(tmp_path):
    cfg = write(tmp_path, BASE + textwrap.dedent("""\
        tables:
          people:
            columns:
              age: {generator: int_range, min: 1}
              name: {generator: person_name, bogus: 1}
        """))
    _, errs = errors(cfg)
    text = messages(errs)
    assert "'max' is required" in text
    assert "unknown setting 'bogus'" in text
    assert {e.line for e in errs} == {8, 9}


def test_unknown_generator_name(tmp_path):
    cfg = write(tmp_path, BASE + "tables: {people: {columns: {name: {generator: magic}}}}\n")
    _, errs = errors(cfg)
    assert "magic" in messages(errs)


def test_unknown_table_and_column_in_overlay(tmp_path):
    cfg = write(tmp_path, BASE + textwrap.dedent("""\
        tables:
          ghosts: {columns: {x: {generator: sequence}}}
          people: {columns: {nope: {generator: sequence}}}
        """))
    _, errs = errors(cfg)
    assert "unknown table 'ghosts'" in messages(errs)
    assert "no column 'nope'" in messages(errs)


def test_generator_incompatible_with_column_type(tmp_path):
    cfg = write(tmp_path, BASE + "tables: {people: {columns: {name: {generator: sequence}}}}\n")
    _, errs = errors(cfg)
    assert "cannot fill a NVARCHAR column" in messages(errs)


def test_volume_problems(tmp_path):
    cfg = write(tmp_path, BASE.replace("{people: 10, pets: 20}", "{people: 10, ghosts: 3}"))
    _, errs = errors(cfg)
    text = messages(errs)
    assert "unknown table 'ghosts'" in text
    assert "no volume for table(s): pets" in text


def test_default_volume_covers_unlisted_tables(tmp_path):
    cfg = write(tmp_path, BASE.replace("{people: 10, pets: 20}", "{people: 10}")
                + "default_volume: 5\n")
    config = load_config(cfg)
    assert config.volume_for("pets") == 5


def test_range_and_date_checks(tmp_path):
    cfg = write(tmp_path, BASE + textwrap.dedent("""\
        tables:
          people:
            columns:
              age: {generator: int_range, min: 9, max: 1}
              born: {generator: date_range, start: "2020-01-02", end: "2020-01-01"}
        """))
    _, errs = errors(cfg)
    text = messages(errs)
    assert "min must not exceed max" in text
    assert "start must not be after end" in text


def test_invalid_calendar_date_is_rejected_with_its_line(tmp_path):
    cfg = write(tmp_path, BASE + textwrap.dedent("""        tables:
          people:
            columns:
              born: {generator: date_range, start: "2020-13-01", end: "2020-01-01"}
        """))
    _, errs = errors(cfg)
    assert "is not a 'date'" in messages(errs)
    assert errs[0].line == 8


def test_unknown_distribution_reference(tmp_path):
    cfg = write(tmp_path, BASE + textwrap.dedent("""\
        tables:
          pets:
            columns:
              owner_id: {generator: foreign_key, distribution: missing}
        """))
    _, errs = errors(cfg)
    assert "unknown distribution 'missing'" in messages(errs)


def test_distribution_parameters(tmp_path):
    cfg = write(tmp_path, BASE + textwrap.dedent("""\
        distributions:
          d: {type: lognormal, median: 5, p90: 2}
        """))
    _, errs = errors(cfg)
    assert "p90 must be greater than median" in messages(errs)


def test_text_pool_requires_pool_name(tmp_path):
    cfg = write(tmp_path, BASE + "tables: {pets: {columns: {nickname: {generator: text, "
                                 "mode: pool}}}}\n")
    _, errs = errors(cfg)
    assert "needs a `pool` name" in messages(errs)


def test_rule_checks(tmp_path):
    cfg = write(tmp_path, BASE + textwrap.dedent("""\
        rules:
          - {name: ok, table: people, expression: "closed_on IS NULL OR closed_on >= opened_on"}
          - {name: ok, table: people, expression: "age > 0"}
          - {name: bad_col, table: people, expression: "height > 0"}
          - {name: bad_table, table: ghosts, expression: "x > 0"}
          - {name: bad_sql, table: people, expression: "age >>> ("}
        """))
    _, errs = errors(cfg)
    text = messages(errs)
    assert "duplicate rule name 'ok'" in text
    assert "unknown column(s): height" in text
    assert "unknown table 'ghosts'" in text
    assert "cannot parse expression" in text


def test_cycle_in_schema_requires_break_fk(tmp_path):
    ddl = """
    CREATE TABLE a (id INT NOT NULL PRIMARY KEY, b_id INT NULL,
        CONSTRAINT fk_a_b FOREIGN KEY (b_id) REFERENCES b (id));
    CREATE TABLE b (id INT NOT NULL PRIMARY KEY, a_id INT NULL,
        CONSTRAINT fk_b_a FOREIGN KEY (a_id) REFERENCES a (id));
    """
    body = "version: 1\nseed: 1\nschema: {ddl: schema.sql}\nvolumes: {a: 1, b: 1}\n"
    _, errs = errors(write(tmp_path, body, ddl))
    assert "break_fks" in messages(errs)
    fixed = body.replace("schema: {ddl: schema.sql}",
                         "schema: {ddl: schema.sql, break_fks: [fk_a_b]}")
    assert load_config(write(tmp_path, fixed, ddl)).break_fks == ["fk_a_b"]


def test_missing_ddl_file(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(BASE.replace("schema.sql", "nope.sql"), encoding="utf-8")
    _, errs = errors(cfg)
    assert "DDL file not found" in messages(errs)
    assert errs[0].line == 3


def test_missing_extra_denylist_file(tmp_path):
    cfg = write(tmp_path, BASE + "safety: {extra_denylist_files: [nope.txt]}\n")
    _, errs = errors(cfg)
    assert "denylist file not found" in messages(errs)


def test_edge_case_null_kind_is_a_string_not_yaml_null(tmp_path):
    ok = write(tmp_path, BASE + "edge_cases: {rate: 0.1, kinds: [null_value, unicode]}\n")
    assert load_config(ok).edge_cases["kinds"] == ["null_value", "unicode"]
    bad = write(tmp_path, BASE + "edge_cases: {rate: 0.1, kinds: [null]}\n")
    _, errs = errors(bad)
    assert errs  # bare `null` is YAML None, rejected rather than silently ignored


def test_load_config_raises_with_all_errors(tmp_path):
    cfg = write(tmp_path, BASE + "colour: blue\n")
    with pytest.raises(ConfigError) as exc:
        load_config(cfg)
    assert "config.yaml:5" in str(exc.value)


def test_schema_warnings_surface_as_warnings(tmp_path):
    ddl = DDL + "\nCREATE VIEW v AS SELECT name FROM people;\n"
    config, issues = check_config(write(tmp_path, BASE, ddl))
    assert config is not None
    assert any(i.severity == "warning" and "unsupported statement" in i.message for i in issues)


def test_null_rate_rejected_on_not_null_column(tmp_path):
    cfg = write(tmp_path, BASE + "tables: {people: {columns: {name: {generator: person_name, "
                                 "null_rate: 0.1}}}}\n")
    _, errs = errors(cfg)
    assert "NOT NULL" in messages(errs)
    ok = write(tmp_path, BASE + "tables: {people: {columns: {age: {generator: int_range, min: 1, "
                                "max: 9, null_rate: 0.1}}}}\n")
    assert load_config(ok).tables["people"]["age"]["null_rate"] == 0.1


@pytest.mark.parametrize("pattern", ["fixed", "{oops}", "{n", "X-{x}"])
def test_pattern_without_counter_or_invalid_is_rejected(tmp_path, pattern):
    cfg = write(tmp_path, BASE + f'tables: {{people: {{columns: {{name: {{generator: pattern, '
                                 f'pattern: "{pattern}"}}}}}}}}\n')
    _, errs = errors(cfg)
    assert errs


def test_email_domain_must_be_reserved(tmp_path):
    bad = write(tmp_path, BASE + "tables: {people: {columns: {name: {generator: email, "
                                 "domain: gmail.com}}}}\n")
    _, errs = errors(bad)
    assert "reserved example domain" in messages(errs)


def test_unknown_text_template_is_rejected_with_choices(tmp_path):
    cfg = write(tmp_path, BASE + "tables: {pets: {columns: {nickname: {generator: text, "
                                 "template: nope}}}}\n")
    _, errs = errors(cfg)
    assert "unknown text template 'nope'" in messages(errs)
    ok = write(tmp_path, BASE + "tables: {pets: {columns: {nickname: {generator: text, "
                                "template: conflict_note}}}}\n")
    assert load_config(ok).tables["pets"]["nickname"]["template"] == "conflict_note"


def test_rule_using_unsupported_function_is_rejected(tmp_path):
    cfg = write(tmp_path, BASE + textwrap.dedent("""\
        rules:
          - {name: r, table: people, expression: "DATEDIFF(day, opened_on, closed_on) > 0"}
        """))
    _, errs = errors(cfg)
    assert "cannot be enforced" in messages(errs)


def test_every_unknown_setting_is_reported_not_just_one(tmp_path):
    cfg = write(tmp_path, BASE + "colour: blue\nshape: round\nsafety: {a: 1, b: 2}\n")
    _, errs = errors(cfg)
    text = messages(errs)
    for name in ("colour", "shape", "a", "b"):
        assert f"unknown setting {name!r}" in text
    assert len(errs) == 4


def test_table_and_column_documentation_loads(tmp_path):
    cfg = write(tmp_path, BASE + textwrap.dedent("""\
        tables:
          people:
            description: A fictional person.
            label: Person
            column_docs:
              age: {description: Age in whole years., label: Age}
        """))
    config, errs = errors(cfg)
    assert errs == []
    assert config.table_docs["people"]["description"] == "A fictional person."
    assert config.table_docs["people"]["label"] == "Person"
    assert config.table_docs["people"]["columns"]["age"] == {
        "description": "Age in whole years.", "label": "Age"}
    assert "pets" not in config.table_docs
    assert config.tables.get("people", {}) == {}   # documentation is not a generator


def test_documentation_for_unknown_column_is_an_error(tmp_path):
    cfg = write(tmp_path, BASE + textwrap.dedent("""\
        tables:
          people:
            column_docs:
              nope: {description: x}
        """))
    _, errs = errors(cfg)
    assert "no column 'nope'" in messages(errs)


def test_documentation_text_is_capped_and_typed(tmp_path):
    long_text = "x" * 2001
    cfg = write(tmp_path, BASE + f"tables:\n  people:\n    description: {long_text}\n")
    _, errs = errors(cfg)
    assert errs, "a description over the cap must be rejected"
    cfg = write(tmp_path, BASE + "tables:\n  people:\n    column_docs:\n      age: {note: hi}\n")
    _, errs = errors(cfg)
    assert errs, "unknown keys under column_docs must be rejected"


def test_pinned_ids_load_and_are_checked(tmp_path):
    cfg = write(tmp_path, BASE + textwrap.dedent("""\
        tables:
          people:
            id: person
            column_docs:
              age: {id: age_years}
        """))
    config, errs = errors(cfg)
    assert errs == []
    assert config.table_docs["people"]["id"] == "person"
    assert config.table_docs["people"]["columns"]["age"] == {"id": "age_years"}


def test_pinned_ids_must_fit_the_format_and_be_unique(tmp_path):
    cfg = write(tmp_path, BASE + "tables:\n  people:\n    id: Not An ID\n")
    _, errs = errors(cfg)
    assert errs, "an id that does not fit the format must be rejected"
    cfg = write(tmp_path, BASE + "tables:\n  people: {id: same}\n  pets: {id: same}\n")
    _, errs = errors(cfg)
    assert "pin the same id 'same'" in messages(errs)
    cfg = write(tmp_path, BASE + textwrap.dedent("""\
        tables:
          people:
            column_docs:
              age: {id: dup}
              name: {id: dup}
        """))
    _, errs = errors(cfg)
    assert "pin the same id 'dup'" in messages(errs)
