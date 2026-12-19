"""The model lists offered when building a text pool (fake transports; no network)."""

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthgen.pools.models import ANTHROPIC_MODELS_URL, list_models
from synthgen.pools.providers import ProviderError
from synthgen.safety import SafetyError, SafetySettings, load_safety
from synthgen.ui.app import create_app

SECRET = "sk-ant-THIS-MUST-NEVER-APPEAR-123"
ENV = {"ANTHROPIC_API_KEY": SECRET}
TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"
PATENTS = Path(__file__).parent.parent / "examples" / "patents" / "schema.sql"


class Fake:
    """Answers GETs from a queue of replies; an exception in the queue is raised."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def post_json(self, url, headers, payload, timeout):
        raise AssertionError("a model list never POSTs")

    def get_json(self, url, headers, timeout):
        self.calls.append((url, dict(headers)))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def entry(model_id, name=None):
    return {"type": "model", "id": model_id, "display_name": name or model_id}


def settings(**kw):
    return SafetySettings(**{"ollama_model_patterns": ("llama3*",), **kw})


# --- Claude ------------------------------------------------------------------------------


def test_claude_models_keep_the_apis_order_and_labels():
    fake = Fake({"data": [entry("claude-b", "Claude B"), entry("claude-a")], "has_more": False})
    got = list_models("anthropic", settings(), env=ENV, transport=fake)
    assert [(m.id, m.label) for m in got.models] == [("claude-b", "Claude B"),
                                                     ("claude-a", "claude-a")]
    assert got.source == "live" and got.note == ""
    url, headers = fake.calls[0]
    assert url.startswith(ANTHROPIC_MODELS_URL + "?")
    assert "limit=1000" in url
    assert "lifecycle[]=active" in url          # the live API rejects plain "lifecycle" (400)
    assert "lifecycle=active" not in url
    assert headers["x-api-key"] == SECRET and "anthropic-version" in headers


def test_claude_models_follow_the_pages():
    fake = Fake({"data": [entry("m1")], "has_more": True, "last_id": "m1"},
                {"data": [entry("m2")], "has_more": False})
    got = list_models("anthropic", settings(), env=ENV, transport=fake)
    assert [m.id for m in got.models] == ["m1", "m2"]
    assert "after_id=m1" in fake.calls[1][0]


def test_a_refused_key_header_is_retried_once_as_a_bearer_token():
    fake = Fake(ProviderError("HTTP 401 from api.anthropic.com: nope"),
                {"data": [entry("claude-a")], "has_more": False})
    got = list_models("anthropic", settings(), env=ENV, transport=fake)
    assert [m.id for m in got.models] == ["claude-a"]
    assert "x-api-key" in fake.calls[0][1]
    assert fake.calls[1][1]["Authorization"] == f"Bearer {SECRET}"
    assert "x-api-key" not in fake.calls[1][1]


def test_another_error_is_not_retried_and_the_note_has_no_key_and_no_server_text():
    fake = Fake(ProviderError(f"HTTP 500 from api.anthropic.com: oops {SECRET}"))
    got = list_models("anthropic", settings(), env=ENV, transport=fake)
    assert got.models == () and got.source == "none"
    assert "HTTP 500 from api.anthropic.com" in got.note
    assert SECRET not in got.note and "oops" not in got.note
    assert len(fake.calls) == 1


def test_no_key_means_no_call():
    fake = Fake()
    got = list_models("anthropic", settings(), env={}, transport=fake)
    assert got.models == () and "ANTHROPIC_API_KEY is not set" in got.note
    assert fake.calls == []


def test_an_unexpected_reply_is_a_note_not_a_crash():
    got = list_models("anthropic", settings(), env=ENV, transport=Fake({"oops": 1}))
    assert got.models == () and "unexpected response" in got.note


def test_an_empty_list_is_a_note():
    got = list_models("anthropic", settings(), env=ENV,
                      transport=Fake({"data": [], "has_more": False}))
    assert got.models == () and "no models" in got.note


# --- Ollama ------------------------------------------------------------------------------


def test_ollama_lists_only_installed_models_matching_the_locked_patterns():
    fake = Fake({"models": [{"name": "qwen2:7b"}, {"name": "llama3.1:8b"},
                            {"name": "llama3:latest", "model": "llama3:latest"}]})
    got = list_models("ollama", settings(), env={}, transport=fake)
    assert [m.id for m in got.models] == ["llama3.1:8b", "llama3:latest"]
    assert got.source == "live"
    assert fake.calls[0][0] == "http://127.0.0.1:11434/api/tags"


def test_ollama_that_is_not_loopback_is_never_asked():
    fake = Fake()
    got = list_models("ollama", settings(), env={"OLLAMA_HOST_URL": "http://10.1.2.3:11434"},
                      transport=fake)
    assert got.models == () and "not a loopback address" in got.note
    assert fake.calls == []


def test_ollama_down_is_a_note():
    fake = Fake(ProviderError("cannot reach 127.0.0.1: refused"))
    got = list_models("ollama", settings(), env={}, transport=fake)
    assert got.models == () and "Could not list local models" in got.note


def test_ollama_with_nothing_allowed_installed_says_so():
    got = list_models("ollama", settings(), env={}, transport=Fake({"models": [{"name": "qwen2"}]}))
    assert got.models == () and "llama3*" in got.note


# --- Azure -------------------------------------------------------------------------------


def test_azure_offers_the_locked_deployment_names_without_any_call():
    fake = Fake()
    got = list_models("azure_openai", settings(azure_deployments=("gpt5-dev", "gpt5-prod")),
                      env={}, transport=fake)
    assert [m.id for m in got.models] == ["gpt5-dev", "gpt5-prod"] and got.source == "locked"
    assert fake.calls == []


def test_azure_with_no_locked_names_asks_the_person_to_type_one():
    got = list_models("azure_openai", settings(), env={}, transport=Fake())
    assert got.models == () and "type the name" in got.note


def test_an_unknown_provider_is_refused():
    with pytest.raises(ProviderError):
        list_models("openai", settings(), env={}, transport=Fake())


# --- the locked setting --------------------------------------------------------------------


def write_safety(tmp_path, monkeypatch, text):
    base = tmp_path / "safety"
    base.mkdir(exist_ok=True)
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(text, encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))


def test_the_locked_deployment_names_are_read_and_checked(tmp_path, monkeypatch):
    write_safety(tmp_path, monkeypatch, "azure_openai_deployments: [gpt5-dev, gpt-5.1_prod]\n")
    assert load_safety().azure_deployments == ("gpt5-dev", "gpt-5.1_prod")
    write_safety(tmp_path, monkeypatch, "{}\n")
    assert load_safety().azure_deployments == ()
    for bad in ("[a b]", "[\"x*\"]", "[1]", "gpt5", "[\"../x\"]"):
        write_safety(tmp_path, monkeypatch, f"azure_openai_deployments: {bad}\n")
        with pytest.raises(SafetyError, match="azure_openai_deployments"):
            load_safety()


# --- the API -------------------------------------------------------------------------------


@pytest.fixture()
def api(tmp_path, monkeypatch):
    write_safety(tmp_path, monkeypatch,
                 "ollama_model_patterns: ['llama3*']\nazure_openai_deployments: [gpt5-dev]\n")
    app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user="alice")
    with TestClient(app, base_url=HOST) as client:
        client.headers.update({"X-Synthgen-Token": TOKEN})
        client.post("/api/projects", data={"name": "Patents", "description": "d"},
                    files={"ddl": ("schema.sql", io.BytesIO(PATENTS.read_bytes()), "text/plain")})
        yield client, app.state.pools


def get(client, provider, refresh=False):
    suffix = "&refresh=true" if refresh else ""
    return client.get(f"/api/projects/Patents/pools/models?provider={provider}{suffix}")


def test_the_api_lists_models_and_never_returns_the_key(api):
    client, pools = api
    pools.model_env = ENV
    pools.model_transport = Fake({"data": [entry("claude-a", "Claude A")], "has_more": False})
    reply = get(client, "anthropic")
    assert reply.status_code == 200
    body = reply.json()
    assert body["models"] == [{"id": "claude-a", "label": "Claude A"}] and body["source"] == "live"
    assert SECRET not in reply.text


def test_a_live_list_is_cached_until_refreshed(api):
    client, pools = api
    pools.model_env = ENV
    fake = Fake({"data": [entry("one")], "has_more": False},
                {"data": [entry("two")], "has_more": False})
    pools.model_transport = fake
    assert get(client, "anthropic").json()["models"][0]["id"] == "one"
    assert get(client, "anthropic").json()["models"][0]["id"] == "one"
    assert len(fake.calls) == 1
    assert get(client, "anthropic", refresh=True).json()["models"][0]["id"] == "two"
    assert len(fake.calls) == 2


def test_a_failure_is_not_cached_so_a_retry_works(api):
    client, pools = api
    pools.model_env = ENV
    pools.model_transport = Fake(ProviderError("HTTP 503 from api.anthropic.com: busy"),
                                 {"data": [entry("ok")], "has_more": False})
    assert get(client, "anthropic").json()["models"] == []
    assert get(client, "anthropic").json()["models"][0]["id"] == "ok"


def test_azure_names_come_from_the_locked_settings(api):
    client, _ = api
    body = get(client, "azure_openai").json()
    assert [m["id"] for m in body["models"]] == ["gpt5-dev"] and body["source"] == "locked"


def test_ollama_through_the_api_uses_the_locked_patterns(api):
    client, pools = api
    pools.model_env = {}
    pools.model_transport = Fake({"models": [{"name": "llama3.2:3b"}, {"name": "phi3"}]})
    assert [m["id"] for m in get(client, "ollama").json()["models"]] == ["llama3.2:3b"]


def test_an_unknown_provider_or_project_is_refused(api):
    client, _ = api
    assert get(client, "openai").status_code == 400
    assert client.get("/api/projects/Nope/pools/models?provider=anthropic").status_code == 404
