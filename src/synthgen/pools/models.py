"""The models a person can choose when building a text pool.

* **Claude API:** the API's own model list (``GET /v1/models``), using the key from the
  environment. Only the key travels, in a header: no seed text, no project data, and no model is
  run, so this is not an LLM call.
* **Local Ollama:** the models installed on this machine (``GET /api/tags``, loopback only),
  limited to the locked allowed-model patterns.
* **Azure OpenAI:** the deployment names the owner lists in the locked settings. A key and an
  endpoint cannot list deployments, so no call is made.

A list that cannot be fetched is not an error for the person: the form falls back to typing a
model, and the note says why in one line. The key is never put in a note.
"""

from __future__ import annotations

import fnmatch
import os
import re
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass

from synthgen.pools.providers import (
    ANTHROPIC_URL,
    ANTHROPIC_VERSION,
    OLLAMA_DEFAULT_URL,
    PROVIDER_NAMES,
    ProviderError,
    Transport,
    UrllibTransport,
    is_loopback_host,
)
from synthgen.safety import SafetySettings

ANTHROPIC_MODELS_URL = ANTHROPIC_URL.rsplit("/", 1)[0] + "/models"
MAX_PAGES = 5            # a list of 1000 per page; more than this is not expected
MAX_MODELS = 500
LIST_TIMEOUT = 15.0      # a drop-down must not hang the form
_STATUS = re.compile(r"^(HTTP \d{3} from [^\s:]+)")


@dataclass(frozen=True)
class ModelChoice:
    id: str
    label: str


@dataclass(frozen=True)
class ModelList:
    provider: str
    models: tuple[ModelChoice, ...] = ()
    source: str = "none"          # "live", "locked" or "none"
    note: str = ""                # one line for the person; never contains a key

    def to_dict(self) -> dict:
        return {"provider": self.provider, "source": self.source, "note": self.note,
                "models": [{"id": m.id, "label": m.label} for m in self.models]}


def _short(exc: Exception) -> str:
    """The first part of a provider error (``HTTP 401 from host``), without the server's text."""
    text = str(exc)
    found = _STATUS.match(text)
    if found:
        return found.group(1)
    return text.split(":", 1)[0][:120]


def list_models(provider: str, safety: SafetySettings, *, env: Mapping[str, str] | None = None,
                transport: Transport | None = None, base_url: str | None = None) -> ModelList:
    if provider not in PROVIDER_NAMES:
        raise ProviderError(f"choose one of the approved providers: {', '.join(PROVIDER_NAMES)}")
    env = os.environ if env is None else env
    transport = transport or UrllibTransport()
    if provider == "azure_openai":
        return _azure(safety)
    if provider == "ollama":
        return _ollama(safety, env, transport, base_url)
    return _anthropic(env, transport)


def _azure(safety: SafetySettings) -> ModelList:
    names = tuple(ModelChoice(n, n) for n in safety.azure_deployments)
    if names:
        return ModelList("azure_openai", names, "locked")
    return ModelList("azure_openai", (), "none",
                     "No deployment names are listed in the locked settings; type the name of "
                     "your Azure deployment.")


def _ollama(safety: SafetySettings, env: Mapping[str, str], transport: Transport,
            base_url: str | None) -> ModelList:
    url = base_url or env.get("OLLAMA_HOST_URL") or OLLAMA_DEFAULT_URL
    parsed = urllib.parse.urlparse(url if "//" in url else f"http://{url}")
    host = parsed.hostname or ""
    if not is_loopback_host(host, safety.ollama_extra_hosts):
        return ModelList("ollama", (), "none",
                         f"Ollama host {host!r} is not a loopback address, so it is not queried.")
    try:
        reply = transport.get_json(f"{parsed.scheme}://{parsed.netloc}/api/tags", {}, LIST_TIMEOUT)
    except ProviderError as exc:
        return ModelList("ollama", (), "none",
                         f"Could not list local models ({_short(exc)}). Type the model tag.")
    found: list[ModelChoice] = []
    for entry in reply.get("models", []) if isinstance(reply, dict) else []:
        name = (entry.get("name") or entry.get("model")) if isinstance(entry, dict) else None
        if isinstance(name, str) and any(fnmatch.fnmatchcase(name.lower(), p.lower())
                                         for p in safety.ollama_model_patterns):
            found.append(ModelChoice(name, name))
    found.sort(key=lambda m: m.id)
    if found:
        return ModelList("ollama", tuple(found), "live")
    return ModelList("ollama", (), "none",
                     "No installed model matches the allowed patterns "
                     f"({', '.join(safety.ollama_model_patterns) or 'none'}).")


def _anthropic(env: Mapping[str, str], transport: Transport) -> ModelList:
    key = str(env.get("ANTHROPIC_API_KEY", "")).strip()
    if not key:
        return ModelList("anthropic", (), "none",
                         "ANTHROPIC_API_KEY is not set where the app runs; type a model ID.")
    host = urllib.parse.urlparse(ANTHROPIC_MODELS_URL).hostname or "api.anthropic.com"
    schemes = (("x-api-key", key), ("Authorization", f"Bearer {key}"))
    last_error: ProviderError | None = None
    for header, value in schemes:
        try:
            return _anthropic_pages(
                transport, {header: value, "anthropic-version": ANTHROPIC_VERSION})
        except ProviderError as exc:
            last_error = exc
            if not str(exc).startswith("HTTP 401"):
                break                      # only a refused key is worth trying the other header for
    return ModelList("anthropic", (), "none",
                     f"Could not list Claude models "
                     f"({_short(last_error) if last_error else host}). Type a model ID.")


def _anthropic_pages(transport: Transport, headers: dict[str, str]) -> ModelList:
    models: list[ModelChoice] = []
    after: str | None = None
    for _ in range(MAX_PAGES):
        # The API names its array parameter ``lifecycle[]``; plain ``lifecycle`` is a 400.
        query = "limit=1000&lifecycle[]=active"
        if after:
            query += "&after_id=" + urllib.parse.quote(after, safe="")
        reply = transport.get_json(f"{ANTHROPIC_MODELS_URL}?{query}", headers, LIST_TIMEOUT)
        if not isinstance(reply, dict) or not isinstance(reply.get("data"), list):
            raise ProviderError("unexpected response shape from the Claude API")
        for entry in reply["data"]:
            if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                label = entry.get("display_name")
                models.append(ModelChoice(entry["id"], label if isinstance(label, str) and label
                                          else entry["id"]))
        after = reply.get("last_id") if reply.get("has_more") else None
        if not after or len(models) >= MAX_MODELS:
            break
    if not models:
        return ModelList("anthropic", (), "none",
                         "The Claude API returned no models; type a model ID.")
    return ModelList("anthropic", tuple(models[:MAX_MODELS]), "live")

