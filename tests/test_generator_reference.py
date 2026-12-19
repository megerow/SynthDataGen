"""The reference text for each generator: complete, valid, runnable if it can be, placeholders."""

import re

import jsonschema
import pytest

from synthgen.config import check_config, load_config
from synthgen.config.generator_reference import REFERENCE
from synthgen.config.generators import GENERATORS
from synthgen.config.schema_build import build_config_schema
from synthgen.engine import generate_dataset
from synthgen.safety import load_safety
from synthgen.validators import run_validators

COLUMN = build_config_schema()["properties"]["tables"]["additionalProperties"]["properties"][
    "columns"]["additionalProperties"]

# Generators that cannot work on their own: they read child rows, a parent row, a source date or
# sample files. Their examples are checked against the config schema; the rest are also run.
# Adding a `needs` to a generator means adding it here on purpose.
NEEDS_CONTEXT = {
    "date_offset": "a source date column",
    "aggregate": "a child table",
    "foreign_key": "a foreign key and a distribution",
    "sample_file": "a file-name column and sample files",
}
SQL = {"text": "NVARCHAR(200)", "integer": "INT", "decimal": "DECIMAL(12,2)", "float": "FLOAT",
       "date": "DATE", "datetime": "DATETIME2", "bool": "BIT", "guid": "UNIQUEIDENTIFIER",
       "binary": "VARBINARY(MAX)"}
PREFERENCE = ["text", "integer", "decimal", "float", "date", "datetime", "bool", "guid", "binary"]


def test_every_generator_has_a_reference_entry_and_no_entry_is_left_over():
    assert set(REFERENCE) == set(GENERATORS)
    for name, spec in GENERATORS.items():
        assert spec.description.strip(), name
        assert spec.use_for.strip().endswith("."), f"{name}: a note in a sentence"
        assert spec.example and spec.example["generator"] == name, name


def test_the_generators_that_need_something_else_are_exactly_the_listed_ones():
    assert {n for n, s in GENERATORS.items() if s.needs} == set(NEEDS_CONTEXT)


@pytest.mark.parametrize("name", sorted(GENERATORS))
def test_the_example_is_a_valid_column_setting(name):
    errors = [e.message for e in jsonschema.Draft202012Validator(COLUMN).iter_errors(
        GENERATORS[name].example)]
    assert errors == [], errors


@pytest.mark.parametrize("name", sorted(GENERATORS))
def test_every_setting_the_example_uses_exists(name):
    spec = GENERATORS[name]
    known = {p.name for p in spec.params} | {"generator", "null_rate", "via"}
    assert set(spec.example) <= known, set(spec.example) - known


@pytest.mark.parametrize("name", sorted(set(GENERATORS) - set(NEEDS_CONTEXT)))
def test_a_self_contained_example_generates_data_that_passes_the_checks(name, tmp_path):
    column_type = next(c for c in PREFERENCE if c in GENERATORS[name].categories)
    run_example(name, column_type, tmp_path)


def test_date_offset_works_with_a_source_date_beside_it(tmp_path):
    run_example("date_offset", "date", tmp_path)


def run_example(name, column_type, tmp_path):
    (tmp_path / "schema.sql").write_text(
        "CREATE TABLE t (t_id INT NOT NULL PRIMARY KEY, opened_on DATE NOT NULL, "
        f"c {SQL[column_type]} NOT NULL);", encoding="utf-8")
    import yaml

    config = {"version": 1, "seed": 5, "schema": {"ddl": "schema.sql"}, "volumes": {"t": 5},
              "tables": {"t": {"columns": {
                  "t_id": {"generator": "sequence"},
                  "opened_on": GENERATORS["date_range"].example,
                  "c": GENERATORS[name].example}}}}
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    _, issues = check_config(path)
    assert [i for i in issues if i.severity == "error"] == []
    data = generate_dataset(load_config(path))
    assert len(data.tables["t"].rows) == 5
    errors = [f for f in run_validators(data).findings if f.severity == "error"]
    assert errors == [], errors


def leaves(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from leaves(v)
    elif isinstance(value, list):
        for v in value:
            yield from leaves(v)
    else:
        yield value


def test_examples_hold_only_placeholders():
    safety = load_safety()
    for name, spec in GENERATORS.items():
        for leaf in (v for v in leaves(spec.example) if isinstance(v, str)):
            assert not re.search(r"@(?!example\.com\b)", leaf), f"{name}: {leaf!r} is an address"
            phone = re.search(r"\d{3}[-. ]\d{3,4}[-. ]\d{4}", leaf)
            assert not phone, f"{name}: {leaf!r} is a phone"
            assert safety.find(leaf) == [], f"{name}: {leaf!r} is on the denylist"


def test_the_catalogue_carries_the_reference_text(tmp_path):
    from fastapi.testclient import TestClient

    from synthgen.ui.app import create_app

    app = create_app(tmp_path / "ws", port=8765, token="t", user="u")
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        found = client.get("/api/catalogue").json()["generators"]
    assert set(found) == set(GENERATORS)
    entry = found["date_offset"]
    assert entry["example"]["from"] == "opened_on" and entry["use_for"] and entry["needs"]
    assert found["phone"]["needs"] == "" and found["phone"]["example"] == {"generator": "phone"}


# --- the guide ---------------------------------------------------------------------------------


def load_build_script():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parent.parent / "scripts" / "build_generator_reference.py"
    spec = importlib.util.spec_from_file_location("build_generator_reference", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_guides_generator_section_is_what_the_code_produces():
    build = load_build_script()
    assert build.main(["--check"]) == 0, "run: python scripts/build_generator_reference.py"


def test_the_guide_has_an_entry_for_every_generator_with_its_example():
    from synthgen.assist.corpus import load_sections

    entries = {s.title.strip("`"): s for s in load_sections() if s.level == 5}
    assert set(entries) == set(GENERATORS)
    for name, section in entries.items():
        assert "**Use it for:**" in section.text and "**Settings:**" in section.text
        assert f"generator: {name}" in section.text
        assert section.route == {"tab": "settings", "section": "columns"}
        assert "Generators" in section.path


def test_generators_that_need_something_say_so_in_the_guide():
    from synthgen.assist.corpus import load_sections

    entries = {s.title.strip("`"): s for s in load_sections() if s.level == 5}
    assert all(("**Needs:**" in entries[n].text) == bool(GENERATORS[n].needs) for n in GENERATORS)


@pytest.mark.parametrize("name", sorted(GENERATORS))
def test_searching_for_a_generators_name_finds_its_own_entry_first(name):
    from synthgen.assist.search import search

    assert search(name, 1)[0].section.title.strip("`") == name


@pytest.mark.parametrize("question, name", [
    ("how do I make a date that comes after another date", "date_offset"),
    ("random date between two dates", "date_range"),
    ("an identifier with a prefix and a counter", "pattern"),
    ("fake email address", "email"),
    ("total of the child rows", "aggregate"),
    ("pick from a list of values", "choice"),
    ("a GUID column", "uuid"),
    ("file names with an extension", "filename"),
    ("true or false column", "boolean"),
])
def test_a_plain_question_finds_the_right_generator_in_the_top_three(question, name):
    from synthgen.assist.search import search

    assert name in [h.section.title.strip("`") for h in search(question, 3)], question
