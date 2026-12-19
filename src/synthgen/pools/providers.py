"""LLM providers used *only* by ``synthgen pool build`` (never by normal generation runs).

Three approved providers: Azure OpenAI, the Anthropic API, and a local Ollama server. Rules:

* Credentials come from environment variables only, and are never logged or put in errors.
* Endpoints are fixed or validated (Anthropic's is fixed, Azure must be an https azure.com
  host, Ollama must be loopback unless the locked safety settings allow another host), so a
  stray environment variable cannot send prompts to an unapproved service.
* Ollama may only use models matching the locked safety settings' allowlist.
* Prompts contain fabricated seed text and instructions only (enforced by the pool builder).

The adapters speak each service's documented REST API through an injectable transport, so
they are unit-tested with fakes. They have not been exercised against the live services here.
"""

from __future__ import annotations

import fnmatch
import ipaddress
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from synthgen.safety import SafetySettings

DEFAULT_TIMEOUT = 120.0
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
AZURE_DEFAULT_API_VERSION = "2024-10-21"  # configurable; confirm the version your GPT-5x supports
OLLAMA_DEFAULT_URL = "http://127.0.0.1:11434"
_LOOPBACK_NAMES = {"localhost", "host.docker.internal"}  # the latter is the container-to-host alias


class ProviderError(RuntimeError):
    """A provider is misconfigured or a request failed. Messages never contain credentials."""


# --- transport ------------------------------------------------------------


class Transport(Protocol):
    def post_json(self, url: str, headers: Mapping[str, str], payload: dict,
                  timeout: float) -> dict: ...

    def get_json(self, url: str, headers: Mapping[str, str], timeout: float) -> dict: ...


