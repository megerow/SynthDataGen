"""The Documentation tab's server side: scope, leak check, and the files for each format.

Everything here works from names, types, keys, generator names and the descriptions people wrote.
Descriptions are checked against the locked denylist before they are saved and again before any
file is made (a hand-edited config could skip the first check); a hit is reported by place, never
by the term.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from synthgen.docs.dictionary import Dictionary, allowed_text, build_dictionary
from synthgen.docs.examples import Example
from synthgen.docs.llm_context import estimate_size, to_llm_json, to_llm_markdown
from synthgen.docs.ontology import OntologyError, build_ontology
from synthgen.docs.render import to_csv, to_html, to_markdown, to_xlsx
from synthgen.erd import MAX_ENTITIES, ErdError, build_erd, select_tables
from synthgen.safety import SafetySettings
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


def _coverage(d: Dictionary) -> dict[str, int]:
    """Count the tables and columns in the dictionary and how many have a description."""
    columns = [c for t in d.tables for c in t.columns]
    return {"tables": len(d.tables), "tables_described": sum(1 for t in d.tables if t.description),
            "columns": len(columns), "columns_described": sum(1 for c in columns if c.description)}


def scope(schema: Schema, *, schema_name: str | None, around: str | None, depth: int) -> list[str]:
    """Return the sorted full names of the tables chosen by the schema or neighbourhood filters."""
    try:
        return select_tables(schema, schema_name=schema_name, around=around, depth=depth)
    except ErdError as exc:
        raise DocsError(str(exc)) from None


def overview(schema: Schema, data: dict, project: str, chosen: list[str], *,
             adopted: dict | None = None, source_id: str = "",
             examples: Sequence[Example] = ()) -> dict[str, Any]:
    """The JSON the Documentation tab shows."""
    d = build_dictionary(schema, data, tables=chosen, adopted=adopted)
    turtle = build_ontology(d, project=project, source_id=source_id)
    pack = to_llm_markdown(d, project=project, source_id=source_id, examples=examples)
    too_many = len(chosen) > MAX_ENTITIES
    return {
        "dictionary": asdict(d), "coverage": _coverage(d), "ontology": turtle,
        "pack_size": estimate_size(pack),
        "pack_json_size": estimate_size(to_llm_json(d, project=project, source_id=source_id,
                                                    examples=examples)),
        "erd": "" if too_many else build_erd(schema, tables=chosen),
        "erd_truncated": too_many, "tables": chosen,
        "all_tables": sorted(t.full_name for t in schema.tables.values()),
        "schemas": sorted({t.schema or "dbo" for t in schema.tables.values()}),
    }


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
