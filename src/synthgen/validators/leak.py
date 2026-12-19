"""Leak check: no generated text may match the denylist or look like a real identifier.

A hit is an *error* that fails the run. Findings name the table, column, row, and the denylist
entry (file and line, or the built-in rule) but never the term or the cell value, because the
denylist contains real names that must not be copied into logs or screens.
"""

from __future__ import annotations

from pathlib import Path

from synthgen.engine import Dataset
from synthgen.safety import SafetySettings, safety_for
from synthgen.validators.base import Collector, Finding

NAME = "leak"


def validate_leaks(dataset: Dataset, settings: SafetySettings | None = None) -> list[Finding]:
    settings = settings or safety_for(dataset.config)
    found = Collector(NAME)
    for table_name, data in dataset.tables.items():
        for i, row in enumerate(data.rows, start=1):
            for column in data.columns:
                value = row.get(column)
                if not isinstance(value, str) or not value:
                    continue
                for hit in settings.find(value):
                    found.add("error", f"matches {_describe(hit.ref)}", table_name, column, i)
    return found.findings()


def _describe(ref: str) -> str:
    if ref.startswith("builtin:"):
        return f"built-in rule {ref.removeprefix('builtin:')}"
    return f"denylist entry {ref}"


def describe_source(settings: SafetySettings) -> dict[str, object]:
    """Non-sensitive description of the safety settings in force (for the audit manifest)."""
    return {
        "default_source": settings.is_default_source,
        "denylist_fingerprint": settings.fingerprint,
        "denylist_entries": settings.entry_count,
        "denylist_files": [Path(s).name for s in settings.sources],
    }