class UrllibTransport:
    """Plain standard-library HTTP. Error text never includes request headers."""

    def post_json(self, url, headers, payload, timeout=DEFAULT_TIMEOUT):
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(url, data=body, method="POST",
                                         headers={"Content-Type": "application/json", **headers})
        return self._send(request, timeout)

    def get_json(self, url, headers, timeout=DEFAULT_TIMEOUT):
        return self._send(urllib.request.Request(url, headers=dict(headers)), timeout)

    @staticmethod
    def _send(request: urllib.request.Request, timeout: float) -> dict:
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            host = _host(request.full_url)
            raise ProviderError(f"HTTP {exc.code} from {host}: {detail}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderError(f"cannot reach {_host(request.full_url)}: {exc}") from None
        except json.JSONDecodeError:
            raise ProviderError(f"{_host(request.full_url)} returned a non-JSON response") from None


def _host(url: str) -> str:
    return urllib.parse.urlparse(url).hostname or "?"


# --- provider interface ---------------------------------------------------


@dataclass(frozen=True)
class ProviderInfo:
    provider: str
    model: str
    endpoint_host: str
    model_digest: str | None = None
    api_version: str | None = None


class Provider(ABC):
    @abstractmethod
    def info(self) -> ProviderInfo:
        """What produced the text (recorded in pool provenance)."""

    @abstractmethod
    def complete(self, prompt: str, *, max_tokens: int = 1024,
                 temperature: float | None = None) -> str:
        """Return the model's text reply to ``prompt``."""


def _require_env(env: Mapping[str, str], name: str, why: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise ProviderError(f"environment variable {name} is not set ({why})")
    return value


# --- Azure OpenAI ---------------------------------------------------------


class AzureOpenAIProvider(Provider):
    """Chat completions on an Azure OpenAI deployment. ``model`` is the deployment name."""

    def __init__(self, model: str, *, env: Mapping[str, str] | None = None,
                 transport: Transport | None = None, api_version: str | None = None):
        env = os.environ if env is None else env
        endpoint = _require_env(env, "AZURE_OPENAI_ENDPOINT", "the resource endpoint")
        self._key = _require_env(env, "AZURE_OPENAI_API_KEY", "the resource key")
        parsed = urllib.parse.urlparse(endpoint)
        host = parsed.hostname or ""
        if parsed.scheme != "https" or not host.endswith(".azure.com"):
            raise ProviderError("AZURE_OPENAI_ENDPOINT must be an https *.azure.com address")
        self.model = model
        self.host = host
        self.api_version = api_version or AZURE_DEFAULT_API_VERSION
        self._url = (f"https://{host}/openai/deployments/{urllib.parse.quote(model)}"
                     f"/chat/completions?api-version={urllib.parse.quote(self.api_version)}")
        self._transport = transport or UrllibTransport()

    def info(self) -> ProviderInfo:
        return ProviderInfo("azure_openai", self.model, self.host, api_version=self.api_version)

    def complete(self, prompt, *, max_tokens=1024, temperature=None):
        payload: dict[str, Any] = {
            "messages": [{"role": "user", "content": prompt}],
            "max_completion_tokens": max_tokens,
        }
        if temperature is not None:  # some models only accept their default temperature
            payload["temperature"] = temperature
        reply = self._transport.post_json(self._url, {"api-key": self._key}, payload,
                                          DEFAULT_TIMEOUT)
        try:
            return reply["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            raise ProviderError("unexpected response shape from Azure OpenAI") from None


# --- Anthropic ------------------------------------------------------------


class AnthropicProvider(Provider):
    """Anthropic Messages API at its fixed public endpoint."""

    def __init__(self, model: str, *, env: Mapping[str, str] | None = None,
                 transport: Transport | None = None):
        env = os.environ if env is None else env
        self._key = _require_env(env, "ANTHROPIC_API_KEY", "the API key")
        self.model = model
        self._transport = transport or UrllibTransport()

    def info(self) -> ProviderInfo:
        return ProviderInfo("anthropic", self.model, _host(ANTHROPIC_URL),
                            api_version=ANTHROPIC_VERSION)

    def complete(self, prompt, *, max_tokens=1024, temperature=None):
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        if temperature is not None:
            payload["temperature"] = temperature
        headers = {"x-api-key": self._key, "anthropic-version": ANTHROPIC_VERSION}
        reply = self._transport.post_json(ANTHROPIC_URL, headers, payload, DEFAULT_TIMEOUT)
        try:
            blocks = reply["content"]
            return "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        except (KeyError, TypeError, AttributeError):
            raise ProviderError("unexpected response shape from the Anthropic API") from None


# --- Ollama (local) -------------------------------------------------------


def is_loopback_host(host: str, extra_allowed: tuple[str, ...] = ()) -> bool:
    host = host.strip().lower().strip("[]")
    if host in _LOOPBACK_NAMES or host in {h.lower() for h in extra_allowed}:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class OllamaProvider(Provider):
    """A local Ollama server. Loopback only; models limited by the locked allowlist."""

    def __init__(self, model: str, safety: SafetySettings, *, base_url: str | None = None,
                 env: Mapping[str, str] | None = None, transport: Transport | None = None):
        env = os.environ if env is None else env
        url = base_url or env.get("OLLAMA_HOST_URL") or OLLAMA_DEFAULT_URL
        parsed = urllib.parse.urlparse(url if "//" in url else f"http://{url}")
        host = parsed.hostname or ""
        if not is_loopback_host(host, safety.ollama_extra_hosts):
            raise ProviderError(
                f"Ollama host {host!r} is not a loopback address; prompts must not leave this "
                "machine (a host can only be allowed through the locked safety settings)"
            )
        if not any(fnmatch.fnmatchcase(model.lower(), pat.lower())
                   for pat in safety.ollama_model_patterns):
            approved = ", ".join(safety.ollama_model_patterns)
            raise ProviderError(f"model {model!r} is not on the approved list ({approved})")
        self.model = model
        self.host = host
        self._base = f"{parsed.scheme}://{parsed.netloc}"
        self._transport = transport or UrllibTransport()

    def info(self) -> ProviderInfo:
        return ProviderInfo("ollama", self.model, self.host, model_digest=self._digest())

    def _digest(self) -> str | None:
        try:
            tags = self._transport.get_json(f"{self._base}/api/tags", {}, DEFAULT_TIMEOUT)
        except ProviderError:
            return None
        for entry in tags.get("models", []):
            if self.model in (entry.get("name"), entry.get("model")):
                return entry.get("digest")
        return None

    def complete(self, prompt, *, max_tokens=1024, temperature=None):
        options: dict[str, Any] = {"num_predict": max_tokens}
        if temperature is not None:
            options["temperature"] = temperature
        payload = {"model": self.model, "stream": False, "options": options,
                   "messages": [{"role": "user", "content": prompt}]}
        reply = self._transport.post_json(f"{self._base}/api/chat", {}, payload, DEFAULT_TIMEOUT)
        try:
            return reply["message"]["content"] or ""
        except (KeyError, TypeError):
            raise ProviderError("unexpected response shape from Ollama") from None


# --- factory --------------------------------------------------------------

PROVIDER_NAMES = ("azure_openai", "anthropic", "ollama")


def create_provider(name: str, model: str, safety: SafetySettings, *,
                    env: Mapping[str, str] | None = None, transport: Transport | None = None,
                    **options: Any) -> Provider:
    if name == "azure_openai":
        return AzureOpenAIProvider(model, env=env, transport=transport,
                                   api_version=options.get("api_version"))
    if name == "anthropic":
        return AnthropicProvider(model, env=env, transport=transport)
    if name == "ollama":
        return OllamaProvider(model, safety, base_url=options.get("base_url"), env=env,
                              transport=transport)
    approved = ", ".join(PROVIDER_NAMES)
    raise ProviderError(f"unknown provider {name!r}; approved providers: {approved}")
