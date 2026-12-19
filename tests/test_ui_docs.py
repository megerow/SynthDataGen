"""The Documentation endpoints: drafts are used, files are safe, descriptions are leak-checked."""

import csv
import io
import json
import zipfile

import openpyxl
import pytest
from fastapi.testclient import TestClient

from synthgen.ui.app import create_app
from synthgen.workspace import Workspace

TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"
DDL = """
CREATE TABLE PB.Company (CompanyID INT NOT NULL PRIMARY KEY, [VC Name] NVARCHAR(40) NULL);
CREATE TABLE PB.Deal (DealID INT NOT NULL PRIMARY KEY, CompanyID INT NOT NULL, Note NVARCHAR(20));
CREATE TABLE HR.Person (PersonID INT NOT NULL PRIMARY KEY);
"""
LINK = {"table": "PB.Deal", "columns": ["CompanyID"],
        "references": {"table": "PB.Company", "columns": ["CompanyID"]}}
BASE = "/api/projects/Pb"


def make_client(tmp_path, user):
    app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user=user)
    return TestClient(app, base_url=HOST, headers={"X-Synthgen-Token": TOKEN})


@pytest.fixture()
def client(tmp_path):
    with make_client(tmp_path, "alice") as c:
        c.post("/api/projects", data={"name": "Pb", "description": "d"},
               files={"ddl": ("schema.sql", io.BytesIO(DDL.encode()), "text/plain")})
        yield c


def edit(client, ops):
    return client.post(f"{BASE}/config/config.yaml/edit", json={"ops": ops})


def describe(client, text="A fictional company."):
    reply = edit(client, [
        {"op": "set", "path": ["schema", "declared_fks"], "value": [LINK]},
        {"op": "set", "path": ["tables", "PB.Company", "description"], "value": text},
        {"op": "set", "path": ["tables", "PB.Company", "column_docs", "VC Name"],
         "value": {"description": "Venture firm name."}}])
    assert reply.status_code == 200, reply.text


def docs(client, query=""):
    return client.get(f"{BASE}/docs?config=config.yaml{query}")


def test_overview_uses_the_draft(client):
    describe(client)
    body = docs(client).json()
    company = next(t for t in body["dictionary"]["tables"] if t["name"] == "PB.Company")
    assert company["description"] == "A fictional company."
    assert next(c for c in company["columns"] if c["name"] == "VC Name")["description"] \
        == "Venture firm name."
    assert [k["child"] for k in body["dictionary"]["links"]] == ["PB.Deal"]
    assert body["coverage"] == {"tables": 3, "tables_described": 1, "columns": 6,
                                "columns_described": 1}
    assert "owl:Class" in body["ontology"] and body["pack_size"]["characters"] > 0
    assert body["schemas"] == ["HR", "PB"] and body["erd"].startswith("erDiagram")


def test_another_users_draft_and_descriptions_are_not_used(client, tmp_path):
    describe(client)
    with make_client(tmp_path, "bob") as other:
        body = other.get(f"{BASE}/docs?config=config.yaml").json()
        assert body["coverage"]["tables_described"] == 0
        assert body["dictionary"]["links"] == []
        got = other.get(f"{BASE}/docs/download?config=config.yaml&format=csv")
        assert "Venture firm" not in got.text


def test_scope_filters_apply(client):
    body = docs(client, "&schema=PB").json()
    assert body["tables"] == ["PB.Company", "PB.Deal"]
    assert [t["name"] for t in body["dictionary"]["tables"]] == ["PB.Company", "PB.Deal"]


@pytest.mark.parametrize("query, words", [("&around=PB.Nope", "no table"),
                                          ("&schema=XX", "no schema")])
def test_bad_scope_is_a_clear_400(client, query, words):
    reply = docs(client, query)
    assert reply.status_code == 400 and words in reply.json()["error"]


def test_unknown_project_or_config_is_a_404(client):
    assert client.get("/api/projects/Missing/docs?config=config.yaml").status_code == 404
    assert client.get(f"{BASE}/docs?config=nope.yaml").status_code == 404


