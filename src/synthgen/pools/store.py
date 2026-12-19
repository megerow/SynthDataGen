"""Pool files and the approval registry.

A built pool is stored as ``<name>.<id>.pool.json`` where ``<id>`` is the first 12 hex digits of
the pool's content hash. A pool is only usable once a human has reviewed it and recorded the
approval in ``approved.yaml`` next to it (``synthgen pool approve``). Using a pool re-verifies
its hash against that record, so an edited or swapped file is refused.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from synthgen.safety import SafetySettings

POOL_FORMAT = 1
REGISTRY_NAME = "approved.yaml"


class PoolError(RuntimeError):
    """A pool is missing, unapproved, altered, or fails the leak check."""


@dataclass(frozen=True)
class Pool:
    name: str
    items: tuple[str, ...]
    provenance: dict[str, Any]
    sha256: str

    @property
    def pool_id(self) -> str:
        return self.sha256[:12]

    @property
    def filename(self) -> str:
        return f"{self.name}.{self.pool_id}.pool.json"


def content_hash(name: str, items: tuple[str, ...] | list[str]) -> str:
    blob = json.dumps({"name": name, "items": list(items)}, ensure_ascii=False,
                      separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def make_pool(name: str, items: list[str], provenance: dict[str, Any]) -> Pool:
    return Pool(name, tuple(items), dict(provenance), content_hash(name, items))


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def save_pool(pool: Pool, directory: str | Path) -> Path:
    path = Path(directory) / pool.filename
    doc = {"pool_format": POOL_FORMAT, "name": pool.name, "sha256": pool.sha256,
           "provenance": pool.provenance, "items": list(pool.items)}
    _atomic_write(path, json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    return path


def load_pool(path: str | Path) -> Pool:
    """Load a pool file and verify its recorded hash matches its contents."""
    path = Path(path)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        name, items = doc["name"], tuple(doc["items"])
        recorded = doc["sha256"]
    except (OSError, ValueError, KeyError, TypeError):
        raise PoolError(f"{path.name} is not a readable pool file") from None
    if content_hash(name, items) != recorded:
        raise PoolError(f"{path.name}: contents do not match the recorded hash; the file was "
                        "edited after it was built")
    return Pool(name, items, doc.get("provenance", {}), recorded)


def leak_refs(pool: Pool, safety: SafetySettings) -> list[str]:
    """Distinct denylist/built-in entries that any pool item matches (never the text)."""
    return sorted({hit.ref for item in pool.items for hit in safety.find(item)})


# --- approval registry ----------------------------------------------------


def _registry_path(directory: str | Path) -> Path:
    return Path(directory) / REGISTRY_NAME


def read_registry(directory: str | Path) -> dict[str, dict[str, Any]]:
    path = _registry_path(directory)
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        pools = data.get("pools", {})
        if not isinstance(pools, dict):
            raise ValueError
    except (OSError, yaml.YAMLError, ValueError, AttributeError):
        raise PoolError(f"{path} is not a valid approval registry") from None
    return pools


def approve_pool(pool_file: str | Path, reviewer: str, safety: SafetySettings,
                 note: str = "", now: dt.datetime | None = None) -> dict[str, Any]:
    """Record a reviewer's approval of a pool (after re-checking its hash and leak status)."""
    if not reviewer.strip():
        raise PoolError("a reviewer name is required to approve a pool")
    pool = load_pool(pool_file)
    refs = leak_refs(pool, safety)
    if refs:
        raise PoolError(f"pool refused: items match the safety checks ({', '.join(refs)})")
    directory = Path(pool_file).parent
    registry = read_registry(directory)
    entry = {
        "sha256": pool.sha256,
        "approved_by": reviewer.strip(),
        "approved_utc": (now or dt.datetime.now(dt.UTC)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": note,
        "items": len(pool.items),
        "provider": pool.provenance.get("provider"),
        "model": pool.provenance.get("model"),
    }
    registry[pool.name] = entry
    _atomic_write(_registry_path(directory),
                  yaml.safe_dump({"pools": registry}, sort_keys=True, allow_unicode=True))
    return entry


_POOL_SUFFIX = ".pool.json"


@dataclass(frozen=True)
class DeleteResult:
    name: str
    pool_id: str
    approval_removed: bool


def _parse_pool_filename(path: Path) -> tuple[str, str]:
    """``<name>.<id>.pool.json`` -> (name, id). Works for a damaged file, which cannot be loaded."""
    if not path.name.endswith(_POOL_SUFFIX):
        raise PoolError(f"{path.name} is not a pool file (expected <name>.<id>{_POOL_SUFFIX})")
    name, _, pool_id = path.name[: -len(_POOL_SUFFIX)].rpartition(".")
    if not name or not pool_id:
        raise PoolError(f"{path.name} is not a pool file (expected <name>.<id>{_POOL_SUFFIX})")
    return name, pool_id


def _approved_id(registry: dict[str, dict[str, Any]], name: str) -> str | None:
    entry = registry.get(name)
    return str(entry.get("sha256", ""))[:12] if entry else None


def pool_references(config_texts: dict[str, str], name: str) -> list[str]:
    """Names of the configs with a text column in ``mode: pool`` that uses pool ``name``."""
    found = []
    for config_name, text in sorted(config_texts.items()):
        try:
            doc = yaml.safe_load(text) or {}
            tables = doc.get("tables") or {}
            gens = [col for table in tables.values()
                    for col in (table.get("columns") or {}).values()]
        except (yaml.YAMLError, AttributeError, TypeError):
            continue                      # an unreadable config cannot be shown to use the pool
        if any(isinstance(g, dict) and g.get("generator") == "text" and g.get("mode") == "pool"
               and g.get("pool") == name for g in gens):
            found.append(config_name)
    return found


def delete_blockers(pool_file: str | Path, config_texts: dict[str, str]) -> list[str]:
    """Configs that stop this file being deleted: those using the pool name while this file is
    its approved version. An unapproved or older version is never what a config resolves."""
    path = Path(pool_file)
    name, pool_id = _parse_pool_filename(path)
    if _approved_id(read_registry(path.parent), name) != pool_id:
        return []
    return pool_references(config_texts, name)


def delete_pool(pool_file: str | Path) -> DeleteResult:
    """Remove a pool file and, if it is that pool's approved version, its approval entry.

    The entry goes first (atomically) and the file second, so a failure between the two leaves an
    unapproved file, never an approval that points at nothing. Other versions of the same name
    keep their approval. A damaged pool can be deleted. The caller checks ``delete_blockers``."""
    path = Path(pool_file)
    name, pool_id = _parse_pool_filename(path)
    if not path.is_file():
        raise PoolError(f"{path.name} does not exist")
    registry = read_registry(path.parent)
    removed = _approved_id(registry, name) == pool_id
    if removed:
        del registry[name]
        _atomic_write(_registry_path(path.parent),
                      yaml.safe_dump({"pools": registry}, sort_keys=True, allow_unicode=True))
    path.unlink()
    return DeleteResult(name, pool_id, removed)


def lookup_approved(directory: str | Path, name: str) -> tuple[Path, dict[str, Any]]:
    """The file and registry entry for an approved pool, without loading its contents."""
    entry = read_registry(directory).get(name)
    if entry is None:
        raise PoolError(f"pool {name!r} is not approved (no entry in {directory}/{REGISTRY_NAME})")
    path = Path(directory) / f"{name}.{str(entry['sha256'])[:12]}.pool.json"
    if not path.is_file():
        raise PoolError(f"approved pool file {path.name} is missing from {directory}")
    return path, entry


def load_approved_pool(directory: str | Path, name: str, safety: SafetySettings) -> Pool:
    """Load an approved pool, verifying hash against the approval and re-running the leak check."""
    path, entry = lookup_approved(directory, name)
    pool = load_pool(path)
    if pool.sha256 != entry["sha256"]:
        raise PoolError(f"pool {name!r} does not match its approval (changed after review)")
    refs = leak_refs(pool, safety)
    if refs:
        raise PoolError(f"pool {name!r} now matches the safety checks ({', '.join(refs)}); "
                        "rebuild and re-review it")
    return pool


def usage_record(pool: Pool, entry: dict[str, Any]) -> dict[str, Any]:
    """What the audit manifest records about a pool used in a run."""
    return {
        "name": pool.name, "sha256": pool.sha256, "items": len(pool.items),
        "provider": pool.provenance.get("provider"), "model": pool.provenance.get("model"),
        "model_digest": pool.provenance.get("model_digest"),
        "approved_by": entry.get("approved_by"), "approved_utc": entry.get("approved_utc"),
    }
