"""Named run settings ("presets"): change how big or how noisy a run is, nothing else.

A preset can scale every table's row count, set exact counts for some tables, replace the seed,
or replace the edge-case rate. It never touches generators, rules, or safety settings, so
choosing a preset cannot change what kind of data is made, only how much. The audit manifest
records the preset and what it changed.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from synthgen.config.loader import Config


class PresetError(ValueError):
    """The named preset does not exist."""


def apply_preset(config: Config, name: str) -> tuple[Config, dict[str, Any]]:
    """The config with the preset applied, and a record of what changed (for the manifest)."""
    preset = config.presets.get(name)
    if preset is None:
        known = ", ".join(sorted(config.presets)) or "none defined"
        raise PresetError(f"unknown preset {name!r} (available: {known})")

    scale = float(preset.get("volume_scale", 1.0))
    volumes: dict[str, int] = {}
    for table in config.schema.tables:
        base = config.volume_for(table)
        volumes[table] = (base if table in config.fixed_rows
                          else 0 if base == 0 else max(1, round(base * scale)))
    volumes.update(preset.get("volumes", {}))

    edge = dict(config.edge_cases)
    if "edge_rate" in preset:
        edge["rate"] = preset["edge_rate"]

    changed = replace(
        config,
        seed=preset.get("seed", config.seed),
        volumes=volumes,
        default_volume=None,
        edge_cases=edge,
    )
    applied: dict[str, Any] = {"name": name, "rows_before": sum(
        config.volume_for(t) for t in config.schema.tables), "rows_after": sum(volumes.values())}
    for key in ("seed", "volume_scale", "volumes", "edge_rate"):
        if key in preset:
            applied[key] = preset[key]
    return changed, applied