@pytest.mark.parametrize("fmt, name, kind", [
    ("md", "pb-data-model.md", "text/markdown"), ("csv", "pb-data-dictionary.csv", "text/csv"),
    ("xlsx", "pb-data-dictionary.xlsx", "spreadsheetml"),
    ("html", "pb-data-model.html", "text/html"), ("ttl", "pb-ontology-draft.ttl", "text/turtle"),
    ("llm-md", "pb-schema-context.md", "text/markdown"),
    ("llm-json", "pb-schema-context.json", "application/json")])
def test_every_format_downloads_as_an_attachment(client, fmt, name, kind):
    describe(client)
    reply = client.get(f"{BASE}/docs/download?config=config.yaml&format={fmt}")
    assert reply.status_code == 200
    assert reply.headers["content-disposition"] == f'attachment; filename="{name}"'
    assert kind in reply.headers["content-type"]
    assert reply.content


def test_downloaded_content_matches_the_draft(client):
    describe(client)
    rows = list(csv.reader(io.StringIO(
        client.get(f"{BASE}/docs/download?config=config.yaml&format=csv").text)))
    assert any("Venture firm name." in r for r in rows)
    book = openpyxl.load_workbook(io.BytesIO(
        client.get(f"{BASE}/docs/download?config=config.yaml&format=xlsx").content))
    assert book.sheetnames == ["Columns", "Tables", "Links"]
    pack = json.loads(client.get(f"{BASE}/docs/download?config=config.yaml&format=llm-json").text)
    assert pack["joins"][0]["declared"] is True
    md = client.get(f"{BASE}/docs/download?config=config.yaml&format=md").text
    assert "```mermaid\nerDiagram" in md


def test_unknown_format_is_a_400(client):
    reply = client.get(f"{BASE}/docs/download?config=config.yaml&format=pdf")
    assert reply.status_code == 400 and "format must be" in reply.json()["error"]


def test_html_post_embeds_the_diagram_and_needs_the_token(client):
    svg = '<svg xmlns="http://www.w3.org/2000/svg"><rect/></svg>'
    reply = client.post(f"{BASE}/docs/html", json={"config": "config.yaml", "svg": svg})
    assert reply.status_code == 200 and "data:image/svg+xml;base64," in reply.text
    assert reply.headers["content-disposition"].startswith("attachment")
    bare = TestClient(client.app, base_url=HOST)
    assert bare.post(f"{BASE}/docs/html", json={"config": "config.yaml"}).status_code == 403


def test_print_variant_links_a_stylesheet_and_is_shown_not_saved(client):
    href = f"{HOST}/static/docs-print.css"
    reply = client.post(f"{BASE}/docs/html", json={"config": "config.yaml", "css_href": href})
    assert reply.status_code == 200 and f'href="{href}"' in reply.text
    assert "<style>" not in reply.text and "content-disposition" not in reply.headers


@pytest.mark.parametrize("href", ["https://evil.example/x.css", "javascript:alert(1)",
                                  f'{HOST}/static/docs-print.css"><script>'])
def test_stylesheet_address_is_restricted(client, href):
    reply = client.post(f"{BASE}/docs/html", json={"config": "config.yaml", "css_href": href})
    assert reply.status_code == 400


def test_oversized_diagram_is_refused(client):
    reply = client.post(f"{BASE}/docs/html", json={"config": "config.yaml",
                                                   "svg": "x" * (4 * 1024 * 1024 + 1)})
    assert reply.status_code == 400


def test_descriptions_that_look_real_are_refused_on_save_and_nothing_is_saved(client):
    reply = edit(client, [{"op": "set", "path": ["tables", "PB.Company", "description"],
                           "value": "Contact jane.roe@realfirm.com for details"}])
    assert reply.status_code == 400
    assert "description of table PB.Company" in reply.json()["error"]
    assert "jane.roe" not in reply.json()["error"] and "realfirm" not in reply.json()["error"]
    assert docs(client).json()["coverage"]["tables_described"] == 0


