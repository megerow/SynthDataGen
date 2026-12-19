"""Adding or removing a declared link keeps the child column's setting in step with it."""

import io

import pytest
from fastapi.testclient import TestClient

from synthgen.config import check_config
from synthgen.schema import parse_ddl
from synthgen.ui.app import create_app
from synthgen.ui.links import LinkError, add_link_ops, remove_link_ops

TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"
DDL = """
CREATE TABLE company (
    company_id INT NOT NULL PRIMARY KEY,
    parent_id INT NULL,
    name VARCHAR(40) NOT NULL);
CREATE TABLE company_contact (
    contact_id INT NOT NULL PRIMARY KEY, company_id INT NOT NULL, label VARCHAR(40) NOT NULL);
CREATE TABLE office (
    firm_id INT NOT NULL, office_id INT NOT NULL, label VARCHAR(40) NOT NULL,
    PRIMARY KEY (firm_id, office_id));
CREATE TABLE office_desk (
    desk_id INT NOT NULL PRIMARY KEY, firm_id INT NOT NULL, office_id INT NOT NULL);
CREATE TABLE keyed (
    keyed_id INT NOT NULL PRIMARY KEY, company_id INT NOT NULL,
    FOREIGN KEY (company_id) REFERENCES company (company_id));
"""
LINK = {"table": "company_contact", "columns": ["company_id"],
        "references": {"table": "company", "columns": ["company_id"]}}
FK = {"generator": "foreign_key", "null_rate": 0}


def col_path(table, column):
    """The config path of one column's setting."""
    return ["tables", table, "columns", column]


def column_ops(ops):
    """Only the operations that touch a column setting."""
    return [o for o in ops if o["path"][0] == "tables"]


@pytest.fixture()
def schema():
    """The parsed DDL, with no declared links."""
    return parse_ddl(DDL)


# --- adding a link ----------------------------------------------------------

def test_add_replaces_the_columns_generator_and_reports_what_it_was(schema):
    data = {"tables": {"company_contact": {"columns": {
        "company_id": {"generator": "pattern", "pattern": "C-{n}", "null_rate": 0.15}}}}}
    ops, changes = add_link_ops(data, schema, LINK)
    assert ops[0] == {"op": "set", "path": ["schema", "declared_fks"], "value": [LINK]}
    assert column_ops(ops) == [{"op": "set", "path": col_path("company_contact", "company_id"),
                                "value": FK}]
    assert changes == [{"table": "company_contact", "column": "company_id", "before": "pattern"}]


def test_add_keeps_the_links_already_declared(schema):
    other = {"table": "keyed", "columns": ["keyed_id"],
             "references": {"table": "company", "columns": ["company_id"]}}
    ops, _ = add_link_ops({"schema": {"declared_fks": [other]}}, schema, LINK)
    assert ops[0]["value"] == [other, LINK]


def test_add_to_a_column_with_no_setting_reports_none_before(schema):
    ops, changes = add_link_ops({}, schema, LINK)
    assert column_ops(ops)[0]["value"] == FK
    assert changes == [{"table": "company_contact", "column": "company_id", "before": None}]


def test_add_sets_every_column_of_a_composite_link(schema):
    link = {"table": "office_desk", "columns": ["firm_id", "office_id"],
            "references": {"table": "office", "columns": ["firm_id", "office_id"]}}
    ops, changes = add_link_ops({}, schema, link)
    assert [o["path"][-1] for o in column_ops(ops)] == ["firm_id", "office_id"]
    assert all(o["value"] == FK for o in column_ops(ops))
    assert [c["column"] for c in changes] == ["firm_id", "office_id"]


def test_add_leaves_a_column_that_is_already_foreign_key(schema):
    data = {"tables": {"company_contact": {"columns": {
        "company_id": {"generator": "foreign_key", "distribution": "zipf"}}}}}
    ops, changes = add_link_ops(data, schema, LINK)
    assert column_ops(ops) == [] and changes == []


def test_add_to_a_self_link_keeps_the_default_null_rate(schema):
    link = {"table": "company", "columns": ["parent_id"],
            "references": {"table": "company", "columns": ["company_id"]}}
    data = {"tables": {"company": {"columns": {
        "parent_id": {"generator": "int_range", "min": 1, "max": 9, "null_rate": 0.2}}}}}
    ops, changes = add_link_ops(data, schema, link)
    assert column_ops(ops)[0]["value"] == {"generator": "foreign_key"}
    assert changes[0]["before"] == "int_range"


def test_add_uses_the_existing_spelling_of_the_column_key(schema):
    data = {"tables": {"company_contact": {"columns": {"Company_ID": {"generator": "pattern"}}}}}
    ops, _ = add_link_ops(data, schema, LINK)
    assert column_ops(ops)[0]["path"] == col_path("company_contact", "Company_ID")


def test_add_fills_in_sections_that_are_present_but_empty(schema):
    ops, _ = add_link_ops({"tables": None}, schema, LINK)
    assert ops[1] == {"op": "set", "path": ["tables"], "value": {}}


@pytest.mark.parametrize("link", [
    {**LINK, "table": "nope"},
    {**LINK, "columns": ["nope"]},
    {**LINK, "references": {"table": "nope", "columns": ["company_id"]}},
])
def test_add_refuses_a_link_that_names_something_missing(schema, link):
    with pytest.raises(LinkError):
        add_link_ops({}, schema, link)


