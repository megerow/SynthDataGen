import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthgen.ui import preview as preview_module
from synthgen.ui.app import create_app

EXAMPLES = Path(__file__).parent.parent / "examples"
TOKEN = "t"
HOST = "http://127.0.0.1:8765"


@pytest.fixture(scope="module")
def workspace(tmp_path_factory):
    """A workspace holding the legal example as a project (its DDL, config, and pools folder)."""
    root = tmp_path_factory.mktemp("ws")
    project = root / "Legal"
    shutil.copytree(EXAMPLES / "legal_schema", project)
    (project / "project.yaml").write_text(
        "name: Legal\nddl: schema.sql\nconfigs: [config.yaml]\n", encoding="utf-8")
    return root


@pytest.fixture()
def client(workspace):
    app = create_app(workspace, token=TOKEN, user="alice")
    with TestClient(app, base_url=HOST) as c:
        c.headers.update({"X-Synthgen-Token": TOKEN})
        yield c


@pytest.fixture()
def preview(client):
    resp = client.post("/api/preview", json={"project": "Legal", "preset": "demo"})
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_building_a_preview_returns_a_summary_and_validation(preview):
    assert preview["validation"]["passed"] is True
    assert set(preview["validation"]["summary"]) == {
        "integrity", "rules", "cross-table", "distribution", "leak", "pools"}
    clients = preview["summary"]["tables"]["clients"]
    assert clients["rows"] == 20 and len(clients["first"]) == 5   # the demo preset scales down


def test_the_summary_can_be_resampled(client, preview):
    a = client.get(f"/api/preview/{preview['id']}/summary?rows=3&sample_seed=1").json()
    b = client.get(f"/api/preview/{preview['id']}/summary?rows=3&sample_seed=2").json()
    assert a["tables"]["clients"]["random"] != b["tables"]["clients"]["random"]
    assert a["tables"]["clients"]["first"] == b["tables"]["clients"]["first"]
    assert len(client.get(f"/api/preview/{preview['id']}/summary?rows=999").json()
               ["tables"]["clients"]["first"]) == 20  # capped at 50 and at the table size


