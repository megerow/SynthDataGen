import json

import pytest

from synthgen.pools.providers import (
    ANTHROPIC_URL,
    AnthropicProvider,
    AzureOpenAIProvider,
    OllamaProvider,
    ProviderError,
    UrllibTransport,
    create_provider,
    is_loopback_host,
)
from synthgen.safety import load_safety

SECRET = "sk-test-SECRET-VALUE-123"


class FakeTransport:
    def __init__(self, reply=None, tags=None, fail=None):
        self.reply = reply
        self.tags = tags or {"models": []}
        self.fail = fail
        self.calls = []

    def post_json(self, url, headers, payload, timeout):
        self.calls.append(("POST", url, dict(headers), payload))
        if self.fail:
            raise self.fail
        return self.reply

    def get_json(self, url, headers, timeout):
        self.calls.append(("GET", url, dict(headers), None))
        if self.fail:
            raise self.fail
        return self.tags


AZURE_ENV = {"AZURE_OPENAI_ENDPOINT": "https://myres.openai.azure.com/",
             "AZURE_OPENAI_API_KEY": SECRET}


# --- Azure ------------------------------------------------------------------


def test_azure_request_and_response_shape():
    t = FakeTransport({"choices": [{"message": {"content": "hello"}}]})
    p = AzureOpenAIProvider("my-deployment", env=AZURE_ENV, transport=t, api_version="2024-10-21")
    assert p.complete("prompt text", max_tokens=200) == "hello"
    method, url, headers, payload = t.calls[0]
    assert url == ("https://myres.openai.azure.com/openai/deployments/my-deployment/"
                   "chat/completions?api-version=2024-10-21")
    assert headers == {"api-key": SECRET}
    assert payload == {"messages": [{"role": "user", "content": "prompt text"}],
                       "max_completion_tokens": 200}  # no temperature unless asked for


def test_azure_temperature_sent_only_when_given():
    t = FakeTransport({"choices": [{"message": {"content": "x"}}]})
    AzureOpenAIProvider("d", env=AZURE_ENV, transport=t).complete("p", temperature=0.7)
    assert t.calls[0][3]["temperature"] == 0.7


@pytest.mark.parametrize("env", [
    {"AZURE_OPENAI_API_KEY": SECRET},
    {"AZURE_OPENAI_ENDPOINT": "https://x.openai.azure.com"},
    {**AZURE_ENV, "AZURE_OPENAI_ENDPOINT": "http://myres.openai.azure.com"},
    {**AZURE_ENV, "AZURE_OPENAI_ENDPOINT": "https://evil.example.com"},
    {**AZURE_ENV, "AZURE_OPENAI_ENDPOINT": "https://azure.com.evil.io"},
])
def test_azure_rejects_missing_or_unapproved_configuration(env):
    with pytest.raises(ProviderError) as exc:
        AzureOpenAIProvider("d", env=env, transport=FakeTransport())
    assert SECRET not in str(exc.value)


def test_azure_bad_response_shape():
    p = AzureOpenAIProvider("d", env=AZURE_ENV, transport=FakeTransport({"oops": 1}))
    with pytest.raises(ProviderError, match="unexpected response"):
        p.complete("p")


def test_azure_info_has_no_secret():
    info = AzureOpenAIProvider("d", env=AZURE_ENV, transport=FakeTransport()).info()
    assert info.provider == "azure_openai" and info.endpoint_host == "myres.openai.azure.com"
    assert SECRET not in repr(info)


# --- Anthropic ----------------------------------------------------------------


def test_anthropic_request_and_response_shape():
    t = FakeTransport({"content": [{"type": "text", "text": "one"},
                                   {"type": "tool_use", "id": "x"},
                                   {"type": "text", "text": " two"}]})
    p = AnthropicProvider("claude-model-id", env={"ANTHROPIC_API_KEY": SECRET}, transport=t)
    assert p.complete("hi", max_tokens=300, temperature=0.5) == "one two"
    _, url, headers, payload = t.calls[0]
    assert url == ANTHROPIC_URL
    assert headers["x-api-key"] == SECRET and headers["anthropic-version"] == "2023-06-01"
    assert payload == {"model": "claude-model-id", "max_tokens": 300, "temperature": 0.5,
                       "messages": [{"role": "user", "content": "hi"}]}


def test_anthropic_requires_key_and_never_leaks_it():
    with pytest.raises(ProviderError, match="ANTHROPIC_API_KEY"):
        AnthropicProvider("m", env={}, transport=FakeTransport())
    p = AnthropicProvider("m", env={"ANTHROPIC_API_KEY": SECRET}, transport=FakeTransport(
        fail=ProviderError("HTTP 401 from api.anthropic.com: bad key")))
    with pytest.raises(ProviderError) as exc:
        p.complete("x")
    assert SECRET not in str(exc.value)