def test_column_description_leak_names_the_place_only(client):
    reply = edit(client, [{"op": "set",
                           "path": ["tables", "PB.Company", "column_docs", "VC Name"],
                           "value": {"label": "555-867-5309"}}])
    assert reply.status_code == 400
    assert "label of column PB.Company.VC Name" in reply.json()["error"]


def test_a_hand_edited_leak_is_still_blocked_at_download(client, tmp_path):
    project = Workspace(tmp_path / "workspace").project("Pb")
    text = project.read_config_text("alice", "config.yaml")
    text += "tables:\n  PB.Company:\n    description: 123-45-6789\n"
    project.save_draft("alice", "config.yaml", text)      # skips the checked edit route
    reply = client.get(f"{BASE}/docs/download?config=config.yaml&format=csv")
    assert reply.status_code == 400 and "description of table PB.Company" in reply.json()["error"]
    assert "123-45" not in reply.json()["error"]


def test_the_documentation_page_has_the_column_dialog_and_roomy_table_fields(tmp_path):
    with make_client(tmp_path, "alice") as client:
        script = client.get("/static/docs.js").text
        css = client.get("/static/app.css").text
    for needle in ("h('dialog'", "showModal()", "docs-col-desc", "'Previous'", "'Next'",
                   "Table label", "h('textarea'", "TEXT_MAX = 2000", "LABEL_MAX = 120"):
        assert needle in script, needle
    assert ".docs-dialog::backdrop" in css and ".docs-preview" in css


LEAKY_DDL = """
CREATE TABLE PB.Company (CompanyID INT NOT NULL PRIMARY KEY,
    Contact VARCHAR(60) NULL CHECK (Contact IN ('none', 'jane.roe@realfirm.com')));
"""


@pytest.mark.parametrize("fmt", ["md", "csv", "xlsx", "html", "ttl", "llm-md", "llm-json"])
def test_a_check_value_that_looks_real_blocks_every_format(tmp_path, fmt):
    with make_client(tmp_path, "alice") as c:
        c.post("/api/projects", data={"name": "Pb", "description": "d"},
               files={"ddl": ("schema.sql", io.BytesIO(LEAKY_DDL.encode()), "text/plain")})
        reply = c.get(f"{BASE}/docs/download?config=config.yaml&format={fmt}")
    assert reply.status_code == 400
    assert "allowed values of PB.Company.Contact" in reply.json()["error"]
    assert "jane.roe" not in reply.json()["error"]


def test_check_values_are_in_the_downloaded_dictionary(tmp_path):
    ddl = ("CREATE TABLE PB.Company (CompanyID INT NOT NULL PRIMARY KEY, "
           "Stage VARCHAR(10) NOT NULL CHECK (Stage IN ('seed', 'growth')));")
    with make_client(tmp_path, "alice") as c:
        c.post("/api/projects", data={"name": "Pb", "description": "d"},
               files={"ddl": ("schema.sql", io.BytesIO(ddl.encode()), "text/plain")})
        reply = c.get(f"{BASE}/docs/download?config=config.yaml&format=csv")
    rows = list(csv.DictReader(io.StringIO(reply.content.decode("utf-8-sig"))))
    assert next(r for r in rows if r["Column"] == "Stage")["Allowed values"] == "'seed', 'growth'"


def test_the_pack_names_the_source_and_leaves_generation_out_unless_asked(client):
    reply = client.get(f"{BASE}/docs/download?config=config.yaml&format=llm-json")
    pack = json.loads(reply.content)
    assert pack["schema_version"] == 2 and pack["source_id"] == "pb-project"
    assert all("generator" not in c for t in pack["tables"] for c in t["columns"])
    reply = client.get(f"{BASE}/docs/download?config=config.yaml&format=llm-json&generation=true")
    assert all("generator" in c for t in json.loads(reply.content)["tables"] for c in t["columns"])


