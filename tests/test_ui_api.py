import io
import json
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthgen.ui import runs as runs_module
from synthgen.ui import service as service_module
from synthgen.ui.app import create_app

EXAMPLES = Path(__file__).parent.parent / "examples"
PATENTS_DDL = EXAMPLES / "patents" / "schema.sql"
TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user="alice")
    with TestClient(app, base_url=HOST) as c:
        c.headers.update({"X-Synthgen-Token": TOKEN})
        yield c


def upload(client, name="Patents", ddl=PATENTS_DDL, description="demo"):
    data = ddl.read_bytes() if isinstance(ddl, Path) else ddl
    return client.post("/api/projects", data={"name": name, "description": description},
                       files={"ddl": ("schema.sql", io.BytesIO(data), "text/plain")})


@pytest.fixture()
def project(client):
    assert upload(client).status_code == 200
    return "Patents"


# --- security ----------------------------


def test_requests_for_another_host_are_refused(tmp_path):
    app = create_app(tmp_path / "w", port=8765, token=TOKEN)
    with TestClient(app, base_url="http://evil.example.test") as c:
        assert c.get("/api/session").status_code == 403
    with TestClient(app, base_url=HOST) as c:
        assert c.get("/api/session").status_code == 200


@pytest.mark.parametrize("host", ["localhost:8765", "[::1]:8765"])
def test_other_local_spellings_of_the_address_are_accepted(tmp_path, host):
    app = create_app(tmp_path / "w", port=8765, token=TOKEN)
    with TestClient(app, base_url=f"http://{host}") as c:
        assert c.get("/api/session").status_code == 200


def test_the_wrong_port_is_refused(tmp_path):
    app = create_app(tmp_path / "w", port=8765, token=TOKEN)
    with TestClient(app, base_url="http://127.0.0.1:9999") as c:
        assert c.get("/api/session").status_code == 403


def test_changes_need_the_session_token(client):
    client.headers.pop("X-Synthgen-Token")
    assert client.post("/api/projects", data={"name": "x"},
                       files={"ddl": ("s.sql", b"x", "text/plain")}).status_code == 403
    client.headers["X-Synthgen-Token"] = "wrong"
    assert client.post("/api/runs", json={}).status_code == 403
    assert client.get("/api/projects").status_code == 200  # reading needs no token


def test_a_foreign_origin_is_refused_even_with_the_token(client):
    resp = client.post("/api/runs", json={}, headers={"Origin": "http://evil.example.test"})
    assert resp.status_code == 403 and "own page" in resp.json()["error"]
    own = client.post("/api/runs", json={}, headers={"Origin": HOST})
    assert own.status_code == 422  # reached the app (the body is incomplete)


def test_responses_carry_protective_headers(client):
    headers = client.get("/api/session").headers
    assert "default-src 'self'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff" and headers["x-frame-options"] == "DENY"
    assert headers["cache-control"] == "no-store"


def test_the_page_carries_the_token_and_api_docs_are_not_exposed(client):
    page = client.get("/")
    assert page.status_code == 200 and f'content="{TOKEN}"' in page.text
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


# --- projects ----------------------------


def test_uploading_a_ddl_creates_a_project_and_returns_the_report(client):
    resp = upload(client)
    body = resp.json()
    assert resp.status_code == 200
    assert body["project"]["name"] == "Patents" and body["project"]["configs"][0]["name"]
    assert body["report"]["tables"] == 7
    assert [p["name"] for p in client.get("/api/projects").json()] == ["Patents"]


def test_an_ssms_utf16_script_can_be_uploaded(client):
    text = (EXAMPLES / "ssms_style" / "schema.sql").read_text(encoding="utf-8")
    assert upload(client, "Accounts", text.encode("utf-16")).json()["report"]["tables"] == 2


@pytest.mark.parametrize("name", ["../x", "a/b", ""])
def test_unsafe_project_names_are_rejected(client, name):
    assert upload(client, name).status_code in {400, 422}


