"""Text pools in the web app: list, build, read samples, approve.

Building runs the existing ``synthgen pool build`` command in a subprocess (like every other run),
so the provider key is only ever in the environment of the process that started the app: this
module never reads or returns a key. It only reports whether the variables are set (yes/no).
Seeds are fabricated text: typed into the page or picked from the project, scanned by the leak
check, and never read from outside the project.
"""

from __future__ import annotations

import fnmatch
import math
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

import yaml
from fastapi import FastAPI
from pydantic import BaseModel

from synthgen.pools.models import list_models
from synthgen.pools.providers import PROVIDER_NAMES, ProviderError
from synthgen.pools.spec import FABRICATED_MARKER, MAX_SEED_BYTES, PoolSpecError, load_pool_spec
from synthgen.pools.store import (
    PoolError,
    approve_pool,
    delete_blockers,
    delete_pool,
    load_pool,
    read_registry,
)
from synthgen.safety import load_safety
from synthgen.ui.runs import RunManager
from synthgen.ui.service import Service, UiError

_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
_POOL_ID = re.compile(r"^[0-9a-f]{12}$")
MIN_SEED_EXAMPLES = 3
REVIEW_SAMPLES = 20           # how many samples must be paged through before approving
MAX_PAGE = 50
MODEL_CACHE_SECONDS = 600     # a live model list is reused for ten minutes

# Which environment variables each provider needs. Only their presence is ever reported.
PROVIDER_ENV = {
    "azure_openai": ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY"),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "ollama": (),
}
PROVIDER_LABEL = {
    "azure_openai": "Azure OpenAI (GPT-5x)",
    "anthropic": "Claude API",
    "ollama": "Local Llama 3 (Ollama)",
}
MODEL_HELP = {
    "azure_openai": "the name of your Azure deployment",
    "anthropic": "a Claude model ID",
    "ollama": "an Ollama model tag, such as llama3.1:8b",
}
# The text leaves this machine for these (not for Ollama on this machine).
LEAVES_MACHINE = {"azure_openai": True, "anthropic": True, "ollama": False}


class SeedBody(BaseModel):
    name: str
    text: str
    confirm_fictional: bool = False


class BuildBody(BaseModel):
    name: str
    provider: str
    model: str
    items: int = 5
    instruction: str
    seed_file: str                    # a file name inside <project>/pools/seeds
    min_length: int = 40
    max_length: int = 600


class ApproveBody(BaseModel):
    confirm_read: bool = False
    note: str = ""


def provider_status(env: Any = None) -> list[dict[str, Any]]:
    """Per provider: is it ready (yes/no), what is needed, what may be asked. Never any value."""
    env = os.environ if env is None else env
    safety = load_safety()
    out = []
    for name in PROVIDER_NAMES:
        needs = list(PROVIDER_ENV[name])
        out.append({
            "provider": name, "label": PROVIDER_LABEL[name],
            "ready": all(bool(str(env.get(v, "")).strip()) for v in needs),
            "needs": needs, "model_help": MODEL_HELP[name],
            "model_patterns": list(safety.ollama_model_patterns) if name == "ollama" else [],
            "leaves_machine": LEAVES_MACHINE[name],
        })
    return out