def test_a_reviewed_mark_in_a_draft_does_not_count_until_adopted(client):
    assert edit(client, [{"op": "set", "path": ["tables", "PB.Company", "reviewed"],
                          "value": True}]).status_code == 200
    reply = client.get(f"{BASE}/docs/download?config=config.yaml&format=llm-json")
    pack = json.loads(reply.content)
    assert all(t["status"] == "draft" for t in pack["tables"])


def test_a_reviewed_mark_counts_once_the_draft_is_adopted(client, tmp_path):
    assert edit(client, [{"op": "set", "path": ["tables", "PB.Company", "reviewed"],
                          "value": True}]).status_code == 200
    Workspace(tmp_path / "workspace").project("Pb").adopt_draft("alice", "config.yaml")
    reply = client.get(f"{BASE}/docs/download?config=config.yaml&format=llm-json")
    status = {t["name"]: t["status"] for t in json.loads(reply.content)["tables"]}
    assert status["PB.Company"] == "reviewed" and status["PB.Deal"] == "draft"
    turtle = client.get(f"{BASE}/docs/download?config=config.yaml&format=ttl").text
    assert 'sdg:status "reviewed"' in turtle


def test_example_queries_in_the_project_reach_the_pack_in_scope(client, tmp_path):
    folder = Workspace(tmp_path / "workspace").project("Pb").path / "queries"
    folder.mkdir()
    (folder / "deals.sql").write_text(
        "-- question: How many deals does each company have?\n"
        "SELECT c.CompanyID, COUNT(*) FROM PB.Company c JOIN PB.Deal d "
        "ON d.CompanyID = c.CompanyID GROUP BY c.CompanyID\n", encoding="utf-8")
    (folder / "broken.sql").write_text("-- question: Q?\nSELECT * FROM PB.Nowhere\n",
                                       encoding="utf-8")
    pack = json.loads(client.get(f"{BASE}/docs/download?config=config.yaml&format=llm-json")
                      .content)
    assert [e["name"] for e in pack["examples"]] == ["deals"]
    assert pack["examples"][0]["tables"] == ["PB.Company", "PB.Deal"]
    scoped = json.loads(client.get(
        f"{BASE}/docs/download?config=config.yaml&format=llm-json&schema=HR").content)
    assert scoped["examples"] == []


# --- review marks, source ID, the export for MCP, and the new screens -----------------------------

def test_a_review_mark_waits_for_adoption_and_is_listed(client):
    edit(client, [{"op": "set", "path": ["tables", "PB.Company", "reviewed"], "value": True}])
    body = docs(client).json()
    assert body["marked_reviewed"] == ["PB.Company"]
    company = next(t for t in body["dictionary"]["tables"] if t["name"] == "PB.Company")
    assert company["reviewed"] is False                  # only in alice's draft so far
    assert body["source_id"] == "pb-project" and body["examples"] == 0


def test_the_source_id_can_be_set_and_warns_after_an_export(client, tmp_path):
    project = client.get(BASE).json()
    assert project["source_id"] == "pb-project" and project["source_id_set"] is False
    assert project["last_docs_export"] is None
    reply = client.put(f"{BASE}/source-id", json={"source_id": "pitchbook-demo"})
    assert reply.status_code == 200 and reply.json()["warning"] is None
    assert reply.json()["source_id"] == "pitchbook-demo" and reply.json()["source_id_set"]
    assert client.put(f"{BASE}/source-id", json={"source_id": "Bad ID"}).status_code == 400
    zipped = client.get(f"{BASE}/docs/archive?config=config.yaml")
    assert 'filename="pitchbook-demo.sdgdocs.zip"' in zipped.headers["content-disposition"]
    last = client.get(BASE).json()["last_docs_export"]
    assert last["source_id"] == "pitchbook-demo" and last["utc"]
    log = (Workspace(tmp_path / "workspace").project("Pb").path / "docs-exports.log").read_text()
    record = json.loads(log.splitlines()[-1])
    assert set(record) == {"source_id", "config", "entries", "bytes", "manifest_sha256", "by",
                           "utc"}
    moved = client.put(f"{BASE}/source-id", json={"source_id": "pitchbook-two"}).json()
    assert "pitchbook-demo" in moved["warning"] and "new source" in moved["warning"]