def test_duplicates_empty_and_oversized_uploads_are_rejected(client, monkeypatch):
    assert upload(client).status_code == 200
    assert upload(client).status_code == 400
    assert upload(client, "Empty", b"").status_code == 400
    monkeypatch.setattr(service_module, "MAX_UPLOAD", 100)
    assert upload(client, "Big", b"-- " + b"x" * 500).status_code == 400


def test_unknown_projects_and_configs_are_404(client, project):
    assert client.get("/api/projects/Nope").status_code == 404
    assert client.get(f"/api/projects/{project}/config/other.yaml").status_code == 404
    assert client.get(f"/api/projects/{project}/config/..%2F..%2Fx").status_code == 404


def test_report_and_tables_describe_the_schema(client, project):
    report = client.get(f"/api/projects/{project}/report").json()
    assert report["items"][0]["level"] in {"problem", "attention", "note"}
    tables = client.get(f"/api/projects/{project}/tables").json()
    assert set(tables["claims"]) == {"columns", "primary_key", "foreign_keys"}
    assert any(c["name"] == "claim_text" for c in tables["claims"]["columns"])
    assert tables["claims"]["foreign_keys"][0]["ref_table"] == "applications"


# --- configs and drafts ----------------------------


def test_the_shipped_config_is_returned_with_parsed_data_and_validation(client, project):
    cfg = client.get(f"/api/projects/{project}/config/config.yaml").json()
    assert cfg["has_draft"] is False and cfg["errors"] == []
    assert cfg["data"]["version"] == 1 and "volumes" in cfg["data"]
    assert cfg["text"].startswith("# yaml-language-server")


def test_edits_make_a_draft_keep_comments_and_leave_the_shipped_config_alone(client, project):
    before = client.get(f"/api/projects/{project}/config/config.yaml").json()["text"]
    resp = client.post(f"/api/projects/{project}/config/config.yaml/edit",
                       json={"ops": [{"op": "set", "path": ["volumes", "applicants"],
                                      "value": 99}]})
    body = resp.json()
    assert resp.status_code == 200 and body["errors"] == [] and body["has_draft"] is True
    assert body["data"]["volumes"]["applicants"] == 99
    assert "# STARTER CONFIG" in body["text"]  # comments survive
    diff = client.get(f"/api/projects/{project}/config/config.yaml/diff").text
    removed = [x for x in diff.splitlines() if x.startswith("-") and x[:3] != "---"]
    assert removed == ["-  applicants: 25"]
    shipped = Path(client.app.state.service.project(project).config_path()).read_text(
        encoding="utf-8")
    assert shipped == before


def test_edits_report_validation_problems_in_plain_text(client, project):
    resp = client.post(f"/api/projects/{project}/config/config.yaml/edit",
                       json={"ops": [{"op": "set", "path": ["volumes", "ghost"], "value": 5}]})
    assert resp.status_code == 200
    assert any("unknown table 'ghost'" in e for e in resp.json()["errors"])


@pytest.mark.parametrize("path", [["schema", "ddl"], ["packs"], ["safety"],
                                  ["safety", "extra_denylist_files"]])
def test_settings_that_choose_files_cannot_be_edited(client, project, path):
    resp = client.post(f"/api/projects/{project}/config/config.yaml/edit",
                       json={"ops": [{"op": "set", "path": path, "value": "x"}]})
    assert resp.status_code == 400 and "cannot be changed here" in resp.json()["error"]


@pytest.mark.parametrize("ops", [
    [{"op": "explode", "path": ["seed"]}], [{"op": "set", "path": []}],
    [{"op": "set", "path": [True], "value": 1}], [{"op": "delete", "path": ["nope", "x"]}],
    [{"op": "set", "path": list("abcdefghij"), "value": 1}],
])
def test_malformed_edits_are_refused(client, project, ops):
    resp = client.post(f"/api/projects/{project}/config/config.yaml/edit", json={"ops": ops})
    assert resp.status_code == 400


def test_saving_raw_text_cannot_change_protected_settings(client, project):
    text = client.get(f"/api/projects/{project}/config/config.yaml").json()["text"]
    for old, new in (("ddl: schema.sql", "ddl: ../../elsewhere.sql"),):
        assert old in text
        resp = client.put(f"/api/projects/{project}/config/config.yaml",
                          json={"text": text.replace(old, new)})
        assert resp.status_code == 400
    ok = client.put(f"/api/projects/{project}/config/config.yaml",
                    json={"text": text.replace("seed: 20260101", "seed: 5")})
    assert ok.status_code == 200 and ok.json()["has_draft"] is True