class PoolService:
    def __init__(self, service: Service, runs: RunManager):
        self.service = service
        self.runs = runs
        # (user, project, pool id) -> how many samples that user has paged through
        self._viewed: dict[tuple[str, str, str], int] = {}
        self._lock = threading.Lock()
        # provider -> (when fetched, the list). Only successful live lists are kept.
        self._model_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self.model_env: Any = None          # tests give a fake environment and transport
        self.model_transport: Any = None

    # --- models ----------------------------------------------------------------------------

    def models(self, project: str, provider: str, refresh: bool = False) -> dict[str, Any]:
        """The models to offer in the build form. Never contains a key; a failure is a note."""
        self.service.project(project)                    # the project must exist
        if provider not in PROVIDER_NAMES:
            raise UiError(f"choose one of the approved providers: {', '.join(PROVIDER_NAMES)}")
        now = time.monotonic()
        with self._lock:
            kept = self._model_cache.get(provider)
        if kept and not refresh and now - kept[0] < MODEL_CACHE_SECONDS:
            return kept[1]
        try:
            found = list_models(provider, load_safety(), env=self.model_env,
                                transport=self.model_transport).to_dict()
        except ProviderError as exc:
            raise UiError(str(exc)) from None
        if found["source"] == "live":
            with self._lock:
                self._model_cache[provider] = (now, found)
        return found

    # --- folders ---------------------------------------------------------------------------

    def _pools_dir(self, project: str) -> Path:
        return self.service.project(project).path / "pools"

    def _seeds_dir(self, project: str) -> Path:
        return self._pools_dir(project) / "seeds"

    # --- reading ---------------------------------------------------------------------------

    def limits(self) -> dict[str, Any]:
        safety = load_safety()
        return {"max_items": safety.pool_ui_max_items, "max_requests": safety.pool_ui_max_requests,
                "min_seed_examples": MIN_SEED_EXAMPLES, "review_samples": REVIEW_SAMPLES,
                "default_items": 5}

    def overview(self, project: str) -> dict[str, Any]:
        return {"providers": provider_status(), "limits": self.limits(),
                "pools": self.list_pools(project), "seeds": self.list_seeds(project)}

    def list_pools(self, project: str) -> list[dict[str, Any]]:
        folder = self._pools_dir(project)
        if not folder.is_dir():
            return []
        try:
            registry = read_registry(folder)
        except PoolError:
            registry = {}
        imported = set(((self.service.project(project).manifest.get("imported") or {})
                        .get("pools")) or [])
        out = []
        for path in sorted(folder.glob("*.pool.json")):
            try:
                pool = load_pool(path)
            except PoolError as exc:
                out.append({"file": path.name, "name": path.name, "valid": False,
                            "problem": str(exc)})
                continue
            entry = registry.get(pool.name)
            approved = bool(entry and entry.get("sha256") == pool.sha256)
            out.append({
                "file": path.name, "name": pool.name, "id": pool.pool_id, "valid": True,
                "items": len(pool.items), "provider": pool.provenance.get("provider"),
                "model": pool.provenance.get("model"),
                "built_utc": pool.provenance.get("created_utc"), "approved": approved,
                "imported": pool.name in imported and not approved,
                "approved_by": entry.get("approved_by") if approved else None,
                "approved_utc": entry.get("approved_utc") if approved else None,
                "note": entry.get("note") if approved else None,
            })
        return out

    def list_seeds(self, project: str) -> list[dict[str, Any]]:
        folder = self._seeds_dir(project)
        if not folder.is_dir():
            return []
        out = []
        for path in sorted(folder.glob("*.txt")):
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            examples = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
            marker = any(ln.strip().lower() == FABRICATED_MARKER
                         for ln in text.splitlines()[:5])
            out.append({"file": path.name, "examples": len(examples), "fabricated": marker})
        return out

    # --- seeds -----------------------------------------------------------------------------

    def save_seed(self, project: str, body: SeedBody) -> dict[str, Any]:
        if not _NAME.match(body.name):
            raise UiError("a seed name starts with a letter and uses letters, digits, '-' and "
                          "'_' (at most 64 characters)")
        if not body.confirm_fictional:
            raise UiError("tick the box confirming every example is invented; seeds must never "
                          "contain real names, clients, matters or people")
        lines = [ln.strip() for ln in body.text.splitlines()
                 if ln.strip() and not ln.strip().startswith("#")]
        if len(lines) < MIN_SEED_EXAMPLES:
            raise UiError(f"give at least {MIN_SEED_EXAMPLES} examples, one per line")
        text = "\n".join(lines) + "\n"
        header = (f"{FABRICATED_MARKER}\n# Every line below was invented. Typed in the web app.\n")
        if len((header + text).encode("utf-8")) > MAX_SEED_BYTES:
            raise UiError(f"the seed is larger than {MAX_SEED_BYTES // 1024} KB")
        safety = load_safety()
        refs = sorted({hit.ref for line in lines for hit in safety.find(line)})
        if refs:
            raise UiError("seed refused: examples match the safety checks "
                          f"({', '.join(refs)}). Seeds must be fabricated. Nothing was saved.")
        folder = self._seeds_dir(project)
        target = folder / f"{body.name}.txt"
        if target.exists():
            raise UiError(f"a seed named {body.name!r} already exists; choose another name or "
                          "pick the existing one")
        folder.mkdir(parents=True, exist_ok=True)
        target.write_text(header + text, encoding="utf-8", newline="\n")
        return {"file": target.name, "examples": len(lines)}

    # --- building --------------------------------------------------------------------------

    def start_build(self, project: str, body: BuildBody) -> dict[str, Any]:
        if not _NAME.match(body.name):
            raise UiError("a pool name starts with a letter and uses letters, digits, '-' and "
                          "'_' (at most 64 characters)")
        if body.provider not in PROVIDER_NAMES:
            raise UiError(f"choose one of the approved providers: {', '.join(PROVIDER_NAMES)}")
        status = next(p for p in provider_status() if p["provider"] == body.provider)
        if not status["ready"]:
            raise UiError(f"{status['label']} is not ready: {' and '.join(status['needs'])} must "
                          "be set in the environment the app was started from (a key is never "
                          "typed into this page)")
        safety = load_safety()
        if not 1 <= body.items <= safety.pool_ui_max_items:
            raise UiError(f"items must be between 1 and {safety.pool_ui_max_items} (a locked "
                          "limit set by the owner)")
        if body.provider == "ollama" and not any(
                fnmatch.fnmatchcase(body.model.lower(), p.lower())
                for p in safety.ollama_model_patterns):
            raise UiError(f"model {body.model!r} is not on the locked list of local models "
                          f"({', '.join(safety.ollama_model_patterns)})")
        if not body.model.strip() or len(body.model) > 100:
            raise UiError("enter the model name")
        if len(body.instruction.strip()) < 10:
            raise UiError("describe the text to write (at least a sentence)")
        if not 1 <= body.min_length <= body.max_length <= 5000:
            raise UiError("lengths must satisfy 1 <= minimum <= maximum <= 5000")
        seed_name = Path(body.seed_file).name
        if seed_name != body.seed_file or not seed_name.endswith(".txt"):
            raise UiError("pick one of the project's seed files")
        if self._running_build():
            raise UiError("a pool build is already in progress; wait for it to finish", 429)

        pools_dir = self._pools_dir(project)
        per_request = min(10, body.items)
        max_requests = min(safety.pool_ui_max_requests,
                           max(10, math.ceil(body.items / per_request) * 4))
        spec = {"name": body.name, "provider": body.provider, "model": body.model.strip(),
                "items": body.items, "per_request": per_request, "max_requests": max_requests,
                "min_length": body.min_length, "max_length": body.max_length,
                "seed_file": f"seeds/{seed_name}", "instruction": body.instruction.strip()}
        pools_dir.mkdir(parents=True, exist_ok=True)
        spec_path = pools_dir / f"{body.name}.pool.yaml"
        spec_path.write_text(yaml.safe_dump(spec, sort_keys=False, allow_unicode=True),
                             encoding="utf-8")
        try:
            load_pool_spec(spec_path, safety)         # the seed guard, before anything is sent
        except PoolSpecError as exc:
            raise UiError(str(exc)) from None
        run = self.runs.start_pool_build(project, spec_path, pools_dir)
        return run.meta()

    def _running_build(self) -> bool:
        return any(r.action == "pool_build" and r.status in {"running", "cancelling"}
                   for r in self.runs.runs.values())

    # --- reviewing -------------------------------------------------------------------------

    def _pool_path(self, project: str, pool_id: str) -> Path:
        if not _POOL_ID.match(pool_id):
            raise UiError("no such pool", 404)
        matches = list(self._pools_dir(project).glob(f"*.{pool_id}.pool.json"))
        if not matches:
            raise UiError("no such pool", 404)
        return matches[0]

    def samples(self, project: str, pool_id: str, offset: int, limit: int) -> dict[str, Any]:
        path = self._pool_path(project, pool_id)
        try:
            pool = load_pool(path)
        except PoolError as exc:
            raise UiError(str(exc)) from None
        offset = max(offset, 0)
        limit = max(1, min(limit, MAX_PAGE))
        page = list(pool.items[offset:offset + limit])
        key = (self.service.user, project, pool_id)
        with self._lock:
            self._viewed[key] = max(self._viewed.get(key, 0), min(offset + len(page),
                                                                  len(pool.items)))
            seen = self._viewed[key]
        return {"name": pool.name, "id": pool_id, "total": len(pool.items), "offset": offset,
                "items": page, "seen": seen, "must_see": min(REVIEW_SAMPLES, len(pool.items)),
                "provenance": {k: pool.provenance.get(k) for k in
                               ("provider", "model", "created_utc", "requests")}}

    def approve(self, project: str, pool_id: str, body: ApproveBody) -> dict[str, Any]:
        path = self._pool_path(project, pool_id)
        try:
            pool = load_pool(path)
        except PoolError as exc:
            raise UiError(str(exc)) from None
        if not body.confirm_read:
            raise UiError("tick the statement that you read the samples and found nothing real")
        need = min(REVIEW_SAMPLES, len(pool.items))
        with self._lock:
            seen = self._viewed.get((self.service.user, project, pool_id), 0)
        if seen < need:
            raise UiError(f"read the samples first: you have viewed {seen} of the {need} that "
                          "approval requires")
        try:
            entry = approve_pool(path, self.service.user, load_safety(), body.note.strip()[:300])
        except PoolError as exc:
            raise UiError(str(exc)) from None
        return {"approved": True, "name": pool.name, "by": entry["approved_by"],
                "approved_utc": entry["approved_utc"]}


    # --- deleting --------------------------------------------------------------------------

    def _config_texts(self, project: str) -> dict[str, str]:
        """The project's shared configs and the current user's drafts, as text."""
        proj = self.service.project(project)
        texts: dict[str, str] = {}
        for config in proj.configs:
            draft = proj.draft_path(self.service.user, config)
            for label, path in ((config, proj.config_path(config)),
                                (f"{config} (your draft)", draft)):
                if path.is_file():
                    texts[label] = path.read_text(encoding="utf-8", errors="replace")
        return texts

    def delete(self, project: str, pool_id: str) -> dict[str, Any]:
        path = self._pool_path(project, pool_id)
        name = path.name.removesuffix(f".{pool_id}.pool.json")
        if any(r.action == "pool_build" and r.project == project and r.config == f"{name}.pool.yaml"
               and r.status in {"running", "cancelling"} for r in self.runs.runs.values()):
            raise UiError(f"{name} is being built; wait for the build to finish", 409)
        try:
            blockers = delete_blockers(path, self._config_texts(project))
            if blockers:
                raise UiError(f"{name} is in use by {', '.join(blockers)}. Point those at another "
                              "pool first. Nothing was deleted.", 409)
            result = delete_pool(path)
        except PoolError as exc:
            raise UiError(str(exc)) from None
        with self._lock:
            self._viewed.pop((self.service.user, project, pool_id), None)
        return {"deleted": True, "name": result.name, "approval_removed": result.approval_removed}


