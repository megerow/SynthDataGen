"""Text pools in the web app: providers, seeds, building, review and approval."""

import io
import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from synthgen.pools.store import approve_pool, make_pool, read_registry, save_pool
from synthgen.safety import load_safety
from synthgen.ui import runs as runs_module
from synthgen.ui.app import create_app

EXAMPLES = Path(__file__).parent.parent / "examples"
TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"
SECRET = "sk-ant-THIS-MUST-NEVER-APPEAR-123"
SEEDS = ("Alpha Co asks about a supply contract.\nBeta LLC wants a status update.\n"
         "Gamma Inc sends a document.\n")


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user="alice")
    with TestClient(app, base_url=HOST) as c:
        c.headers.update({"X-Synthgen-Token": TOKEN})
        yield c


@pytest.fixture()
def project(client):
    data = (EXAMPLES / "patents" / "schema.sql").read_bytes()
    resp = client.post("/api/projects", data={"name": "Patents", "description": "d"},
                       files={"ddl": ("schema.sql", io.BytesIO(data), "text/plain")})
    assert resp.status_code == 200
    return "Patents"


@pytest.fixture()
def ready(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)


def pools_dir(client, project):
    return client.app.state.service.workspace.project(project).path / "pools"


def seed(client, project, name="bodies", text=SEEDS, confirm=True):
    return client.post(f"/api/projects/{project}/pools/seed",
                       json={"name": name, "text": text, "confirm_fictional": confirm})


def build_body(**kw):
    body = {"name": "bodies", "provider": "anthropic", "model": "claude-test", "items": 5,
            "instruction": "Write short fictional emails.", "seed_file": "bodies.txt"}
    body.update(kw)
    return body


def make_built_pool(client, project, name="bodies", n=30):
    pool = make_pool(name, [f"Fictional message number {i} about an example matter." for i in
                            range(n)], {"provider": "anthropic", "model": "m",
                                        "created_utc": "2026-01-01T00:00:00Z", "requests": 3})
    save_pool(pool, pools_dir(client, project))
    return pool


# --- providers: yes/no only -----------------------------------------------------------


def test_providers_report_ready_yes_no_and_never_a_key(client, project, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("AZURE_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("AZURE_OPENAI_ENDPOINT", raising=False)
    before = {p["provider"]: p["ready"] for p in
              client.get(f"/api/projects/{project}/pools").json()["providers"]}
    assert before == {"azure_openai": False, "anthropic": False, "ollama": True}
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    resp = client.get(f"/api/projects/{project}/pools")
    after = {p["provider"]: p["ready"] for p in resp.json()["providers"]}
    assert after["anthropic"] is True
    assert SECRET not in resp.text                              # the value never leaves the server


def test_pool_routes_need_the_session_token(client, project):
    bare = TestClient(client.app, base_url=HOST)
    assert bare.post(f"/api/projects/{project}/pools/seed",
                     json={"name": "x", "text": SEEDS, "confirm_fictional": True}
                     ).status_code == 403


# --- seeds ----------------------------------------------------------------------------


def test_a_typed_seed_is_saved_with_the_fabricated_marker_and_listed(client, project):
    resp = seed(client, project)
    assert resp.status_code == 200 and resp.json() == {"file": "bodies.txt", "examples": 3}
    text = (pools_dir(client, project) / "seeds" / "bodies.txt").read_text(encoding="utf-8")
    assert text.startswith("# fabricated: true")
    listed = client.get(f"/api/projects/{project}/pools").json()["seeds"]
    assert listed == [{"file": "bodies.txt", "examples": 3, "fabricated": True}]


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"confirm": False}, "invented"),
    ({"text": "only one\n"}, "at least 3"),
    ({"name": "../evil"}, "seed name"),
    ({"text": "x" * 70_000 + "\na\nb\n"}, "larger than"),
])
def test_bad_seeds_are_refused(client, project, kwargs, message):
    resp = seed(client, project, **kwargs)
    assert resp.status_code == 400 and message in resp.json()["error"]
    assert not (pools_dir(client, project) / "seeds").exists()


