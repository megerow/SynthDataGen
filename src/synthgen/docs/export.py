"""Documentation exports: scope, leak check, and the files for each format.

Used by the web app's Documentation tab and by ``synthgen docs``, so both make the same files.
No web framework here.

Everything works from names, types, keys, what the DDL states, generator names and numbers, and
the descriptions people wrote. Descriptions are checked against the locked denylist before they
are saved and again before any file is made (a hand-edited config could skip the first check); a
hit is reported by place, never by the term.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from synthgen.docs import examples as docs_examples
from synthgen.docs.dictionary import Dictionary, allowed_text, build_dictionary
from synthgen.docs.examples import Example
from synthgen.docs.ids import SOURCE_ID, default_source_id
from synthgen.docs.llm_context import SCHEMA_VERSION, to_llm_json, to_llm_markdown
from synthgen.docs.ontology import OntologyError, build_ontology
from synthgen.docs.render import to_csv, to_html, to_markdown, to_xlsx
from synthgen.erd import MAX_ENTITIES, ErdError, build_erd, select_tables
from synthgen.fsutil import read_script
from synthgen.safety import SafetySettings
from synthgen.schema import parse_ddl
from synthgen.schema.declared import apply_declared_fks, declared_shape_ok
from synthgen.schema.model import Schema

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TEXT = "; charset=utf-8"
# format -> (media type, file name suffix)
FORMATS: dict[str, tuple[str, str]] = {
    "md": ("text/markdown" + TEXT, "data-model.md"),
    "csv": ("text/csv" + TEXT, "data-dictionary.csv"),
    "xlsx": (XLSX, "data-dictionary.xlsx"),
    "html": ("text/html" + TEXT, "data-model.html"),
    "ttl": ("text/turtle" + TEXT, "ontology-draft.ttl"),
    "llm-md": ("text/markdown" + TEXT, "schema-context.md"),
    "llm-json": ("application/json" + TEXT, "schema-context.json"),
}
# format -> version of what it holds; any change a reader would reject raises it (and the contract)
FORMAT_VERSIONS: dict[str, int] = {
    "md": 2, "csv": 2, "xlsx": 2, "html": 2, "ttl": 2, "llm-md": SCHEMA_VERSION,
    "llm-json": SCHEMA_VERSION,
}
MAX_SVG = 4 * 1024 * 1024
_CSS_HREF = re.compile(r"^https?://[^\s\"'<>]+/static/docs-print\.css$")


class DocsError(ValueError):
    """A request that cannot be served (shown to the person as is)."""


def _mapping(value: Any) -> dict:
    """Return ``value`` if it is a dict, otherwise an empty dict."""
    return value if isinstance(value, dict) else {}


def description_leaks(data: Any, settings: SafetySettings) -> list[str]:
    """Where a description or label matches the denylist or a built-in rule (places, not terms)."""
    found = []
    for tname, overlay in _mapping(_mapping(data).get("tables")).items():
        overlay = _mapping(overlay)
        for key in ("description", "label"):
            if isinstance(overlay.get(key), str) and settings.find(overlay[key]):
                found.append(f"the {key} of table {tname}")
        for cname, note in _mapping(overlay.get("column_docs")).items():
            for key in ("description", "label"):
                text = _mapping(note).get(key)
                if isinstance(text, str) and settings.find(text):
                    found.append(f"the {key} of column {tname}.{cname}")
    found += _schema_text_leaks(data, settings)
    return found


def _schema_text_leaks(data: Any, settings: SafetySettings) -> list[str]:
    """Where a table or column name, or a text default, typed in the schema builder is blocked."""
    added = _mapping(_mapping(_mapping(data).get("schema")).get("added"))
    found = []
    specs = [(f"table {tname}", tname, _mapping(spec).get("columns"))
             for tname, spec in _mapping(added.get("tables")).items()]
    specs += [(f"the added columns of {tname}", None, cols)
              for tname, cols in _mapping(added.get("columns")).items()]
    for where, tname, columns in specs:
        if tname is not None and settings.find(tname):
            found.append(f"the name of {where}")
        for column in columns if isinstance(columns, list) else []:
            column = _mapping(column)
            name, default = column.get("name"), column.get("default")
            if isinstance(name, str) and settings.find(name):
                found.append(f"a column name in {where}")
            if isinstance(default, str) and settings.find(default):
                found.append(f"the default of column {name} in {where}")
    return found


def check_descriptions(data: Any, settings: SafetySettings) -> None:
    """Raise DocsError, naming the places but never the terms, if any description is blocked."""
    hits = description_leaks(data, settings)
    if hits:
        shown = ", ".join(hits[:5]) + (f" and {len(hits) - 5} more" if len(hits) > 5 else "")
        raise DocsError(f"{shown} matches the blocked-terms list or looks like a real identifier. "
                        "Use fictional wording only; reword and try again.")


def fact_leaks(d: Dictionary, settings: SafetySettings) -> list[str]:
    """Where text the DDL states (CHECK values and predicates) matches the leak check."""
    found = []
    for table in d.tables:
        for check in table.checks:
            if settings.find(check):
                found.append(f"a CHECK on {table.name}")
        for col in table.columns:
            if col.allowed_values and settings.find(allowed_text(col)):
                found.append(f"the allowed values of {table.name}.{col.name}")
    return found


def _slug(text: str) -> str:
    """Return ``text`` as a short lower-case ASCII word usable in a file name."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "project"