def register_pool_routes(app: FastAPI, service: Service, runs: RunManager) -> PoolService:
    pools = PoolService(service, runs)

    @app.get("/api/projects/{name}/pools/models")
    def models(name: str, provider: str, refresh: bool = False) -> dict[str, Any]:
        return pools.models(name, provider, refresh)

    @app.get("/api/projects/{name}/pools")
    def overview(name: str) -> dict[str, Any]:
        return pools.overview(name)

    @app.post("/api/projects/{name}/pools/seed")
    def seed(name: str, body: SeedBody) -> dict[str, Any]:
        return pools.save_seed(name, body)

    @app.post("/api/projects/{name}/pools/build")
    def build(name: str, body: BuildBody) -> dict[str, Any]:
        return pools.start_build(name, body)

    @app.get("/api/projects/{name}/pools/{pool_id}/samples")
    def samples(name: str, pool_id: str, offset: int = 0, limit: int = 20) -> dict[str, Any]:
        return pools.samples(name, pool_id, offset, limit)

    @app.post("/api/projects/{name}/pools/{pool_id}/approve")
    def approve(name: str, pool_id: str, body: ApproveBody) -> dict[str, Any]:
        return pools.approve(name, pool_id, body)

    @app.delete("/api/projects/{name}/pools/{pool_id}")
    def delete(name: str, pool_id: str) -> dict[str, Any]:
        return pools.delete(name, pool_id)

    return pools