# --- removing a link --------------------------------------------------------

def test_remove_deletes_the_column_setting_and_the_link(schema):
    data = {"schema": {"declared_fks": [LINK]},
            "tables": {"company_contact": {"columns": {"company_id": FK}}}}
    ops = remove_link_ops(data, schema, 0)
    assert ops == [{"op": "delete", "path": ["schema", "declared_fks"]},
                   {"op": "delete", "path": col_path("company_contact", "company_id")}]


def test_remove_keeps_the_other_declared_links(schema):
    other = {"table": "office_desk", "columns": ["firm_id"],
             "references": {"table": "office", "columns": ["firm_id"]}}
    ops = remove_link_ops({"schema": {"declared_fks": [LINK, other]}}, schema, 0)
    assert ops == [{"op": "set", "path": ["schema", "declared_fks"], "value": [other]}]


def test_remove_leaves_a_column_set_by_hand_to_something_else(schema):
    data = {"schema": {"declared_fks": [LINK]},
            "tables": {"company_contact": {"columns": {"company_id": {"generator": "pattern"}}}}}
    assert column_ops(remove_link_ops(data, schema, 0)) == []


def test_remove_leaves_a_column_another_key_still_covers(schema):
    link = {"table": "keyed", "columns": ["company_id"],        # the DDL also links this column
            "references": {"table": "company", "columns": ["company_id"]}}
    data = {"schema": {"declared_fks": [link]},
            "tables": {"keyed": {"columns": {"company_id": FK}}}}
    assert column_ops(remove_link_ops(data, schema, 0)) == []


def test_remove_refuses_a_position_that_does_not_exist(schema):
    with pytest.raises(LinkError):
        remove_link_ops({"schema": {"declared_fks": [LINK]}}, schema, 3)


# --- through the API --------------------------------------------------------

@pytest.fixture()
def client(tmp_path):
    """A test client with a project made from the keyless DDL."""
    app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user="alice")
    with TestClient(app, base_url=HOST) as c:
        c.headers.update({"X-Synthgen-Token": TOKEN})
        c.post("/api/projects", data={"name": "Keyless", "description": "d"},
               files={"ddl": ("schema.sql", io.BytesIO(DDL.encode()), "text/plain")})
        yield c


URL = "/api/projects/Keyless/config/config.yaml"


def test_a_link_added_over_a_starter_column_gives_a_valid_draft(client):
    # the starter config fills an id column with a pattern counter and 15% nulls
    client.post(f"{URL}/edit", json={"ops": [{"op": "set", "value": {
        "generator": "pattern", "pattern": "C-{n:04d}", "null_rate": 0.15},
        "path": col_path("company_contact", "company_id")}]})
    before = client.get(URL).json()["data"]["tables"]["company_contact"]["columns"]["company_id"]
    assert before["generator"] == "pattern"

    reply = client.post(f"{URL}/links", json={"entry": LINK})
    assert reply.status_code == 200
    body = reply.json()
    assert body["errors"] == []
    assert body["changes"] == [{"table": "company_contact", "column": "company_id",
                                "before": "pattern"}]
    column = body["data"]["tables"]["company_contact"]["columns"]["company_id"]
    assert column == FK
    assert body["data"]["schema"]["declared_fks"] == [LINK]
    assert body["has_draft"] is True


def test_the_draft_made_by_adding_a_link_generates_with_matching_ids(client, tmp_path):
    from synthgen.config import load_config
    from synthgen.engine import generate_dataset
    body = client.post(f"{URL}/links", json={"entry": LINK}).json()
    project = tmp_path / "workspace" / "Keyless"
    config = project / ".draft-check.yaml"
    config.write_text(body["text"], encoding="utf-8")
    assert check_config(config)[1] == []
    data = generate_dataset(load_config(config))
    parents = {row["company_id"] for row in data.tables["company"].rows}
    children = {row["company_id"] for row in data.tables["company_contact"].rows}
    assert children and children <= parents


def test_removing_the_link_leaves_a_valid_draft_without_the_column_setting(client):
    client.post(f"{URL}/links", json={"entry": LINK})
    reply = client.post(f"{URL}/links/remove", json={"index": 0})
    assert reply.status_code == 200
    body = reply.json()
    assert body["errors"] == []
    assert "schema" not in body["data"] or "declared_fks" not in body["data"]["schema"]
    columns = body["data"].get("tables", {}).get("company_contact", {}).get("columns", {})
    assert "company_id" not in columns


def test_a_link_with_a_missing_table_is_refused_and_changes_nothing(client):
    reply = client.post(f"{URL}/links", json={"entry": {**LINK, "table": "nope"}})
    assert reply.status_code == 400
    assert client.get(URL).json()["has_draft"] is False


def test_an_incomplete_link_is_refused(client):
    reply = client.post(f"{URL}/links", json={"entry": {"table": "company_contact"}})
    assert reply.status_code == 400


def test_removing_a_position_that_does_not_exist_is_refused(client):
    assert client.post(f"{URL}/links/remove", json={"index": 0}).status_code == 400