def coverage(d: Dictionary) -> dict[str, int]:
    """Count the tables and columns in the dictionary and how many have a description."""
    columns = [c for t in d.tables for c in t.columns]
    return {"tables": len(d.tables), "tables_described": sum(1 for t in d.tables if t.description),
            "columns": len(columns), "columns_described": sum(1 for c in columns if c.description)}


_coverage = coverage                                  # older name


def scope(schema: Schema, *, schema_name: str | None, around: str | None, depth: int) -> list[str]:
    """Return the sorted full names of the tables chosen by the schema or neighbourhood filters."""
    try:
        return select_tables(schema, schema_name=schema_name, around=around, depth=depth)
    except ErdError as exc:
        raise DocsError(str(exc)) from None


def make_file(fmt: str, schema: Schema, data: dict, project: str, chosen: list[str],
              settings: SafetySettings, *, svg: str | None = None,
              css_href: str | None = None, adopted: dict | None = None, source_id: str = "",
              include_generation: bool = False,
              examples: Sequence[Example] = ()) -> tuple[bytes, str, str]:
    """Make one downloadable file.

    Args:
        fmt: One of the keys of FORMATS.
        schema: The parsed DDL with declared links applied.
        data: The raw config (this user's draft when there is one).
        project: The project's name, used in titles and file names.
        chosen: Full names of the tables in scope.
        settings: The locked safety settings, used to check descriptions and LLM packs.
        svg: The drawn diagram, embedded in the ``html`` format only.
        css_href: Link a stylesheet instead of carrying one (the print page); must be this
            server's ``/static/docs-print.css``.
        adopted: The shared settings when ``data`` is a draft (a reviewed mark counts only there).
        source_id: The project's source ID, named in the LLM pack.
        include_generation: Say in the LLM pack how each column is generated.
        examples: Checked example queries in scope, for the LLM pack.

    Returns:
        The content, its media type and a file name.

    Raises:
        DocsError: If the format, SVG or stylesheet address is not allowed, or text is blocked.
    """
    if fmt not in FORMATS:
        raise DocsError(f"format must be one of: {', '.join(FORMATS)}")
    if svg is not None and len(svg) > MAX_SVG:
        raise DocsError("the diagram is too large to include")
    if css_href is not None and not _CSS_HREF.match(css_href):
        raise DocsError("the stylesheet address is not allowed")
    check_descriptions(data, settings)
    d = build_dictionary(schema, data, tables=chosen, adopted=adopted)
    leaks = fact_leaks(d, settings)
    if leaks:
        raise DocsError(f"{leaks[0]} matches the blocked-terms list or looks like a real "
                        "identifier, so nothing was made; check the DDL")
    title = f"{project} data model" if project else "Data model"
    if fmt == "md":
        erd = "" if len(chosen) > MAX_ENTITIES else build_erd(schema, tables=chosen)
        body = to_markdown(d, erd, title=title)
    elif fmt == "csv":
        body = to_csv(d)
    elif fmt == "xlsx":
        content = to_xlsx(d)
        return content, FORMATS[fmt][0], f"{_slug(project)}-{FORMATS[fmt][1]}"
    elif fmt == "html":
        body = to_html(d, svg, title=title, css_href=css_href)
    elif fmt == "ttl":
        try:
            body = build_ontology(d, project=project, source_id=source_id)
        except OntologyError as exc:
            raise DocsError(str(exc)) from None
    else:
        body = (to_llm_markdown if fmt == "llm-md" else to_llm_json)(
            d, project=project, source_id=source_id, include_generation=include_generation,
            examples=examples)
        if settings.find(body):
            raise DocsError("the schema context matches the blocked-terms list or looks like a "
                            "real identifier, so it was not made; check table and column names")
    return body.encode("utf-8"), FORMATS[fmt][0], f"{_slug(project)}-{FORMATS[fmt][1]}"


