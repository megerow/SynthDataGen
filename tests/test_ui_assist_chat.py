"""The assistant through the API: off by default, what is sent, and what a user gets back."""

import io
import json

import pytest
from fastapi.testclient import TestClient

from synthgen.pools.store import make_pool, save_pool
from synthgen.ui.app import create_app

TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"
SECRET = "sk-ant-THIS-MUST-NEVER-APPEAR-123"
CANARY = "CANARY-7f3a9c-DO-NOT-SEND"
DDL = """
CREATE TABLE company (company_id INT NOT NULL PRIMARY KEY, name VARCHAR(40) NOT NULL);
CREATE TABLE company_contact (contact_id INT NOT NULL PRIMARY KEY, company_id INT NOT NULL);
"""
ON = "assistant_enabled: true\nassistant_model: claude-test-1\n"


class Transport:
    def __init__(self, reply=None):
        self.reply = reply or {
            "content": [
                {"type": "text", "text": "Open Settings.\n\nSources: [skipping-tables-and-emptying-"
                                         "tables-first]"},
                {"type": "tool_use", "id": "t", "name": "open_tab",
                 "input": {"tab": "settings", "section": "loading"}}],
            "usage": {"input_tokens": 50, "output_tokens": 9}}
        self.posts = []

    def post_json(self, url, headers, payload, timeout):
        self.posts.append((url, dict(headers), payload))
        return self.reply

    def get_json(self, *a, **k):
        raise AssertionError("no GET")


def make_app(tmp_path, monkeypatch, safety_text, *, env=None, transport=None, user="alice"):
    base = tmp_path / "safety"
    base.mkdir(exist_ok=True)
    (base / "denylist.txt").write_text("zzclient\n", encoding="utf-8")
    (base / "safety.yaml").write_text(safety_text, encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user=user)
    app.state.assist.env = {"ANTHROPIC_API_KEY": SECRET} if env is None else env
    app.state.assist.transport = transport
    return app


@pytest.fixture()
def setup(tmp_path, monkeypatch):
    def build(safety_text=ON, **kw):
        app = make_app(tmp_path, monkeypatch, safety_text, **kw)
        client = TestClient(app, base_url=HOST)
        client.headers.update({"X-Synthgen-Token": TOKEN})
        client.post("/api/projects", data={"name": "Demo", "description": "d"},
                    files={"ddl": ("schema.sql", io.BytesIO(DDL.encode()), "text/plain")})
        return client, app

    return build


def chat(client, text="how do I skip a table when loading", **extra):
    body = {"messages": [{"role": "user", "content": text}], "tab": "settings", **extra}
    return client.post("/api/projects/Demo/assist/chat", json=body)


# --- status ---------------------------------------------------------------------------------


def test_status_is_off_by_default_and_never_shows_the_key(setup):
    client, _ = setup("{}\n")
    body = client.get("/api/assist/status").json()
    assert body["enabled"] is False and body["ready"] is False and "off" in body["reason"]
    assert SECRET not in json.dumps(body)


def test_status_says_when_the_key_is_missing(setup):
    client, _ = setup(ON, env={})
    body = client.get("/api/assist/status").json()
    assert body["enabled"] is True and body["ready"] is False
    assert "ANTHROPIC_API_KEY" in body["reason"] and body["model"] == "claude-test-1"


def test_status_when_ready(setup):
    client, _ = setup()
    body = client.get("/api/assist/status").json()
    assert body["ready"] is True and body["tasks"] == ["ask"]


# --- refusals before any call ---------------------------------------------------------------


def test_off_means_no_outbound_call(setup):
    transport = Transport()
    client, _ = setup("{}\n", transport=transport)
    reply = chat(client)
    assert reply.status_code == 403 and transport.posts == []


def test_enabled_without_a_key_is_a_503_with_the_reason(setup):
    transport = Transport()
    client, _ = setup(ON, env={}, transport=transport)
    reply = chat(client)
    assert reply.status_code == 503 and "ANTHROPIC_API_KEY" in reply.json()["error"]
    assert transport.posts == []


def test_a_denylisted_word_is_refused_and_not_sent(setup):
    transport = Transport()
    client, _ = setup(transport=transport)
    reply = chat(client, "tell me about zzclient")
    assert reply.status_code == 400 and "zzclient" not in reply.text and transport.posts == []