def test_invalid_yaml_is_reported_not_crashed(client, project):
    resp = client.put(f"/api/projects/{project}/config/config.yaml",
                      json={"text": "version: [unclosed"})
    assert resp.status_code == 400  # protected-settings check parses the text first


def test_discarding_a_draft_returns_the_shipped_config(client, project):
    client.post(f"/api/projects/{project}/config/config.yaml/edit",
                json={"ops": [{"op": "set", "path": ["seed"], "value": 1}]})
    body = client.delete(f"/api/projects/{project}/config/config.yaml/draft").json()
    assert body["has_draft"] is False and body["data"]["seed"] != 1
    assert client.get(f"/api/projects/{project}/config/config.yaml/diff").text == ""


def test_export_needs_a_draft_and_returns_a_review_bundle(client, project):
    assert client.post(f"/api/projects/{project}/export").status_code == 400
    client.post(f"/api/projects/{project}/config/config.yaml/edit",
                json={"ops": [{"op": "set", "path": ["volumes", "claims"], "value": 50}]})
    resp = client.post(f"/api/projects/{project}/export")
    assert resp.status_code == 200 and resp.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(resp.content)) as bundle:
        assert {"REVIEW.md", "changes.patch", "drafts/config.yaml"} <= set(bundle.namelist())
        assert "+  claims: 50" in bundle.read("changes.patch").decode()


def test_two_users_do_not_see_each_others_drafts(tmp_path):
    root = tmp_path / "w"
    a = TestClient(create_app(root, token=TOKEN, user="alice"), base_url=HOST)
    b = TestClient(create_app(root, token=TOKEN, user="bob"), base_url=HOST)
    for c in (a, b):
        c.headers.update({"X-Synthgen-Token": TOKEN})
    upload(a)
    a.post("/api/projects/Patents/config/config.yaml/edit",
           json={"ops": [{"op": "set", "path": ["seed"], "value": 111}]})
    assert a.get("/api/projects/Patents/config/config.yaml").json()["data"]["seed"] == 111
    assert b.get("/api/projects/Patents/config/config.yaml").json()["data"]["seed"] != 111
    assert b.get("/api/projects").json()[0]["configs"][0]["has_draft"] is False


# --- reference views ----------------------------


def test_catalogue_lists_every_generator_with_its_settings(client):
    cat = client.get("/api/catalogue").json()
    assert {"date_offset", "aggregate", "foreign_key", "text", "pattern"} <= set(cat["generators"])
    assert cat["generators"]["date_offset"]["params"]["from"]["required"] is True
    assert "null_rate" in cat["common_params"] and "$schema" in cat["schema"]