# --- inputs from a config file (the command line) ---------------------------------------------


def schema_for_docs(ddl_text: str, data: dict) -> Schema:
    """The schema as the Documentation tab shows it: the DDL, what the settings add, the links
    they declare, and without what they leave out. Bad shapes are ignored (the config check
    reports them)."""
    from synthgen import exclusion
    from synthgen.schema.additions import add_from_settings  # here: config imports it too

    schema = parse_ddl(ddl_text)
    if not data:
        return schema
    add_from_settings(schema, data)
    declared = (_mapping(data.get("schema")).get("declared_fks")) or []
    if isinstance(declared, list):
        apply_declared_fks(schema, [d for d in declared if declared_shape_ok(d)])
    return exclusion.for_screens(schema, data)


@dataclass
class Inputs:
    """Everything one export is made from."""
    schema: Schema
    data: dict
    project: str
    source_id: str
    project_dir: Path
    adopted: dict | None = None
    examples: list[Example] = field(default_factory=list)
    problems: list[docs_examples.Problem] = field(default_factory=list)


def _read_yaml(path: Path) -> dict:
    """A YAML file as a dict, or {} when it is missing, unreadable or not a mapping."""
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _project_dir(config_path: Path) -> tuple[Path, Path | None]:
    """The project folder a config belongs to, and the shared config when ``config_path`` is a
    user's draft (``<project>/drafts/<user>/<config>``)."""
    folder = config_path.parent
    if folder.parent.name == "drafts" and (folder.parent.parent / "project.yaml").is_file():
        project = folder.parent.parent
        return project, project / config_path.name
    return folder, None


def inputs_for_config(config_path: Path, settings: SafetySettings | None = None) -> Inputs:
    """Read a config file (shared or a draft) and its project the way the web app does.

    Raises:
        DocsError: If the config or its DDL cannot be read.
    """
    config_path = Path(config_path).resolve()
    data = _read_yaml(config_path)
    if not data:
        raise DocsError(f"{config_path.name} is not a readable YAML config")
    project_dir, shared = _project_dir(config_path)
    ddl = _mapping(data.get("schema")).get("ddl")
    if not isinstance(ddl, str):
        raise DocsError(f"{config_path.name} names no schema.ddl file")
    ddl_path = (config_path.parent / ddl).resolve()
    if shared is not None and not ddl_path.is_file():
        ddl_path = (project_dir / ddl).resolve()        # a draft names the project's DDL
    try:
        ddl_text = read_script(ddl_path)
    except OSError:
        raise DocsError(f"the DDL file {ddl!r} cannot be read") from None
    meta = _read_yaml(project_dir / "project.yaml")
    project = str(meta.get("name") or project_dir.name)
    source_id = meta.get("source_id")
    if not (isinstance(source_id, str) and SOURCE_ID.match(source_id)):
        source_id = default_source_id(project)
    adopted = _read_yaml(shared) if shared is not None else None
    schema = schema_for_docs(ddl_text, data)
    found = docs_examples.load(project_dir, schema, settings)
    return Inputs(schema, data, project, source_id, project_dir, adopted, found.examples,
                  found.problems)


def build_files(inputs: Inputs, formats: Sequence[str], chosen: list[str],
                settings: SafetySettings, *, include_generation: bool = False
                ) -> dict[str, tuple[bytes, str]]:
    """Make each format for the tables ``chosen``: format -> (content, media type).

    Raises:
        DocsError: If any one is refused (nothing is returned then).
    """
    in_scope = docs_examples.in_scope(inputs.examples, chosen)
    out = {}
    for fmt in formats:
        content, media, _ = make_file(fmt, inputs.schema, inputs.data, inputs.project, chosen,
                                      settings, adopted=inputs.adopted,
                                      source_id=inputs.source_id,
                                      include_generation=include_generation, examples=in_scope)
        out[fmt] = (content, media)
    return out


