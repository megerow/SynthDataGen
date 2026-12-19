"""Every YAML snippet in the authoring guide must be accepted by the real config schema."""

import re
from pathlib import Path

import jsonschema
import pytest
import yaml

from synthgen.config.schema_build import build_config_schema

GUIDE = Path(__file__).parent.parent / "docs" / "rules-authoring-guide.md"
SCHEMA = build_config_schema()
PROPS = SCHEMA["properties"]
COLUMN = PROPS["tables"]["additionalProperties"]["properties"]["columns"]["additionalProperties"]
RULE = PROPS["rules"]["items"]
DISTRIBUTION = PROPS["distributions"]["additionalProperties"]
ROWS = PROPS["tables"]["additionalProperties"]["properties"]["rows"]


def snippets():
    text = GUIDE.read_text(encoding="utf-8")
    return [(i, block) for i, block in enumerate(re.findall(r"```yaml\n(.*?)```", text, re.S))]


def problems(schema, instance):
    return [e.message for e in jsonschema.Draft202012Validator(schema).iter_errors(instance)]


def test_guide_has_snippets():
    assert len(snippets()) >= 8


@pytest.mark.parametrize(("index", "block"), snippets())
def test_each_snippet_parses_and_matches_the_schema(index, block):
    data = yaml.safe_load(block)
    assert isinstance(data, dict), f"snippet {index} is not a mapping"
    checked = 0
    for table in (data.get("tables") or {}).values():
        if "rows" in table:
            assert problems(ROWS, table["rows"]) == [], (index, table["rows"])
            checked += 1
        for gen in table.get("columns", {}).values():
            assert problems(COLUMN, gen) == [], (index, gen)
            checked += 1
    for rule in data.get("rules") or []:
        assert problems(RULE, rule) == [], (index, rule)
        checked += 1
    for dist in (data.get("distributions") or {}).values():
        assert problems(DISTRIBUTION, dist) == [], (index, dist)
        checked += 1
    if "version" in data:  # a complete config skeleton
        top = {k: v for k, v in data.items() if k in {"version", "seed", "schema", "volumes",
                                                      "default_volume"}}
        assert problems({**SCHEMA, "required": ["version", "seed", "schema", "volumes"]},
                        {"volumes": {}, **top}) == []
        checked += 1
    if "edge_cases" in data:
        assert problems(PROPS["edge_cases"], data["edge_cases"]) == []
        checked += 1
    if "safety" in data:
        assert problems(PROPS["safety"], data["safety"]) == []
        checked += 1
    assert checked, f"snippet {index} contained nothing the test could check"