def rows(client, preview, table="clients", **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return client.get(f"/api/preview/{preview['id']}/tables/{table}/rows?{query}").json()


def test_rows_are_paged(client, preview):
    first = rows(client, preview, limit=8)
    assert first["total"] == 20 and len(first["rows"]) == 8 and first["offset"] == 0
    second = rows(client, preview, limit=8, offset=8)
    assert second["rows"][0]["client_id"] == 9
    last = rows(client, preview, limit=8, offset=16)
    assert len(last["rows"]) == 4
    assert len(rows(client, preview, limit=100000)["rows"]) == 20  # page size is capped


def test_rows_can_be_sorted_with_nulls_last(client, preview):
    ascending = rows(client, preview, sort="opened_on")["rows"]
    dates = [r["opened_on"] for r in ascending]
    assert dates == sorted(dates)
    descending = rows(client, preview, sort="closed_on", desc="true", limit=200)["rows"]
    closed = [r["closed_on"] for r in descending]
    present = [c for c in closed if c is not None]
    assert present == sorted(present, reverse=True)
    assert closed[len(present):] == [None] * (len(closed) - len(present))


def test_rows_can_be_searched_across_all_columns(client, preview):
    everything = rows(client, preview, limit=200)["rows"]
    needle = everything[3]["name"].split()[0]
    found = rows(client, preview, q=needle, limit=200)
    assert 1 <= found["total"] <= 20
    assert all(needle.lower() in " ".join(str(v) for v in r.values()).lower()
               for r in found["rows"])
    assert rows(client, preview, q="zzzz-no-such-text")["total"] == 0


def test_bad_table_column_or_preview_ids_are_clean_errors(client, preview):
    assert client.get(f"/api/preview/{preview['id']}/tables/nope/rows").status_code == 404
    assert client.get(f"/api/preview/{preview['id']}/tables/clients/rows?sort=nope"
                      ).status_code == 400
    assert client.get("/api/preview/doesnotexist/summary").status_code == 404


def test_previews_are_dropped_and_the_cache_is_small(client, monkeypatch):
    monkeypatch.setattr(preview_module, "CACHE_SIZE", 2)
    ids = [client.post("/api/preview", json={"project": "Legal", "preset": "demo"}).json()["id"]
           for _ in range(3)]
    assert client.get(f"/api/preview/{ids[0]}/summary").status_code == 404  # evicted
    assert client.get(f"/api/preview/{ids[2]}/summary").status_code == 200
    assert client.delete(f"/api/preview/{ids[2]}").status_code == 200
    assert client.get(f"/api/preview/{ids[2]}/summary").status_code == 404


def test_a_preview_that_is_too_big_is_refused_with_advice(client, monkeypatch):
    monkeypatch.setattr(preview_module, "MAX_PREVIEW_ROWS", 1000)
    resp = client.post("/api/preview", json={"project": "Legal"})
    assert resp.status_code == 400 and "Choose a smaller preset" in resp.json()["error"]


def test_unknown_preset_or_project_are_clean_errors(client):
    assert client.post("/api/preview", json={"project": "Legal", "preset": "nope"}
                       ).status_code == 400
    assert client.post("/api/preview", json={"project": "Nope"}).status_code == 404


def test_a_preview_uses_the_users_draft(workspace):
    app = create_app(workspace, token=TOKEN, user="draftuser")
    with TestClient(app, base_url=HOST) as c:
        c.headers.update({"X-Synthgen-Token": TOKEN})
        c.post("/api/projects/Legal/config/config.yaml/edit",
               json={"ops": [{"op": "set", "path": ["presets", "demo", "volume_scale"],
                              "value": 0.05}]})
        small = c.post("/api/preview", json={"project": "Legal", "preset": "demo"}).json()
        full = c.post("/api/preview", json={"project": "Legal", "preset": "demo",
                                            "use_draft": False}).json()
        c.delete("/api/projects/Legal/config/config.yaml/draft")
    assert small["summary"]["tables"]["clients"]["rows"] == 10
    assert full["summary"]["tables"]["clients"]["rows"] == 20


# --- the rule tester -----------------------------------------------------------------------


def test_a_rule_is_tested_against_the_sample(client, preview):
    result = client.post(f"/api/preview/{preview['id']}/rule-test", json={
        "table": "matters", "expression": "closed_on IS NULL OR closed_on >= opened_on"}).json()
    assert result["ok"] and result["checked"] == 60 and result["failed"] == 0
    assert result["passed"] + result["unknown"] == 60


def test_a_failing_rule_shows_examples(client, preview):
    result = client.post(f"/api/preview/{preview['id']}/rule-test", json={
        "table": "matters", "expression": "opened_on >= '2024-01-01'"}).json()
    assert result["ok"] and result["failed"] > 0 and 0 < len(result["examples"]) <= 5
    assert all(e["opened_on"] < "2024-01-01" for e in result["examples"])


def test_a_rule_can_read_a_parent_row(client, preview):
    result = client.post(f"/api/preview/{preview['id']}/rule-test", json={
        "table": "matters", "via": {"client": "fk_matters_client"},
        "expression": "opened_on >= client.opened_on"}).json()
    assert result["ok"] and result["failed"] == 0 and result["passed"] == 60
    broken = client.post(f"/api/preview/{preview['id']}/rule-test", json={
        "table": "matters", "via": {"client": "fk_matters_client"},
        "expression": "opened_on < client.opened_on"}).json()
    assert broken["failed"] == 60 and "client.opened_on" in broken["examples"][0]


@pytest.mark.parametrize(("body", "fragment"), [
    ({"table": "matters", "expression": "nope > 1"}, "unknown column"),
    ({"table": "matters", "expression": "opened_on >>> ("}, "cannot parse"),
    ({"table": "matters", "expression": "DATEDIFF(day, opened_on, closed_on) > 1"},
     "unsupported"),
    ({"table": "matters", "via": {"x": "fk_nope"}, "expression": "x.a > 1"}, "no named foreign"),
])
def test_rule_problems_come_back_as_plain_messages_not_errors(client, preview, body, fragment):
    resp = client.post(f"/api/preview/{preview['id']}/rule-test", json=body)
    assert resp.status_code == 200
    result = resp.json()
    assert result["ok"] is False and fragment in result["error"] and result["checked"] == 0


def test_rule_test_for_an_unknown_table_is_404(client, preview):
    assert client.post(f"/api/preview/{preview['id']}/rule-test",
                       json={"table": "nope", "expression": "1 = 1"}).status_code == 404


# --- downloading a preview -----------------------------------------------------------------------


def test_a_preview_downloads_as_excel(client, preview):
    openpyxl = pytest.importorskip("openpyxl")
    resp = client.get(f"/api/preview/{preview['id']}/export?format=xlsx")
    assert resp.status_code == 200
    assert "Legal-preview.xlsx" in resp.headers["content-disposition"]
    import io
    book = openpyxl.load_workbook(io.BytesIO(resp.content))
    assert "clients" in book.sheetnames and book["clients"].max_row == 21   # heading + 20 rows


def test_a_preview_downloads_as_zipped_csv(client, preview):
    import io
    import zipfile

    resp = client.get(f"/api/preview/{preview['id']}/export?format=csv")
    assert resp.status_code == 200 and "preview-csv.zip" in resp.headers["content-disposition"]
    bundle = zipfile.ZipFile(io.BytesIO(resp.content))
    assert "clients.csv" in bundle.namelist()
    assert len(bundle.read("clients.csv").decode().splitlines()) == 21


def test_export_defaults_to_excel_and_rejects_unknown_formats(client, preview):
    assert client.get(f"/api/preview/{preview['id']}/export").status_code == 200
    assert client.get(f"/api/preview/{preview['id']}/export?format=pdf").status_code == 400
    assert client.get("/api/preview/nope/export").status_code == 404


def test_a_preview_that_failed_its_checks_cannot_be_exported(client, preview):
    manager = client.app.state.previews
    manager.get(preview["id"]).report.findings.append(
        type("F", (), {"severity": "error", "validator": "leak"})())
    resp = client.get(f"/api/preview/{preview['id']}/export?format=xlsx")
    assert resp.status_code == 409 and "failed its checks" in resp.json()["error"]


def test_export_leaves_no_temporary_files_behind(client, preview):
    import tempfile
    from pathlib import Path

    def leftovers():
        return set(Path(tempfile.gettempdir()).glob("synthgen-export-*"))

    before = leftovers()
    client.get(f"/api/preview/{preview['id']}/export?format=xlsx")
    client.get(f"/api/preview/{preview['id']}/export?format=csv")
    assert leftovers() == before