def file_name(project: str, fmt: str) -> str:
    """The file name a format is saved under, as the web app names its downloads."""
    return f"{_slug(project)}-{FORMATS[fmt][1]}"


# --- a whole export: every file, the example queries, the schemas and the manifest ----------------

# format -> where it sits in an export (a folder written by `synthgen docs --out`, or the zip)
LAYOUT: dict[str, str] = {
    "llm-json": "pack/schema-context.json",
    "llm-md": "pack/schema-context.md",
    "csv": "dictionary/data-dictionary.csv",
    "xlsx": "dictionary/data-dictionary.xlsx",
    "md": "model/data-model.md",
    "html": "model/data-model.html",
    "ttl": "ontology/ontology.ttl",
}
QUERY_MEDIA = "application/sql" + TEXT
JSON_MEDIA = "application/schema+json" + TEXT


@dataclass
class Export:
    """A whole export: path -> bytes (``manifest.json`` included), plus what to report."""
    files: dict[str, bytes]
    coverage: dict[str, int]
    examples: int


def assemble(inputs: Inputs, chosen: list[str], settings: SafetySettings, *,
             formats: Sequence[str] = tuple(LAYOUT), include_generation: bool = False,
             scope_args: dict[str, Any] | None = None) -> Export:
    """Make every file of an export and its manifest.

    Raises:
        DocsError: If any file is refused, or the manifest matches the leak check.
    """
    from synthgen.docs import llm_context, manifest

    made = build_files(inputs, formats, chosen, settings, include_generation=include_generation)
    in_scope = docs_examples.in_scope(inputs.examples, chosen)
    entries = [manifest.FileEntry(LAYOUT[fmt], fmt, FORMAT_VERSIONS[fmt], media, content)
               for fmt, (content, media) in made.items()]
    for ex in in_scope:
        path = inputs.project_dir / docs_examples.QUERY_DIR / f"{ex.name}.sql"
        try:
            data = path.read_bytes()
        except OSError:
            raise DocsError(f"example query {ex.name} cannot be read") from None
        if hashlib.sha256(data).hexdigest() != ex.sha256 or \
                settings.find(data.decode("utf-8", errors="replace")):
            raise DocsError(f"example query {ex.name} changed while the export was made, or "
                            "matches the blocked-terms list; nothing was made")
        entries.append(manifest.FileEntry(f"queries/{ex.name}.sql", "query", 1, QUERY_MEDIA,
                                          data))
    entries.append(manifest.FileEntry("schemas/llm-context.schema.json", "json-schema", 1,
                                      JSON_MEDIA, llm_context.render_schema().encode("utf-8")))
    entries.append(manifest.FileEntry("schemas/docs-manifest.schema.json", "json-schema", 1,
                                      JSON_MEDIA, manifest.render_schema().encode("utf-8")))
    d = build_dictionary(inputs.schema, inputs.data, tables=chosen, adopted=inputs.adopted)
    text = manifest.build_manifest(
        entries, source_id=inputs.source_id, project=inputs.project, dialect="T-SQL",
        scope=scope_args or {}, schema=inputs.schema, d=d, examples=in_scope)
    if settings.find(text):
        raise DocsError("the manifest matches the blocked-terms list or looks like a real "
                        "identifier, so nothing was made; check the project and table names")
    files = {e.path: e.data for e in entries}
    files[manifest.MANIFEST_NAME] = text.encode("utf-8")
    return Export(files, coverage(d), len(in_scope))


def export_config(config_path: Path, settings: SafetySettings, *, formats: Sequence[str] = (),
                  schema_name: str | None = None, around: str | None = None, depth: int = 1,
                  include_generation: bool = False) -> tuple[Inputs, Export]:
    """Read a config, choose its tables and make the whole export, as both `synthgen docs` and the
    web app do (so they give the same bytes for the same files).

    Raises:
        DocsError: If the config cannot be read, the scope is unknown or a file is refused.
    """
    inputs = inputs_for_config(config_path, settings)
    chosen = scope(inputs.schema, schema_name=schema_name, around=around, depth=depth)
    made = assemble(inputs, chosen, settings, formats=list(formats) or list(LAYOUT),
                    include_generation=include_generation,
                    scope_args={"schema": schema_name, "around": around,
                                "depth": depth if around else None})
    return inputs, made
