"""Audit manifest: a JSON record of how a dataset was produced.

It lets anyone answer "what produced this data, and was it checked?" and reproduce it (same
seed, config, generator version, and pool versions give the same ``dataset_sha256``). It holds
no data values and no denylist terms: findings are summarized as messages that already omit them.
"""

from __future__ import annotations

import datetime as dt
import getpass
import hashlib
import json
import os
import platform
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any

from synthgen import __version__
from synthgen.engine import Dataset
from synthgen.safety import SafetySettings
from synthgen.validators import ValidationReport
from synthgen.validators.leak import describe_source

MANIFEST_VERSION = 1
MAX_FINDINGS_RECORDED = 100
ENV_IMAGE_VERSION = "SYNTHGEN_IMAGE_VERSION"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dt.datetime | dt.date):
        return value.isoformat()
    if isinstance(value, bytes):
        return "sha256:" + hashlib.sha256(value).hexdigest()   # compact and stable
    raise TypeError(f"cannot serialize {type(value).__name__}")


def dataset_fingerprint(dataset: Dataset) -> str:
    """Stable hash of every value in the dataset, in plan order."""
    digest = hashlib.sha256()
    for table_plan in dataset.plan:
        data = dataset.tables[table_plan.table]
        digest.update(json.dumps([data.name, data.columns]).encode("utf-8") + b"\n")
        for row in data.rows:
            line = json.dumps([row[c] for c in data.columns], default=_json_default,
                              ensure_ascii=True, separators=(",", ":"))
            digest.update(line.encode("ascii") + b"\n")
    return digest.hexdigest()


def build_manifest(dataset: Dataset, report: ValidationReport, safety: SafetySettings, *,
                   preset: dict[str, Any] | None = None,
                   pools: list[dict[str, Any]] | None = None,
                   now: dt.datetime | None = None) -> dict[str, Any]:
    config = dataset.config
    edge_by_kind: dict[str, int] = {}
    for (_, _, kind), n in dataset.edge_cases.items():
        edge_by_kind[kind] = edge_by_kind.get(kind, 0) + n

    try:
        user: str | None = getpass.getuser()
    except Exception:  # noqa: BLE001  (no login name available in some containers)
        user = None

    return {
        "manifest_version": MANIFEST_VERSION,
        "created_utc": (now or dt.datetime.now(dt.UTC)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "user": user,
        "tool": {
            "name": "synthgen",
            "version": __version__,
            "image_version": os.environ.get(ENV_IMAGE_VERSION),
            "python": platform.python_version(),
        },
        "config": {
            "file": config.path.name,
            "sha256": _sha256_file(config.path),
            "ddl_sha256": _sha256_file(config.ddl_path),
            **({"added_ddl_sha256": hashlib.sha256(config.ddl_extra.encode("utf-8")).hexdigest()}
               if config.ddl_extra else {}),
            "seed": config.seed,
        },
        "preset": preset if preset is not None else dataset.preset,
        "safety": describe_source(safety),
        "pools": pools if pools is not None else list(dataset.pools),
        "packs": list(config.pack_info),
        "lists": [parsed.describe() for parsed in config.lists.values()],
        "row_counts": dataset.row_counts(),
        "edge_cases": {"total": sum(edge_by_kind.values()), "by_kind": edge_by_kind},
        "schema_warnings": list(dataset.warnings),
        "validation": {
            "passed": report.passed,
            "summary": report.summary(),
            "findings": [str(f) for f in report.findings[:MAX_FINDINGS_RECORDED]],
            "findings_truncated": len(report.findings) > MAX_FINDINGS_RECORDED,
        },
        "dataset_sha256": dataset_fingerprint(dataset),
        "target": None,  # set by record_target() when the dataset is loaded
    }


def record_target(manifest: dict[str, Any], kind: str, **details: Any) -> None:
    """Note where a dataset was loaded (e.g. kind="sqlite", path=...; kind="sqlserver")."""
    manifest["target"] = {"type": kind, **details}


def write_manifest(manifest: dict[str, Any], path: str | Path) -> Path:
    """Write atomically so a shared-drive reader never sees a half-written file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return path
