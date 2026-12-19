"""The export manifest: one file that says what a documentation export holds.

It names the source, the tool, the scope, a fingerprint of the schema, every file (with its format,
format version and SHA-256), and a map from each stable ID to its current name, so a consumer can
tell which files belong together, whether anything changed, and follow renames between exports.

It holds no timestamp, user, host or path: two exports of the same project, settings and scope give
the same bytes. It holds no descriptions either: only names, IDs and fingerprints.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from synthgen import __version__
from synthgen.docs.dictionary import Dictionary
from synthgen.docs.examples import Example
from synthgen.schema.diff import normalize_check
from synthgen.schema.model import Schema

MANIFEST_VERSION = 1
CONTRACT_VERSION = 1
KIND = "synthgen-docs-export"
MANIFEST_NAME = "manifest.json"
SCHEMA_PATH = Path(__file__).resolve().parents[3] / "schema" / "docs-manifest.schema.json"


@dataclass(frozen=True)
class FileEntry:
    """One file of an export, as the manifest lists it."""
    path: str                    # inside the export, with / separators
    format: str
    format_version: int
    media_type: str
    data: bytes


def schema_fingerprint(schema: Schema) -> str:
    """SHA-256 of the schema's structure written out in a fixed order: tables, columns and their
    types, keys, links, unique constraints and CHECKs (normalized). Whitespace, comments and the
    order of statements in the DDL do not change it."""
    tables = []
    for t in sorted(schema.tables.values(), key=lambda t: t.full_name.casefold()):
        tables.append({
            "name": t.full_name,
            "columns": [[c.name, c.data_type, c.nullable, c.length, c.precision, c.scale,
                         c.identity, c.default] for c in t.columns],
            "primary_key": list(t.primary_key),
            "foreign_keys": sorted([list(fk.columns), fk.ref_table, list(fk.ref_columns),
                                    fk.declared] for fk in t.foreign_keys),
            "unique": sorted([list(u.columns), u.ignore_nulls] for u in t.uniques),
            "checks": sorted(normalize_check(c.expression) for c in t.checks),
        })
    text = json.dumps(tables, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def id_map(d: Dictionary, examples: Iterable[Example] = ()) -> dict[str, dict[str, str]]:
    """Every stable ID in scope and the name it has now."""
    return {
        "tables": {t.id: t.name for t in d.tables},
        "columns": {c.id: f"{t.name}.{c.name}" for t in d.tables for c in t.columns},
        "links": {k.id: f"{k.child}({', '.join(k.columns)}) -> {k.parent}" for k in d.links},
        "examples": {e.id: e.name for e in examples},
    }


def build_manifest(files: Iterable[FileEntry], *, source_id: str, project: str, dialect: str,
                   scope: Mapping[str, object], schema: Schema, d: Dictionary,
                   examples: Iterable[Example] = ()) -> str:
    """The manifest's text (JSON, sorted, one trailing newline)."""
    examples = list(examples)
    doc = {
        "manifest_version": MANIFEST_VERSION,
        "kind": KIND,
        "contract_version": CONTRACT_VERSION,
        "source": {"id": source_id, "name": project, "dialect": dialect},
        "tool": {"name": "synthgen", "version": __version__},
        "schema_fingerprint": schema_fingerprint(schema),
        "scope": {"schema": scope.get("schema"), "around": scope.get("around"),
                  "depth": scope.get("depth"), "tables": [t.id for t in d.tables]},
        "files": [{"path": f.path, "format": f.format, "format_version": f.format_version,
                   "media_type": f.media_type, "sha256": hashlib.sha256(f.data).hexdigest(),
                   "bytes": len(f.data)}
                  for f in sorted(files, key=lambda f: f.path)],
        "ids": id_map(d, examples),
    }
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


_STR = {"type": "string"}
_SHA = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
_NAMES = {"type": "object", "additionalProperties": _STR}

MANIFEST_SCHEMA: dict = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://synthdatagen.invalid/docs-manifest.schema.json",
    "title": "SynthDataGen documentation export manifest",
    "description": ("What a documentation export holds: its source, scope, schema fingerprint, "
                    "files and stable IDs. No timestamp, user, host, path or description."),
    "type": "object",
    "additionalProperties": False,
    "required": ["manifest_version", "kind", "contract_version", "source", "tool",
                 "schema_fingerprint", "scope", "files", "ids"],
    "properties": {
        "manifest_version": {"const": MANIFEST_VERSION},
        "kind": {"const": KIND},
        "contract_version": {"type": "integer", "minimum": 1,
                             "description": "Raised whenever any format in the export changes "
                                            "in a way an existing reader would reject."},
        "source": {"type": "object", "additionalProperties": False,
                   "required": ["id", "name", "dialect"],
                   "properties": {"id": {"type": "string", "pattern": "^[a-z][a-z0-9-]{2,62}$"},
                                  "name": _STR, "dialect": _STR}},
        "tool": {"type": "object", "additionalProperties": False, "required": ["name", "version"],
                 "properties": {"name": {"const": "synthgen"}, "version": _STR}},
        "schema_fingerprint": _SHA,
        "scope": {"type": "object", "additionalProperties": False,
                  "required": ["schema", "around", "depth", "tables"],
                  "properties": {"schema": {"type": ["string", "null"]},
                                 "around": {"type": ["string", "null"]},
                                 "depth": {"type": ["integer", "null"]},
                                 "tables": {"type": "array", "items": _STR}}},
        "files": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["path", "format", "format_version", "media_type", "sha256", "bytes"],
            "properties": {"path": _STR, "format": _STR,
                           "format_version": {"type": "integer", "minimum": 1},
                           "media_type": _STR, "sha256": _SHA,
                           "bytes": {"type": "integer", "minimum": 0}}}},
        "ids": {"type": "object", "additionalProperties": False,
                "required": ["tables", "columns", "links", "examples"],
                "properties": {k: _NAMES for k in ("tables", "columns", "links", "examples")}},
    },
}


def render_schema() -> str:
    """Return the published JSON Schema of the manifest as text."""
    return json.dumps(MANIFEST_SCHEMA, indent=2) + "\n"


def write_published_schema() -> Path:
    """Write the manifest's JSON Schema to ``schema/`` and return its path."""
    SCHEMA_PATH.parent.mkdir(parents=True, exist_ok=True)
    SCHEMA_PATH.write_text(render_schema(), encoding="utf-8", newline="\n")
    return SCHEMA_PATH