def test_a_seed_matching_the_denylist_is_refused_without_echoing_it(client, project, tmp_path,
                                                                    monkeypatch):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("Forbidden Client Name\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    resp = seed(client, project, text="Forbidden Client Name hired us.\nb is fine here\nc too\n")
    assert resp.status_code == 400
    assert "safety checks" in resp.json()["error"] and "Forbidden Client" not in resp.text
    assert not (pools_dir(client, project) / "seeds" / "bodies.txt").exists()


def test_an_existing_seed_is_not_overwritten(client, project):
    assert seed(client, project).status_code == 200
    again = seed(client, project)
    assert again.status_code == 400 and "already exists" in again.json()["error"]


# --- building -------------------------------------------------------------------------


@pytest.fixture()
def captured(monkeypatch):
    calls = []

    class FakeRun:
        def meta(self):
            return {"id": "abc123abc123", "action": "pool_build", "status": "running"}

    def fake_start(self, project, spec_path, out_dir):
        calls.append({"project": project, "spec": yaml.safe_load(spec_path.read_text("utf-8")),
                      "out": out_dir})
        return FakeRun()

    monkeypatch.setattr(runs_module.RunManager, "start_pool_build", fake_start)
    return calls


def test_a_valid_build_writes_a_spec_and_starts_a_run(client, project, ready, captured):
    seed(client, project)
    resp = client.post(f"/api/projects/{project}/pools/build", json=build_body())
    assert resp.status_code == 200 and resp.json()["action"] == "pool_build"
    spec = captured[0]["spec"]
    assert spec["provider"] == "anthropic" and spec["items"] == 5
    assert spec["seed_file"] == "seeds/bodies.txt"
    assert spec["max_requests"] <= 100 and "api_key" not in json.dumps(spec).lower()
    assert SECRET not in json.dumps(spec)


@pytest.mark.parametrize(("change", "message"), [
    ({"provider": "openai"}, "approved providers"),
    ({"items": 501}, "locked limit"),
    ({"items": 0}, "locked limit"),
    ({"name": "9bad"}, "pool name"),
    ({"instruction": "short"}, "describe the text"),
    ({"seed_file": "../x.txt"}, "seed files"),
    ({"seed_file": "missing.txt"}, "not found"),
])
def test_bad_build_requests_are_refused_before_anything_runs(client, project, ready, captured,
                                                             change, message):
    seed(client, project)
    resp = client.post(f"/api/projects/{project}/pools/build", json=build_body(**change))
    assert resp.status_code == 400 and message in resp.json()["error"]
    assert captured == []


def test_a_provider_without_its_key_is_refused(client, project, monkeypatch, captured):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    seed(client, project)
    resp = client.post(f"/api/projects/{project}/pools/build", json=build_body())
    assert resp.status_code == 400 and "ANTHROPIC_API_KEY" in resp.json()["error"]
    assert captured == []


def test_an_ollama_model_outside_the_locked_list_is_refused(client, project, captured):
    seed(client, project)
    resp = client.post(f"/api/projects/{project}/pools/build",
                       json=build_body(provider="ollama", model="mistral:7b"))
    assert resp.status_code == 400 and "locked list of local models" in resp.json()["error"]


def test_a_seed_with_no_marker_is_refused_by_the_seed_guard(client, project, ready, captured):
    folder = pools_dir(client, project) / "seeds"
    folder.mkdir(parents=True)
    (folder / "bodies.txt").write_text("one\ntwo\nthree\n", encoding="utf-8")
    resp = client.post(f"/api/projects/{project}/pools/build", json=build_body())
    assert resp.status_code == 400 and "fabricated" in resp.json()["error"]
    assert captured == []


# --- reviewing and approving -----------------------------------------------------------


def test_listing_shows_built_pools_as_not_approved(client, project):
    pool = make_built_pool(client, project)
    listed = client.get(f"/api/projects/{project}/pools").json()["pools"]
    assert len(listed) == 1 and listed[0]["id"] == pool.pool_id
    assert listed[0]["approved"] is False and listed[0]["items"] == 30


def test_approval_needs_the_samples_to_be_read_and_the_statement_ticked(client, project):
    pool = make_built_pool(client, project)
    url = f"/api/projects/{project}/pools/{pool.pool_id}"
    unread = client.post(f"{url}/approve", json={"confirm_read": True})
    assert unread.status_code == 400 and "read the samples first" in unread.json()["error"]
    page = client.get(f"{url}/samples?offset=0&limit=10").json()
    assert page["total"] == 30 and len(page["items"]) == 10 and page["must_see"] == 20
    still = client.post(f"{url}/approve", json={"confirm_read": True})
    assert still.status_code == 400 and "10 of the 20" in still.json()["error"]
    client.get(f"{url}/samples?offset=10&limit=10")
    unticked = client.post(f"{url}/approve", json={"confirm_read": False})
    assert unticked.status_code == 400 and "tick" in unticked.json()["error"]
    done = client.post(f"{url}/approve", json={"confirm_read": True, "note": "looked fine"})
    assert done.status_code == 200 and done.json()["by"] == "alice"
    listed = client.get(f"/api/projects/{project}/pools").json()["pools"][0]
    assert listed["approved"] is True and listed["approved_by"] == "alice"
    assert listed["note"] == "looked fine"


def test_a_small_pool_only_needs_all_of_its_items_read(client, project):
    pool = make_built_pool(client, project, name="tiny", n=5)
    url = f"/api/projects/{project}/pools/{pool.pool_id}"
    client.get(f"{url}/samples?offset=0&limit=50")
    assert client.post(f"{url}/approve", json={"confirm_read": True}).status_code == 200


def test_unknown_or_malformed_pool_ids_are_404(client, project):
    assert client.get(f"/api/projects/{project}/pools/{'0' * 12}/samples").status_code == 404
    assert client.get(f"/api/projects/{project}/pools/not-an-id/samples").status_code == 404
    assert client.post(f"/api/projects/{project}/pools/{'0' * 12}/approve",
                       json={"confirm_read": True}).status_code == 404


def test_an_approved_pool_is_usable_by_a_column(client, project):
    """What the UI promises: after approval the text generator can name the pool."""
    from synthgen.pools.store import lookup_approved

    pool = make_built_pool(client, project)
    url = f"/api/projects/{project}/pools/{pool.pool_id}"
    client.get(f"{url}/samples?offset=0&limit=50")
    client.post(f"{url}/approve", json={"confirm_read": True})
    path, entry = lookup_approved(pools_dir(client, project), "bodies")
    assert path.name == pool.filename and entry["approved_by"] == "alice"


def _safety(tmp_path, monkeypatch, extra=""):
    from synthgen.safety import load_safety

    base = tmp_path / "safety"
    base.mkdir(exist_ok=True)
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(extra, encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    return load_safety()


def test_pool_caps_default_and_are_validated(tmp_path, monkeypatch):
    from synthgen.safety import SafetyError

    settings = _safety(tmp_path, monkeypatch)
    assert (settings.pool_ui_max_items, settings.pool_ui_max_requests) == (500, 100)
    settings = _safety(tmp_path, monkeypatch, "pool_ui_max_items: 40\npool_ui_max_requests: 7\n")
    assert (settings.pool_ui_max_items, settings.pool_ui_max_requests) == (40, 7)
    for bad in ("pool_ui_max_items: 0\n", "pool_ui_max_items: many\n",
                "pool_ui_max_requests: true\n"):
        with pytest.raises(SafetyError, match="whole number"):
            _safety(tmp_path, monkeypatch, bad)


def test_the_build_limit_comes_from_the_locked_setting(client, project, ready, tmp_path,
                                                       monkeypatch, captured):
    seed(client, project)
    _safety(tmp_path, monkeypatch, "pool_ui_max_items: 10\n")
    refused = client.post(f"/api/projects/{project}/pools/build", json=build_body(items=11))
    assert refused.status_code == 400 and "between 1 and 10" in refused.json()["error"]
    assert client.post(f"/api/projects/{project}/pools/build",
                       json=build_body(items=10)).status_code == 200


# --- deleting -------------------------------------------------------------------------


def approved_pool(client, project, name="bodies", n=30):
    pool = make_built_pool(client, project, name, n)
    approve_pool(pools_dir(client, project) / pool.filename, "alice", load_safety())
    return pool


def use_pool_in_config(client, project, name, as_draft=False):
    proj = client.app.state.service.workspace.project(project)
    text = (f"version: 1\ntables:\n  patents:\n    columns:\n"
            f"      title: {{generator: text, mode: pool, pool: {name}}}\n")
    config = proj.configs[0]
    if as_draft:
        proj.save_draft("alice", config, text)
    else:
        proj.config_path(config).write_text(text, encoding="utf-8")


def test_delete_removes_the_file_and_the_approval(client, project):
    pool = approved_pool(client, project)
    resp = client.delete(f"/api/projects/{project}/pools/{pool.pool_id}")
    assert resp.status_code == 200
    assert resp.json() == {"deleted": True, "name": "bodies", "approval_removed": True}
    assert not (pools_dir(client, project) / pool.filename).exists()
    assert read_registry(pools_dir(client, project)) == {}
    assert client.get(f"/api/projects/{project}/pools").json()["pools"] == []


def test_delete_unknown_or_malformed_id_is_404(client, project):
    assert client.delete(f"/api/projects/{project}/pools/0123456789ab").status_code == 404
    assert client.delete(f"/api/projects/{project}/pools/not-an-id").status_code == 404


@pytest.mark.parametrize("as_draft", [False, True])
def test_delete_is_blocked_while_a_config_uses_the_approved_pool(client, project, as_draft):
    pool = approved_pool(client, project)
    use_pool_in_config(client, project, "bodies", as_draft=as_draft)
    resp = client.delete(f"/api/projects/{project}/pools/{pool.pool_id}")
    assert resp.status_code == 409 and "in use by" in resp.json()["error"]
    assert (pools_dir(client, project) / pool.filename).exists()
    assert "bodies" in read_registry(pools_dir(client, project))


def test_deleting_an_unapproved_version_keeps_the_other_versions_approval(client, project):
    approved = approved_pool(client, project)
    older = make_pool("bodies", ["A different fictional message."],
                      {"provider": "anthropic", "model": "m"})
    save_pool(older, pools_dir(client, project))
    use_pool_in_config(client, project, "bodies")
    resp = client.delete(f"/api/projects/{project}/pools/{older.pool_id}")
    assert resp.status_code == 200 and resp.json()["approval_removed"] is False
    assert (pools_dir(client, project) / approved.filename).exists()
    assert "bodies" in read_registry(pools_dir(client, project))


def test_delete_is_refused_while_that_pool_is_being_built(client, project):
    pool = approved_pool(client, project)
    runs = client.app.state.runs
    runs.runs["r1"] = runs_module.Run("r1", project, "bodies.pool.yaml", "pool_build", None,
                                      "alice", pools_dir(client, project), False, "now")
    resp = client.delete(f"/api/projects/{project}/pools/{pool.pool_id}")
    assert resp.status_code == 409 and "being built" in resp.json()["error"]


def test_delete_responses_never_contain_pool_text(client, project):
    pool = approved_pool(client, project)
    use_pool_in_config(client, project, "bodies")
    blocked = client.delete(f"/api/projects/{project}/pools/{pool.pool_id}")
    assert "Fictional message number" not in blocked.text


def test_delete_needs_the_session_token(client, project):
    pool = approved_pool(client, project)
    bare = TestClient(client.app, base_url=HOST)
    assert bare.delete(f"/api/projects/{project}/pools/{pool.pool_id}").status_code == 403
    assert (pools_dir(client, project) / pool.filename).exists()
