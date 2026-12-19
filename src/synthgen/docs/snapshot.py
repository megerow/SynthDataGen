"""What the last documentation export named: each table's and column's stable ID and a hash of each
table's structure, kept in the project as ``docs-export-ids.json``.

A tool that loaded an export (an MCP server, say) keys what it knows by these IDs. When a table or
column is later renamed in the DDL, its ID changes with its name unless the old ID is pinned in the
settings. The hints compare the schema with this snapshot to say so, and to say which tables marked
reviewed have changed since. It holds names, IDs and hashes only: no descriptions, no values.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from synthgen.docs.dictionary import build_dictionary
from synthgen.fsutil import atomic_write_text
from synthgen.schema.diff import normalize_check
from synthgen.schema.model import Schema, Table

NAME = "docs-export-ids.json"
VERSION = 1


def _hash(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def table_shape(table: Table) -> str:
    """A hash of a table's structure without its own name: columns and types, keys, links, unique
    constraints and CHECKs. Two tables with the same shape look like one renamed."""
    return _hash({
        "columns": [[c.name.lower(), c.data_type.lower(), c.nullable] for c in table.columns],
        "primary_key": [c.lower() for c in table.primary_key],
        "foreign_keys": sorted([[c.lower() for c in fk.columns], fk.ref_table.lower()]
                               for fk in table.foreign_keys),
        "unique": sorted([c.lower() for c in u.columns] for u in table.uniques),
        "checks": sorted(normalize_check(c.expression) for c in table.checks),
    })


def make_snapshot(schema: Schema, data: dict, source_id: str) -> dict[str, Any]:
    """The IDs and table shapes of the whole schema (an export's scope never changes IDs)."""
    d = build_dictionary(schema, data)
    by_name = {t.full_name: t for t in schema.tables.values()}
    tables = {}
    for t in d.tables:
        table = by_name[t.name]
        tables[t.id] = {"name": t.name, "shape": table_shape(table),
                        "columns": {c.id: {"name": c.name, "type": c.data_type.lower()}
                                    for c in t.columns}}
    return {"version": VERSION, "source_id": source_id, "tables": tables}


def write_snapshot(project_dir: Path, snapshot: dict[str, Any]) -> None:
    atomic_write_text(project_dir / NAME, json.dumps(snapshot, indent=2, sort_keys=True) + "\n")


def read_snapshot(project_dir: Path) -> dict[str, Any] | None:
    """The last export's snapshot, or None when there is none or it is unreadable."""
    try:
        snap = json.loads((project_dir / NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(snap, dict) or snap.get("version") != VERSION or \
            not isinstance(snap.get("tables"), dict):
        return None
    return snap
