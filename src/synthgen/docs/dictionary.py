"""The data dictionary: one plain object that every output (Markdown, CSV, XLSX, HTML, the LLM
pack and the ontology) is made from.

It holds names, types, keys, links, a short summary of how each column is generated, and the
descriptions people wrote. The summary lists setting *names and numbers* only: the values of a
``choice``, ``listed`` or ``constant`` column, and sample or template text, are never copied
(a choice shows "3 values"). The result is deterministic: tables sorted, columns in DDL order.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from synthgen.erd import links_between
from synthgen.schema.model import Column, Schema, Table

# Generator settings shown as "name: value". Each is a number, a flag or the *name* of something
# (a pool, a distribution, a file); none can hold a data value.
_SHOWN = ("min", "max", "scale", "start", "end", "step", "null_rate", "true_probability",
          "male_share", "distribution", "pool", "mode", "values_file", "from", "min_days",
          "max_days", "not_after", "domain", "extension", "function", "table", "fk", "pattern")
# Settings that hold a list of values: only how many are shown.
_COUNTED = ("values", "extensions", "samples")


@dataclass(frozen=True)
class ColumnDoc:
    """One column: its type, keys, links, generator summary and description."""
    name: str
    data_type: str
    nullable: bool
    primary_key: bool = False
    identity: bool = False
    links_to: list[str] = field(default_factory=list)   # "Table.Column" of each parent column
    link_declared: bool = False
    generator: str = ""                                  # "" = the default for the column's type
    settings: dict[str, str] = field(default_factory=dict)
    description: str = ""
    label: str = ""


@dataclass(frozen=True)
class TableDoc:
    """One table: its columns, primary key, label and description."""
    name: str                                            # full name, schema-qualified
    columns: list[ColumnDoc]
    primary_key: tuple[str, ...] = ()
    description: str = ""
    label: str = ""


@dataclass(frozen=True)
class LinkDoc:
    """One link between a child table and a parent table, with its inferred cardinality."""
    parent: str
    child: str
    columns: tuple[str, ...]                             # the child's columns
    ref_columns: tuple[str, ...]                         # the parent's columns
    declared: bool
    optional: bool                                       # child columns may be empty
    one_to_one: bool


@dataclass(frozen=True)
class Dictionary:
    """The tables and links in scope: the one object every output is made from."""
    tables: list[TableDoc]
    links: list[LinkDoc]


def _data_type(col: Column) -> str:
    """Return the column type as written in SQL, such as ``NVARCHAR(80)`` or ``DECIMAL(12,2)``."""
    base = col.data_type
    if col.length is not None:
        return f"{base}(MAX)" if col.length == -1 else f"{base}({col.length})"
    if col.precision is not None:
        scale = col.scale if col.scale is not None else 0
        return f"{base}({col.precision},{scale})"
    return base


def _mapping(value: Any) -> dict:
    """Return ``value`` if it is a dict, otherwise an empty dict (drafts can be malformed)."""
    return value if isinstance(value, dict) else {}


def _text(value: Any) -> str:
    """Return ``value`` stripped if it is a string, otherwise an empty string."""
    return value.strip() if isinstance(value, str) else ""


def _overlay(data: dict, table: Table) -> dict:
    """Return the config's entry for ``table`` (by full or bare name), or an empty dict."""
    tables = _mapping(_mapping(data).get("tables"))
    for key in (table.full_name, table.name):
        if isinstance(tables.get(key), dict):
            return tables[key]
    return {}


def _generator_summary(entry: Any) -> tuple[str, dict[str, str]]:
    """Summarise a column entry as (generator name, settings) using names and
    numbers only; lists of values become a count.
    """
    entry = _mapping(entry)
    name = entry.get("generator")
    if not isinstance(name, str):
        return "", {}
    settings: dict[str, str] = {}
    for key in sorted(entry):
        value = entry[key]
        if key in _COUNTED and isinstance(value, list):
            settings[key] = f"{len(value)} value" + ("" if len(value) == 1 else "s")
        elif key in _SHOWN and isinstance(value, (str, int, float, bool)):
            settings[key] = str(value)
    return name, settings


def _column_docs(table: Table, parents: dict[tuple[str, str], tuple[list[str], bool]],
                 overlay: dict) -> list[ColumnDoc]:
    """Build the ColumnDoc rows of ``table`` from its overlay and the link lookup
    ``parents`` (keyed by child table and lower-case column).
    """
    columns = _mapping(overlay.get("columns"))
    docs = _mapping(overlay.get("column_docs"))
    pk = {c.lower() for c in table.primary_key}
    out = []
    for col in table.columns:
        generator, settings = _generator_summary(columns.get(col.name))
        links, declared = parents.get((table.full_name, col.name.lower()), ([], False))
        note = _mapping(docs.get(col.name))
        out.append(ColumnDoc(
            name=col.name, data_type=_data_type(col), nullable=col.nullable,
            primary_key=col.name.lower() in pk, identity=col.identity, links_to=links,
            link_declared=declared, generator=generator, settings=settings,
            description=_text(note.get("description")), label=_text(note.get("label"))))
    return out


def build_dictionary(schema: Schema, data: dict, *, tables: Iterable[str] | None = None
                     ) -> Dictionary:
    """The dictionary for ``tables`` (all when None), from the schema and the raw config ``data``
    (the parsed YAML, so a draft that is not yet valid still works; bad shapes are ignored)."""
    wanted = None if tables is None else set(tables)
    shown = sorted((t for t in schema.tables.values() if wanted is None or t.full_name in wanted),
                   key=lambda t: (t.full_name.casefold(), t.full_name))
    names = [t.full_name for t in shown]
    links = links_between(schema, names)
    parents: dict[tuple[str, str], tuple[list[str], bool]] = {}
    link_docs = []
    for link in links:
        for col, ref in zip(link.columns, link.ref_columns, strict=False):
            parents[(link.child, col.lower())] = ([f"{link.parent}.{ref}"], link.declared)
        link_docs.append(LinkDoc(link.parent, link.child, link.columns, link.ref_columns,
                                 link.declared, link.optional, link.one_to_one))
    out = []
    for table in shown:
        overlay = _overlay(data, table)
        out.append(TableDoc(
            name=table.full_name, columns=_column_docs(table, parents, overlay),
            primary_key=table.primary_key, description=_text(overlay.get("description")),
            label=_text(overlay.get("label"))))
    return Dictionary(out, link_docs)