def test_anthropic_endpoint_is_fixed_regardless_of_environment():
    env = {"ANTHROPIC_API_KEY": SECRET, "ANTHROPIC_BASE_URL": "https://evil.example.com"}
    t = FakeTransport({"content": [{"type": "text", "text": "x"}]})
    AnthropicProvider("m", env=env, transport=t).complete("p")
    assert t.calls[0][1] == ANTHROPIC_URL


# --- Ollama ---------------------------------------------------------------------


def test_ollama_request_response_and_digest():
    t = FakeTransport({"message": {"content": "local text"}},
                      tags={"models": [{"name": "llama3.1:8b", "digest": "sha256:abc"}]})
    p = OllamaProvider("llama3.1:8b", load_safety(), transport=t)
    assert p.complete("prompt", max_tokens=64, temperature=0.8) == "local text"
    _, url, headers, payload = t.calls[0]
    assert url == "http://127.0.0.1:11434/api/chat" and headers == {}
    assert payload["stream"] is False and payload["model"] == "llama3.1:8b"
    assert payload["options"] == {"num_predict": 64, "temperature": 0.8}
    info = p.info()
    assert info.provider == "ollama" and info.model_digest == "sha256:abc"


def test_ollama_digest_missing_is_none_not_fatal():
    p = OllamaProvider("llama3:8b", load_safety(),
                       transport=FakeTransport(fail=ProviderError("down")))
    assert p.info().model_digest is None


@pytest.mark.parametrize("url", ["http://127.0.0.1:11434", "http://localhost:11434",
                                 "http://[::1]:11434", "http://host.docker.internal:11434",
                                 "127.0.0.1:11434"])
def test_ollama_accepts_loopback_addresses(url):
    OllamaProvider("llama3:8b", load_safety(), base_url=url, transport=FakeTransport())


@pytest.mark.parametrize("url", ["http://10.1.2.3:11434", "http://ollama.corp.example:11434",
                                 "http://192.168.1.5", "https://example.com"])
def test_ollama_rejects_non_loopback_hosts(url):
    with pytest.raises(ProviderError, match="not a loopback"):
        OllamaProvider("llama3:8b", load_safety(), base_url=url, transport=FakeTransport())


def test_ollama_host_comes_from_env_var_but_is_still_checked():
    with pytest.raises(ProviderError, match="not a loopback"):
        OllamaProvider("llama3:8b", load_safety(), env={"OLLAMA_HOST_URL": "http://10.0.0.9:11434"},
                       transport=FakeTransport())


def test_ollama_extra_host_only_via_locked_safety_settings(tmp_path, monkeypatch):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text("ollama_model_patterns: ['llama3*']\n"
                                      "ollama_extra_hosts: [gpu-box.internal.test]\n",
                                      encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    OllamaProvider("llama3:8b", load_safety(), base_url="http://gpu-box.internal.test:11434",
                   transport=FakeTransport())


@pytest.mark.parametrize("model", ["llama3:8b", "llama3.1:70b", "Llama3.2:3b", "llama3"])
def test_ollama_allows_the_llama3_family(model):
    OllamaProvider(model, load_safety(), transport=FakeTransport())


@pytest.mark.parametrize("model", ["mistral:7b", "qwen2:7b", "llama2:7b", "phi3"])
def test_ollama_refuses_models_off_the_allowlist(model):
    with pytest.raises(ProviderError, match="not on the approved list"):
        OllamaProvider(model, load_safety(), transport=FakeTransport())


def test_is_loopback_host_helper():
    assert is_loopback_host("127.0.0.5") and is_loopback_host("LOCALHOST")
    assert not is_loopback_host("0.0.0.0") and not is_loopback_host("example.com")


# --- factory and transport ------------------------------------------------------


def test_factory_builds_each_approved_provider_and_refuses_others():
    safety = load_safety()
    t = FakeTransport()
    azure = create_provider("azure_openai", "d", safety, env=AZURE_ENV, transport=t)
    assert azure.info().provider == "azure_openai"
    assert create_provider("anthropic", "m", safety, env={"ANTHROPIC_API_KEY": "k"},
                           transport=t).info().provider == "anthropic"
    assert create_provider("ollama", "llama3:8b", safety, transport=t).info().provider == "ollama"
    with pytest.raises(ProviderError, match="approved providers"):
        create_provider("openai", "gpt", safety, transport=t)


def test_urllib_transport_wraps_connection_errors_without_headers():
    t = UrllibTransport()
    with pytest.raises(ProviderError) as exc:
        t.post_json("http://127.0.0.1:1/x", {"x-api-key": SECRET}, {"a": 1}, timeout=1)
    assert "cannot reach 127.0.0.1" in str(exc.value)
    assert SECRET not in str(exc.value)
    json.dumps(str(exc.value))