def test_unknown_project_or_config_is_refused(setup):
    client, _ = setup(transport=Transport())
    body = {"messages": [{"role": "user", "content": "hi"}]}
    assert client.post("/api/projects/Nope/assist/chat", json=body).status_code == 404
    assert client.post("/api/projects/Demo/assist/chat",
                       json={**body, "config": "other.yaml"}).status_code == 404


def test_changes_need_the_session_token(setup):
    client, _ = setup(transport=Transport())
    bare = TestClient(client.app, base_url=HOST)
    reply = bare.post("/api/projects/Demo/assist/chat",
                      json={"messages": [{"role": "user", "content": "hi"}]})
    assert reply.status_code == 403


# --- a working call -------------------------------------------------------------------------


def test_a_question_gets_an_answer_citations_and_a_button(setup):
    transport = Transport()
    client, _ = setup(transport=transport)
    reply = chat(client)
    assert reply.status_code == 200
    body = reply.json()
    assert body["reply"] == "Open Settings."
    assert body["actions"] == [{"type": "open_tab",
                                "route": {"tab": "settings", "section": "loading"}}]
    assert [c["id"] for c in body["citations"]] == ["skipping-tables-and-emptying-tables-first"]
    assert body["usage"] == {"input_tokens": 50, "output_tokens": 9}
    assert SECRET not in reply.text
    url, headers, payload = transport.posts[0]
    assert url == "https://api.anthropic.com/v1/messages" and headers["x-api-key"] == SECRET
    assert payload["model"] == "claude-test-1"
    assert "company_contact" in payload["system"]            # names of tables are sent
    assert SECRET not in json.dumps(payload)


def test_nothing_but_the_allowed_kinds_of_text_is_ever_sent(setup, tmp_path):
    transport = Transport()
    client, _ = setup(transport=transport, user="m020682")
    project = tmp_path / "workspace" / "Demo"
    # a canary in a pool item, a sample file, a config comment and the run folder
    pool = make_pool("blurbs", [CANARY + " one", CANARY + " two", CANARY + " three"],
                     {"provider": "anthropic", "model": "m", "created_utc": "2026-01-01T00:00:00Z"})
    (project / "pools").mkdir(exist_ok=True)
    save_pool(pool, project / "pools")
    (project / "samples").mkdir(exist_ok=True)
    (project / "samples" / "note.txt").write_text(CANARY, encoding="utf-8")
    config = project / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8") + f"\n# {CANARY} a comment\n",
                      encoding="utf-8")
    (project / "runs" / "m020682" / "r1" / "data").mkdir(parents=True)
    rows = project / "runs" / "m020682" / "r1" / "data" / "company.csv"
    rows.write_text(CANARY, encoding="utf-8")
    assert chat(client, "what is a text pool").status_code == 200
    sent = json.dumps(transport.posts[0][2], default=str)
    assert CANARY not in sent
    assert "m020682" not in sent and str(tmp_path) not in sent
    assert "AppData" not in sent and "pytest-of" not in sent       # no local paths


def test_the_daily_limit_applies_through_the_api(setup):
    transport = Transport()
    client, _ = setup(ON + "assistant_max_calls_per_day: 1\n", transport=transport)
    assert chat(client).status_code == 200
    second = chat(client)
    assert second.status_code == 429 and "today's limit" in second.json()["error"]
    assert len(transport.posts) == 1


def test_a_failing_service_is_a_clear_502(setup):
    from synthgen.pools.providers import ProviderError

    class Failing(Transport):
        def post_json(self, *a, **k):
            raise ProviderError(f"HTTP 500 from api.anthropic.com: {SECRET}")

    client, _ = setup(transport=Failing())
    reply = chat(client)
    assert reply.status_code == 502 and SECRET not in reply.text
    assert "HTTP 500 from api.anthropic.com" in reply.json()["error"]


def test_the_audit_log_is_in_the_workspace_and_holds_no_text(setup, tmp_path):
    client, _ = setup(transport=Transport())
    chat(client, "a perfectly private question about skipping tables")
    raw = (tmp_path / "workspace" / "assist.log").read_text(encoding="utf-8")
    assert "private" not in raw and "skipping" not in raw
    line = json.loads(raw.splitlines()[0])
    assert line["user"] == "alice" and line["project"] == "Demo" and line["outcome"] == "ok"
    assert line["input_tokens"] == 50 and line["output_tokens"] == 9