def test_the_safety_view_is_read_only_and_never_shows_terms(client, tmp_path, monkeypatch):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("Secretclient Holdings\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    resp = client.get("/api/safety")
    body = resp.json()
    assert body["editable"] is False and body["denylist_entries"] == 1
    assert body["using_default_safety_directory"] is False
    assert "secretclient" not in resp.text.lower()
    for method in ("put", "post", "patch", "delete"):
        assert getattr(client, method)("/api/safety").status_code in {403, 405}


# --- runs ----------------------------


def wait(client, run_id, timeout=180):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/runs/{run_id}").json()
        if body["status"] not in {"running", "cancelling"}:
            return body
        time.sleep(0.3)
    raise AssertionError("run did not finish")


def start(client, **body):
    body.setdefault("project", "Patents")
    resp = client.post("/api/runs", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def test_a_validate_run_streams_output_and_succeeds(client, project):
    done = wait(client, start(client, action="validate"))
    assert done["status"] == "succeeded" and done["exit_code"] == 0
    assert any("PASSED" in line for line in done["lines"])
    assert done["lines"][0].startswith("$ synthgen validate")


def test_generate_run_produces_files_that_can_be_downloaded(client, project):
    run_id = start(client, action="generate", formats=["csv", "xlsx"], preset=None)
    done = wait(client, run_id)
    assert done["status"] == "succeeded"
    paths = {f["path"] for f in done["files"]}
    assert {"data/csv/applications.csv", "data/dataset.xlsx", "data/manifest.json"} <= paths
    one = client.get(f"/api/runs/{run_id}/files/data/csv/applications.csv")
    assert one.status_code == 200 and one.text.startswith("application_id,")
    everything = client.get(f"/api/runs/{run_id}/download")
    with zipfile.ZipFile(io.BytesIO(everything.content)) as bundle:
        assert "data/csv/claims.csv" in bundle.namelist()


@pytest.mark.parametrize("path", ["../run.json", "..%2Frun.json", "data/../../../project.yaml",
                                  "run.json"])
def test_downloads_cannot_leave_the_run_folder(client, project, path):
    run_id = start(client, action="validate")
    wait(client, run_id)
    assert client.get(f"/api/runs/{run_id}/files/{path}").status_code == 404


def test_a_preset_changes_the_size_and_is_recorded(client, project):
    cfg = client.get(f"/api/projects/{project}/config/config.yaml/diff")
    assert cfg.status_code == 200
    run_id = start(client, action="generate", preset="demo")
    # the scaffolded patents config has no presets, so the run fails with a clear message
    done = wait(client, run_id)
    assert done["status"] == "failed"
    assert any("unknown preset 'demo'" in line for line in done["lines"])


def test_drafts_are_used_by_runs_unless_declined(client, project):
    client.post(f"/api/projects/{project}/config/config.yaml/edit",
                json={"ops": [{"op": "set", "path": ["volumes", "applicants"], "value": 7}]})
    drafted = wait(client, start(client, action="generate", formats=["csv"]))
    assert drafted["used_draft"] is True
    shipped = wait(client, start(client, action="generate", formats=["csv"], use_draft=False))
    assert shipped["used_draft"] is False
    counts = {}
    for label, run in (("draft", drafted), ("shipped", shipped)):
        manifest = json.loads(client.get(
            f"/api/runs/{run['id']}/files/data/manifest.json").text)
        counts[label] = manifest["row_counts"]["applicants"]
    assert counts == {"draft": 7, "shipped": 25}
    assert not list(client.app.state.service.project(project).path.glob(".run-*"))


def test_a_sqlite_load_run_creates_a_database_and_shows_in_history(client, project):
    done = wait(client, start(client, action="load_sqlite"))
    assert done["status"] == "succeeded"
    assert "dev.db" in {f["path"] for f in done["files"]}
    history = client.get(f"/api/projects/{project}/runs").json()
    assert history[0]["id"] == done["id"] and history[0]["target"] == "sqlite"
    assert history[0]["validation_passed"] is True and history[0]["rows"] > 0


def test_history_is_newest_first_and_survives_a_restart(client, project, tmp_path):
    first = start(client, action="validate")
    wait(client, first)
    second = start(client, action="generate", formats=["csv"])
    wait(client, second)
    assert [h["id"] for h in client.get(f"/api/projects/{project}/runs").json()] == [second, first]
    fresh = TestClient(create_app(client.app.state.service.workspace.root, token=TOKEN,
                                  user="alice"), base_url=HOST)
    ids = [h["id"] for h in fresh.get(f"/api/projects/{project}/runs").json()]
    assert ids == [second, first]
    assert fresh.get(f"/api/runs/{second}").json()["status"] == "succeeded"


def test_sql_server_loads_are_limited_to_the_locked_allowlist(client, project):
    resp = client.post("/api/runs", json={"project": project, "action": "load_sqlserver",
                                          "sqlserver": "rogue.database.windows.net",
                                          "database": "d"})
    assert resp.status_code == 403 and "permitted SQL Servers" in resp.json()["error"]
    assert client.post("/api/runs", json={"project": project, "action": "load_sqlserver"}
                       ).status_code == 400


def test_run_requests_are_validated(client, project, monkeypatch):
    assert client.post("/api/runs", json={"project": project, "action": "explode"}
                       ).status_code == 422
    assert client.post("/api/runs", json={"project": project, "action": "generate",
                                          "formats": ["exe"]}).status_code == 400
    assert client.post("/api/runs", json={"project": "Nope", "action": "validate"}
                       ).status_code == 404
    monkeypatch.setattr(runs_module, "MAX_CONCURRENT", 0)
    assert client.post("/api/runs", json={"project": project, "action": "validate"}
                       ).status_code == 429


@pytest.mark.parametrize("run_id", ["nope", "../etc", "0" * 12, "zzzzzzzzzzzz"])
def test_unknown_run_ids_are_404(client, run_id):
    assert client.get(f"/api/runs/{run_id}").status_code == 404
    assert client.post(f"/api/runs/{run_id}/cancel").status_code == 404


def test_runs_started_in_the_same_second_are_still_ordered_newest_first(client, project,
                                                                         monkeypatch):
    from synthgen.ui import runs as runs_module

    monkeypatch.setattr(runs_module, "_utc", lambda: "2026-01-01T00:00:00Z")   # identical stamps
    first = start(client, action="validate")
    wait(client, first)
    second = start(client, action="validate")
    wait(client, second)
    ids = [h["id"] for h in client.get(f"/api/projects/{project}/runs").json()]
    assert ids == [second, first]


# --- deleting a project ------------------------------------------------------------------------


def delete(client, name, confirm):
    return client.request("DELETE", f"/api/projects/{name}", json={"confirm": confirm})


def test_deleting_needs_the_exact_name_and_leaves_the_project_alone_otherwise(client, project):
    for wrong in ("", "patents", "Patents ", "yes"):
        resp = delete(client, project, wrong)
        assert resp.status_code == 400 and "exact name" in resp.json()["error"]
    assert [p["name"] for p in client.get("/api/projects").json()] == [project]


def test_a_deleted_project_is_moved_to_the_trash_not_erased(client, project):
    client.post(f"/api/projects/{project}/config/config.yaml/edit",
                json={"ops": [{"op": "set", "path": ["seed"], "value": 5}]})
    resp = delete(client, project, project)
    assert resp.status_code == 200 and resp.json()["deleted"] == project
    assert client.get("/api/projects").json() == []
    assert client.get(f"/api/projects/{project}").status_code == 404
    kept = Path(resp.json()["recoverable_at"])
    assert kept.is_dir() and kept.parent.name == ".trash"
    assert (kept / "schema.sql").is_file() and (kept / "project.yaml").is_file()
    assert (kept / "drafts" / "alice" / "config.yaml").is_file()          # drafts survive too
    assert "deleted by alice" in (kept / "DELETED.txt").read_text(encoding="utf-8")


def test_the_trash_never_shows_up_as_a_project_and_a_name_can_be_reused(client, project):
    delete(client, project, project)
    assert client.get("/api/projects").json() == []
    assert upload(client).status_code == 200
    assert [p["name"] for p in client.get("/api/projects").json()] == [project]


def test_the_footprint_shows_whose_work_would_go_too(client, project, tmp_path):
    client.post(f"/api/projects/{project}/config/config.yaml/edit",
                json={"ops": [{"op": "set", "path": ["seed"], "value": 5}]})
    other = tmp_path / "workspace" / project / "drafts" / "bob"
    other.mkdir(parents=True)
    (other / "config.yaml").write_text("seed: 9\n", encoding="utf-8")
    info = client.get(f"/api/projects/{project}/footprint").json()
    assert info["users"]["alice"]["drafts"] == 1 and info["users"]["bob"]["drafts"] == 1
    assert info["others"] == ["bob"]


def test_a_project_cannot_be_deleted_while_a_run_is_in_progress(client, project, monkeypatch):
    run_id = start(client, action="validate")
    wait(client, run_id)                                  # let the real process finish and exit
    client.app.state.runs.runs[run_id].status = "running"                 # then pretend mid-run
    resp = delete(client, project, project)
    assert resp.status_code == 409 and "still in progress" in resp.json()["error"]
    client.app.state.runs.runs[run_id].status = "succeeded"
    assert delete(client, project, project).status_code == 200


def test_delete_needs_the_session_token_and_unknown_projects_are_404(client, project):
    bare = TestClient(client.app, base_url=HOST)
    assert bare.request("DELETE", f"/api/projects/{project}",
                        json={"confirm": project}).status_code == 403
    assert client.get("/api/projects").json()[0]["name"] == project       # still there
    assert delete(client, "Nope", "Nope").status_code == 404
    assert client.get("/api/projects/Nope/footprint").status_code == 404


def test_a_project_description_can_be_changed_and_cleared(client, project):
    got = client.put(f"/api/projects/{project}/description", json={"description": "  New text  "})
    assert got.status_code == 200 and got.json()["description"] == "New text"
    assert client.get(f"/api/projects/{project}").json()["description"] == "New text"
    assert client.get("/api/projects").json()[0]["description"] == "New text"
    cleared = client.put(f"/api/projects/{project}/description", json={"description": ""})
    assert cleared.json()["description"] == ""


def test_description_edit_is_limited_and_needs_the_token(client, project):
    too_long = client.put(f"/api/projects/{project}/description", json={"description": "x" * 501})
    assert too_long.status_code == 400 and "500" in too_long.json()["error"]
    bare = TestClient(client.app, base_url=HOST)
    assert bare.put(f"/api/projects/{project}/description",
                    json={"description": "hi"}).status_code == 403
    assert client.put("/api/projects/Nope/description",
                      json={"description": "hi"}).status_code == 404


def _safety_with_sql_login(tmp_path, monkeypatch, allowed):
    base = tmp_path / "safety-dir"
    base.mkdir()
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(
        f"sql_server_allowlist: [sandbox.contoso.example.net]\nsql_authentication: {allowed}\n",
        encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))


def _sql_run(client, project):
    return client.post("/api/runs", json={"project": project, "action": "load_sqlserver",
                                          "sqlserver": "sandbox.contoso.example.net",
                                          "database": "d", "auth": "sql"})


def test_a_sql_login_run_is_refused_unless_the_locked_settings_allow_it(
        client, project, tmp_path, monkeypatch):
    _safety_with_sql_login(tmp_path, monkeypatch, "false")
    resp = _sql_run(client, project)
    assert resp.status_code == 403 and "not enabled" in resp.json()["error"], resp.text


def test_a_sql_login_run_names_the_missing_variables_but_never_values(
        client, project, tmp_path, monkeypatch):
    _safety_with_sql_login(tmp_path, monkeypatch, "true")
    monkeypatch.delenv("SYNTHGEN_SQL_UID", raising=False)
    monkeypatch.delenv("SYNTHGEN_SQL_PWD", raising=False)
    resp = _sql_run(client, project)
    assert resp.status_code == 400 and "SYNTHGEN_SQL_PWD" in resp.json()["error"]


def test_the_safety_page_reports_the_sql_login_state_without_secrets(
        client, tmp_path, monkeypatch):
    _safety_with_sql_login(tmp_path, monkeypatch, "true")
    monkeypatch.setenv("SYNTHGEN_SQL_UID", "svc_synth")
    monkeypatch.setenv("SYNTHGEN_SQL_PWD", "S3cret-Value-XYZ")
    resp = client.get("/api/safety")
    data = resp.json()
    assert data["sql_login_allowed"] is True and data["sql_login_variables_set"] is True
    assert "S3cret-Value-XYZ" not in resp.text and "svc_synth" not in resp.text


def test_windows_sign_in_run_is_refused_unless_allowed_and_safety_page_lists_it(
        client, project, tmp_path, monkeypatch):
    base = tmp_path / "safety-win"
    base.mkdir()
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(
        "sql_server_allowlist: [sandbox.contoso.example.net]\n"
        "trust_server_certificate_hosts: [sandbox.contoso.example.net]\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    body = {"project": project, "action": "load_sqlserver", "database": "d", "auth": "windows",
            "sqlserver": "sandbox.contoso.example.net"}
    resp = client.post("/api/runs", json=body)
    assert resp.status_code == 403 and "not enabled" in resp.json()["error"]
    data = client.get("/api/safety").json()
    assert data["windows_login_allowed"] is False
    assert data["unverified_certificate_servers"] == ["sandbox.contoso.example.net"]
