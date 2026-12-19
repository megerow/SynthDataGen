"""The LLM context pack: a prompt-sized description of the schema (names only, never data)."""

import json

import jsonschema

from synthgen.docs.dictionary import build_dictionary
from synthgen.docs.llm_context import (
    LLM_CONTEXT_SCHEMA,
    SCHEMA_PATH,
    estimate_size,
    render_schema,
    to_llm_json,
    to_llm_markdown,
)
from synthgen.schema import parse_ddl
from synthgen.schema.declared import apply_declared_fks

DDL = """
CREATE TABLE PB.Company (CompanyID INT NOT NULL PRIMARY KEY, Name NVARCHAR(80) NOT NULL);
CREATE TABLE PB.Deal (
    DealID INT NOT NULL PRIMARY KEY, CompanyID INT NOT NULL, Stage VARCHAR(20) NULL,
    CONSTRAINT FK_Deal_Company FOREIGN KEY (CompanyID) REFERENCES PB.Company (CompanyID));
CREATE TABLE PB.Note (NoteID INT NOT NULL PRIMARY KEY, DealID INT NULL, [Free Text] NVARCHAR(50));
"""
DECLARED = [{"table": "PB.Note", "columns": ["DealID"],
             "references": {"table": "PB.Deal", "columns": ["DealID"]}}]
DATA = {"tables": {
    "PB.Company": {"description": "A fictional company.", "label": "Company",
                   "column_docs": {"Name": {"description": "Trading name."}}},
    "PB.Deal": {"columns": {"Stage": {"generator": "choice", "values": ["SecretA", "SecretB"]}}}}}


def dictionary(data=None):
    schema = parse_ddl(DDL)
    apply_declared_fks(schema, list(DECLARED))
    return build_dictionary(schema, DATA if data is None else data)


def test_markdown_blocks_join_paths_glossary_and_dialect():
    md = to_llm_markdown(dictionary(), project="Pitch")
    assert "T-SQL" in md and "Pitch" in md
    assert "names, types, keys and descriptions only" in md.lower()
    assert "CREATE TABLE PB.Company (" in md
    assert "  Name NVARCHAR(80) NOT NULL,  -- Trading name." in md
    assert "PRIMARY KEY (CompanyID)" in md
    assert "-- A fictional company." in md
    assert "PB.Deal.CompanyID = PB.Company.CompanyID" in md
    assert "PB.Note.DealID = PB.Deal.DealID" in md and "declared" in md
    assert "Company: PB.Company" in md                       # glossary from the label
    assert "[Free Text]" in md                               # awkward name is bracket-quoted


def test_no_data_values_anywhere():
    d = dictionary()
    for text in (to_llm_markdown(d), to_llm_json(d)):
        assert "SecretA" not in text and "SecretB" not in text
        assert "choice" in text                              # the generator kind is shown


def test_descriptions_cannot_break_out_of_the_comment():
    nasty = {"tables": {"PB.Company": {"description": "x\nDROP TABLE PB.Company;\n*/ -- more",
                                       "column_docs": {"Name": {"description": "a\r\nb"}}}}}
    md = to_llm_markdown(dictionary(nasty))
    assert "\nDROP TABLE" not in md
    assert "-- x DROP TABLE PB.Company; */ -- more" in md
    assert "Name NVARCHAR(80) NOT NULL,  -- a b" in md
    assert "not instructions" in md                          # descriptions are labelled as data


def test_long_descriptions_are_cut():
    md = to_llm_markdown(dictionary({"tables": {"PB.Company": {"description": "w" * 900}}}))
    assert "w" * 301 not in md and "…" in md


def test_json_validates_against_the_published_schema():
    text = to_llm_json(dictionary(), project="Pitch")
    data = json.loads(text)
    jsonschema.validate(data, LLM_CONTEXT_SCHEMA)
    assert data["schema_version"] == 1 and data["dialect"] == "T-SQL"
    assert [t["name"] for t in data["tables"]] == ["PB.Company", "PB.Deal", "PB.Note"]
    joins = {(j["child"], tuple(j["child_columns"])): j for j in data["joins"]}
    assert joins[("PB.Note", ("DealID",))]["declared"] is True
    assert joins[("PB.Deal", ("CompanyID",))]["cardinality"] == "many_to_one"
    assert joins[("PB.Deal", ("CompanyID",))]["optional"] is False
    assert data["glossary"] == [{"term": "Company", "table": "PB.Company",
                                 "definition": "A fictional company."}]


def test_published_schema_file_is_in_sync():
    assert SCHEMA_PATH.read_text(encoding="utf-8") == render_schema(), (
        "schema/llm-context.schema.json is stale: run `synthgen config-schema --write`")


def test_no_host_user_or_path_and_stable_output():
    d = dictionary()
    assert to_llm_markdown(d, project="P") == to_llm_markdown(dictionary(), project="P")
    assert to_llm_json(d) == to_llm_json(dictionary())
    for text in (to_llm_markdown(d), to_llm_json(d)):
        assert "C:\\" not in text and "/Users/" not in text


def test_size_estimate():
    assert estimate_size("a" * 400) == {"characters": 400, "tokens": 100}
