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
    assert "names, types, keys, the values its ddl allows and descriptions only" in md.lower()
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
    for text in (to_llm_markdown(d), to_llm_json(d),
                 to_llm_markdown(d, include_generation=True),
                 to_llm_json(d, include_generation=True)):
        assert "SecretA" not in text and "SecretB" not in text


def test_generation_is_left_out_unless_asked_for():
    d = dictionary()
    assert "generated as" not in to_llm_markdown(d)
    assert "generated as choice" in to_llm_markdown(d, include_generation=True)
    plain = json.loads(to_llm_json(d))
    assert all("generator" not in c for t in plain["tables"] for c in t["columns"])
    full = json.loads(to_llm_json(d, include_generation=True))
    jsonschema.validate(full, LLM_CONTEXT_SCHEMA)
    stage = next(c for t in full["tables"] for c in t["columns"] if c["name"] == "Stage")
    assert stage["generator"] == "choice"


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
    assert data["schema_version"] == 2 and data["dialect"] == "T-SQL"
    assert [t["name"] for t in data["tables"]] == ["PB.Company", "PB.Deal", "PB.Note"]
    joins = {(j["child"], tuple(j["child_columns"])): j for j in data["joins"]}
    assert joins[("PB.Note", ("DealID",))]["declared"] is True
    assert joins[("PB.Deal", ("CompanyID",))]["cardinality"] == "many_to_one"
    assert joins[("PB.Deal", ("CompanyID",))]["optional"] is False
    assert data["glossary"] == [{"term": "Company", "table": "PB.Company", "column": "",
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


# --- version 2 -----------------------------------------------------------------------------------

FACTS_DDL = """
CREATE TABLE dbo.clients (
    client_id INT NOT NULL PRIMARY KEY, client_number VARCHAR(12) NOT NULL UNIQUE,
    status VARCHAR(20) NOT NULL CHECK (status IN ('active', 'inactive', 'archived')),
    opened_on DATE NOT NULL, closed_on DATE NULL,
    CONSTRAINT ck_dates CHECK (closed_on IS NULL OR closed_on >= opened_on));
CREATE TABLE dbo.matters (matter_id INT NOT NULL PRIMARY KEY, client_id INT NOT NULL,
    CONSTRAINT fk_m_c FOREIGN KEY (client_id) REFERENCES dbo.clients (client_id));
"""
FACTS_DATA = {
    "volumes": {"clients": 200},
    "tables": {"clients": {
        "label": "Client", "description": "A fictional client.", "reviewed": True,
        "columns": {"opened_on": {"generator": "date_range", "start": "2005-01-01",
                                  "end": "2024-12-31"}},
        "column_docs": {"status": {"label": "Client status",
                                   "description": "Where the client relationship stands."}}}}}


def facts(data=FACTS_DATA, adopted=None):
    return build_dictionary(parse_ddl(FACTS_DDL), data, adopted=adopted)


def test_markdown_v2_states_allowed_values_unique_range_rows_and_checks():
    md = to_llm_markdown(facts(), source_id="legal-billing")
    assert "Source ID: legal-billing" in md
    assert "allowed: 'active', 'inactive', 'archived'" in md
    assert "client_number VARCHAR(12) NOT NULL,  -- unique" in md
    assert "range 2005-01-01..2024-12-31" in md
    assert "-- about 200 rows (synthetic volume)" in md
    assert "-- check: closed_on IS NULL OR closed_on >= opened_on" in md
    assert "- Client status: clients.status. Where the client relationship stands." in md


def test_json_v2_fields():
    data = json.loads(to_llm_json(facts(), source_id="legal-billing"))
    jsonschema.validate(data, LLM_CONTEXT_SCHEMA)
    assert data["source_id"] == "legal-billing"
    clients = next(t for t in data["tables"] if t["name"] == "clients")
    assert clients["id"] == "clients" and clients["approx_rows"] == 200
    assert clients["status"] == "reviewed"
    assert clients["origin"] == {"label": "person", "description": "person"}
    assert clients["checks"] == ["closed_on IS NULL OR closed_on >= opened_on"]
    cols = {c["name"]: c for c in clients["columns"]}
    assert cols["status"]["allowed_values"] == ["active", "inactive", "archived"]
    assert cols["status"]["id"] == "clients.status"
    assert cols["client_number"]["unique"] is True
    assert cols["opened_on"]["range"] == {"start": "2005-01-01", "end": "2024-12-31"}
    assert cols["opened_on"]["label"] == "opened on"
    assert cols["opened_on"]["origin"] == {"label": "inferred", "description": "none"}
    matters = next(t for t in data["tables"] if t["name"] == "matters")
    assert matters["status"] == "draft" and matters["approx_rows"] is None
    assert matters["label"] == "matters"
    assert [j["id"] for j in data["joins"]] == ["matters>clients:client_id"]
    assert {"term": "Client status", "table": "clients", "column": "status",
            "definition": "Where the client relationship stands."} in data["glossary"]


def test_a_draft_reviewed_mark_counts_only_once_adopted():
    not_yet = json.loads(to_llm_json(facts(adopted={})))
    assert next(t for t in not_yet["tables"] if t["name"] == "clients")["status"] == "draft"
    adopted = json.loads(to_llm_json(facts(adopted=FACTS_DATA)))
    assert next(t for t in adopted["tables"] if t["name"] == "clients")["status"] == "reviewed"


def test_example_queries_are_in_both_forms():
    from synthgen.docs.examples import check

    ex = check("active_clients", "-- question: Which clients are active?\n-- note: Live only.\n"
               "SELECT client_id FROM dbo.clients WHERE status = 'active'", parse_ddl(FACTS_DDL))
    md = to_llm_markdown(facts(), examples=[ex])
    assert "## Example queries" in md and "### Which clients are active?" in md
    assert "Note: Live only." in md
    assert "```sql\n-- dialect: T-SQL\nSELECT client_id FROM dbo.clients" in md
    data = json.loads(to_llm_json(facts(), examples=[ex]))
    jsonschema.validate(data, LLM_CONTEXT_SCHEMA)
    assert data["examples"] == [{
        "id": "active_clients", "name": "active_clients", "question": "Which clients are active?",
        "sql": "SELECT client_id FROM dbo.clients WHERE status = 'active'", "dialect": "tsql",
        "note": "Live only.", "tables": ["clients"]}]
    assert json.loads(to_llm_json(facts()))["examples"] == []


def test_backticks_in_sql_cannot_close_the_fence():
    from synthgen.docs.examples import check

    ex = check("q", "-- question: Q?\nSELECT '```' AS x FROM clients", parse_ddl(FACTS_DDL))
    md = to_llm_markdown(facts(), examples=[ex])
    assert "````sql\n" in md and "\n````\n" in md
