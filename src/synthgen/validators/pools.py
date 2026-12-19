"""Pool provenance validator: every pool used must still match its recorded approval."""

from __future__ import annotations

from synthgen.engine import Dataset
from synthgen.pools.store import PoolError, load_approved_pool
from synthgen.safety import SafetySettings
from synthgen.validators.base import Finding

NAME = "pools"


def validate_pools(dataset: Dataset, safety: SafetySettings) -> list[Finding]:
    findings: list[Finding] = []
    directory = dataset.config.path.parent / "pools"
    for used in dataset.pools:
        name = used["name"]
        try:
            pool = load_approved_pool(directory, name, safety)
        except PoolError as exc:
            findings.append(Finding(NAME, "error", f"pool {name!r}: {exc}"))
            continue
        if pool.sha256 != used["sha256"]:
            findings.append(Finding(NAME, "error",
                                    f"pool {name!r} changed since this dataset was generated"))
    return findings
