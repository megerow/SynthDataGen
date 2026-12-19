"""Pool specs and the seed guard.

A pool spec is a small YAML file describing one text pool to build. Seed examples are the only
text that ever reaches an LLM, so the guard is strict:

* the seed file must live inside the spec's root directory (no absolute paths, no ``..``,
  no symlink escapes), be a ``.txt`` file under 64 KB, and
* carry a ``# fabricated: true`` line near the top (the author's explicit statement that every
  example is invented), and
* pass the leak check against the denylist (a hit refuses the seeds without echoing them).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jsonschema
import yaml

from synthgen.pools.providers import PROVIDER_NAMES
from synthgen.safety import SafetySettings

MAX_SEED_BYTES = 64 * 1024
FABRICATED_MARKER = "# fabricated: true"


class PoolSpecError(ValueError):
    """The spec or its seed file is invalid or refused by the seed guard."""


_SCHEMA = {
    "type": "object",
    "required": ["name", "provider", "model", "items", "seed_file", "instruction"],
    "additionalProperties": False,
    "properties": {
        "name": {"type": "string", "pattern": r"^[A-Za-z][A-Za-z0-9_-]{0,63}$"},
        "provider": {"enum": list(PROVIDER_NAMES)},
        "model": {"type": "string", "minLength": 1},
        "items": {"type": "integer", "minimum": 1, "maximum": 100000},
        "per_request": {"type": "integer", "minimum": 1, "maximum": 100, "default": 10},
        "max_requests": {"type": "integer", "minimum": 1, "maximum": 5000, "default": 200},
        "temperature": {"type": "number", "minimum": 0, "maximum": 2},
        "max_tokens": {"type": "integer", "minimum": 16, "maximum": 8192, "default": 1500},
        "min_length": {"type": "integer", "minimum": 1, "default": 15},
        "max_length": {"type": "integer", "minimum": 1, "default": 600},
        "seed_file": {"type": "string", "minLength": 1},
        "seed_examples_per_request": {"type": "integer", "minimum": 1, "maximum": 20,
                                      "default": 6},
        "instruction": {"type": "string", "minLength": 10},
        "provider_options": {"type": "object", "additionalProperties": {"type": "string"}},
    },
}


@dataclass(frozen=True)
class PoolSpec:
    name: str
    provider: str
    model: str
    items: int
    instruction: str
    seeds: tuple[str, ...]
    spec_sha256: str
    seed_sha256: str
    per_request: int = 10
    max_requests: int = 200
    temperature: float | None = None
    max_tokens: int = 1500
    min_length: int = 15
    max_length: int = 600
    seed_examples_per_request: int = 6
    provider_options: dict[str, str] = field(default_factory=dict)


def load_pool_spec(path: str | Path, safety: SafetySettings, root: str | Path | None = None
                   ) -> PoolSpec:
    path = Path(path)
    root_dir = Path(root).resolve() if root else path.resolve().parent
    try:
        raw = path.read_bytes()
        data = yaml.safe_load(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise PoolSpecError(f"cannot read pool spec {path.name}: {exc}") from None
    if not isinstance(data, dict):
        raise PoolSpecError(f"{path.name}: pool spec must be a mapping")

    problems = sorted(jsonschema.Draft202012Validator(_SCHEMA).iter_errors(data),
                      key=lambda e: list(map(str, e.absolute_path)))
    if problems:
        first = problems[0]
        where = ".".join(str(p) for p in first.absolute_path) or "spec"
        raise PoolSpecError(f"{path.name}: {where}: {first.message}")
    if data.get("min_length", 15) > data.get("max_length", 600):
        raise PoolSpecError(f"{path.name}: min_length must not exceed max_length")

    seeds, seed_hash = _load_seeds(root_dir, path.resolve().parent, data["seed_file"], safety)
    return PoolSpec(
        name=data["name"], provider=data["provider"], model=data["model"], items=data["items"],
        instruction=data["instruction"].strip(), seeds=seeds,
        spec_sha256=hashlib.sha256(raw).hexdigest(), seed_sha256=seed_hash,
        per_request=data.get("per_request", 10), max_requests=data.get("max_requests", 200),
        temperature=data.get("temperature"), max_tokens=data.get("max_tokens", 1500),
        min_length=data.get("min_length", 15), max_length=data.get("max_length", 600),
        seed_examples_per_request=data.get("seed_examples_per_request", 6),
        provider_options=dict(data.get("provider_options", {})),
    )


def _load_seeds(root: Path, spec_dir: Path, name: str, safety: SafetySettings
                ) -> tuple[tuple[str, ...], str]:
    candidate = Path(name)
    if candidate.is_absolute():
        raise PoolSpecError("seed_file must be a relative path inside the project")
    resolved = (spec_dir / candidate).resolve()
    if not resolved.is_relative_to(root):
        raise PoolSpecError("seed_file must stay inside the project directory (no '..' or links "
                            "that leave it)")
    if resolved.suffix.lower() != ".txt":
        raise PoolSpecError("seed_file must be a .txt file")
    try:
        size = resolved.stat().st_size
    except OSError:
        raise PoolSpecError(f"seed file {name!r} not found") from None
    if size > MAX_SEED_BYTES:
        raise PoolSpecError(f"seed file is larger than {MAX_SEED_BYTES // 1024} KB")

    data = resolved.read_bytes()
    text = data.decode("utf-8-sig", errors="replace")
    lines = text.splitlines()
    if not any(line.strip().lower() == FABRICATED_MARKER for line in lines[:5]):
        raise PoolSpecError(
            f"seed file must declare {FABRICATED_MARKER!r} in its first lines, confirming every "
            "example is invented"
        )
    seeds = tuple(line.strip() for line in lines if line.strip() and not line.startswith("#"))
    if not seeds:
        raise PoolSpecError("seed file has no examples")
    bad = sorted({hit.ref for s in seeds for hit in safety.find(s)})
    if bad:
        raise PoolSpecError("seed file refused: examples match the safety checks "
                            f"({', '.join(bad)}). Seeds must be fabricated.")
    return seeds, hashlib.sha256(data).hexdigest()


def spec_summary(spec: PoolSpec) -> dict[str, Any]:
    return {"name": spec.name, "provider": spec.provider, "model": spec.model,
            "items": spec.items, "seeds": len(spec.seeds)}