def test_a_source_id_another_project_uses_is_refused(client):
    client.post("/api/projects", data={"name": "Other", "description": "d"},
                files={"ddl": ("schema.sql", io.BytesIO(DDL.encode()), "text/plain")})
    client.put("/api/projects/Other/source-id", json={"source_id": "taken-id"})
    reply = client.put(f"{BASE}/source-id", json={"source_id": "taken-id"})
    assert reply.status_code == 400 and "already uses" in reply.json()["error"]


def test_generation_comments_follow_the_option(client):
    edit(client, [{"op": "set", "path": ["tables", "PB.Company", "columns", "VC Name"],
                   "value": {"generator": "company_name"}}])
    plain = client.get(f"{BASE}/docs/download?config=config.yaml&format=llm-md").text
    told = client.get(f"{BASE}/docs/download?config=config.yaml&format=llm-md&generation=true").text
    assert "generated as" not in plain and "generated as company_name" in told
    zipped = zipfile.ZipFile(io.BytesIO(client.get(
        f"{BASE}/docs/archive?config=config.yaml&generation=true").content))
    assert "generated as company_name" in zipped.read("pack/schema-context.md").decode()


def test_the_documentation_page_has_the_new_controls(tmp_path):
    with make_client(tmp_path, "alice") as client:
        docs_js = client.get("/static/docs.js").text
        queries_js = client.get("/static/queries.js").text
        project_js = client.get("/static/project.js").text
    for needle in ("'Mark reviewed'", "'Download for MCP'", "/archive?", "generation",
                   "marked reviewed, not yet adopted", "queriesPanel(ctx"):
        assert needle in docs_js, needle
    for needle in ("'Add an example query'", "'Check'", "'Save'", "docs-q-fictional",
                   "confirm(`Delete", "base_sha256", "method: 'PUT'", "method: 'DELETE'"):
        assert needle in queries_js, needle
    assert "/source-id" in project_js and "Source ID" in project_js
    for script in (docs_js, queries_js, project_js):
        assert "innerHTML" not in script and "eval(" not in script


def test_an_export_for_mcp_leaves_a_snapshot_that_the_hints_compare(client, tmp_path):
    project = Workspace(tmp_path / "workspace").project("Pb")
    assert client.get(f"{BASE}/docs/archive?config=config.yaml").status_code == 200
    snap = json.loads((project.path / "docs-export-ids.json").read_text(encoding="utf-8"))
    assert set(snap["tables"]) == {"pb.company", "pb.deal", "hr.person"}
    assert "description" not in json.dumps(snap)                  # names, IDs and hashes only
    hints = {h["id"] for h in client.get(f"{BASE}/hints?config=config.yaml").json()["hints"]}
    assert "renamed-since-export" not in hints and "descriptions" in hints
    ddl = project.ddl_path.read_text(encoding="utf-8")
    project.ddl_path.write_text(ddl.replace("HR.Person (PersonID", "HR.Staff (PersonID"),
                                encoding="utf-8")
    found = {h["id"]: h for h in client.get(f"{BASE}/hints?config=config.yaml").json()["hints"]}
    assert "HR.Staff looks like HR.Person renamed: set tables.HR.Staff.id to hr.person" in \
        found["renamed-since-export"]["why"]


def test_the_suggest_column_descriptions_button_uses_the_owner_allowed_task(tmp_path):
    with make_client(tmp_path, "alice") as client:
        docs_js = client.get("/static/docs.js").text
        assist_js = client.get("/static/assist.js").text
    assert "'Suggest column descriptions (AI)'" in docs_js and "suggestDescriptions(" in docs_js
    assert "export async function suggestDescriptions" in assist_js
    assert "assistantAllows('ontology_labels')" in assist_js
