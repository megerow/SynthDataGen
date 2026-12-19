"""The data dictionary: one plain object that every output (Markdown, CSV, XLSX, HTML, the LLM
pack and the ontology) is made from.

It holds names, types, keys, links, a short summary of how each column is generated, the
descriptions people wrote, and facts the DDL states: the values a CHECK constraint allows, other
CHECK predicates, and unique columns. The summary lists setting *names and numbers* only: the
values of a ``choice``, ``listed`` or ``constant`` column, and sample or template text, are never
copied (a choice shows "3 values"). Allowed values come from the DDL's CHECK constraints only,
never from config. The result is deterministic: tables sorted, columns in DDL order.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from synthgen.checks import allowed_values
from synthgen.docs import ids
from synthgen.erd import links_between
from synthgen.schema.model import Column, Schema, Table

# Generator settings shown as "name: value". Each is a number, a flag or the *name* of something
# (a pool, a distribution, a file); none can hold a data value.
_SHOWN = ("min", "max", "scale", "start", "end", "step", "null_rate", "true_probability",
          "male_share", "distribution", "pool", "mode", "values_file", "from", "min_days",
          "max_days", "not_after", "domain", "extension", "function", "table", "fk", "pattern")
# Settings that hold a list of values: only how many are shown.
_COUNTED = ("values", "extensions", "samples")
# Settings that bound a column's values: shown as its range.
_RANGE = ("min", "max", "start", "end")
MAX_ALLOWED_VALUES = 50          # values listed for one column
MAX_VALUE_CHARS = 120            # a longer value is left out: a cut literal would be wrong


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
    allowed_values: list[Any] = field(default_factory=list)   # from the DDL's CHECK, never config
    values_truncated: bool = False                       # some allowed values were left out
    unique: bool = False                                 # a single-column UNIQUE constraint
    range: dict[str, str] = field(default_factory=dict)  # min/max/start/end of its generator
    id: str = ""                                         # stable ID (see docs/ids.py)


@dataclass(frozen=True)
class TableDoc:
    """One table: its columns, primary key, label and description."""
    name: str                                            # full name, schema-qualified
    columns: list[ColumnDoc]
    primary_key: tuple[str, ...] = ()
    description: str = ""
    label: str = ""
    checks: list[str] = field(default_factory=list)      # CHECK predicates that list no values
    approx_rows: int | None = None                       # the config's volume for the table
    id: str = ""                                         # stable ID (see docs/ids.py)
    reviewed: bool = False                               # marked reviewed, in adopted settings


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
    id: str = ""                                         # stable ID (see docs/ids.py)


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


def sql_literal(value: Any) -> str:
    """A value as a T-SQL literal: numbers bare, text in single quotes with quotes doubled."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return "'" + " ".join(str(value).split()).replace("'", "''") + "'"


def allowed_text(col: ColumnDoc) -> str:
    """A column's allowed values as one line of SQL literals, or '' when the DDL lists none."""
    if not col.allowed_values:
        return ""
    text = ", ".join(sql_literal(v) for v in col.allowed_values)
    return text + (", ... (more in the DDL)" if col.values_truncated else "")


def _allowed(table: Table, column: str) -> tuple[list[Any], bool]:
    """The values a CHECK constraint lists for ``column``, capped, and whether any were left out."""
    for check in table.checks:
        values = allowed_values(check.expression, column)
        if values:
            kept = [v for v in values if len(str(v)) <= MAX_VALUE_CHARS]
            return kept[:MAX_ALLOWED_VALUES], len(kept) != len(values) or \
                len(kept) > MAX_ALLOWED_VALUES
    return [], False


def _other_checks(table: Table) -> list[str]:
    """CHECK predicates that list no values for one of the table's columns, each on one line."""
    out = []
    for check in table.checks:
        if any(allowed_values(check.expression, col.name) for col in table.columns):
            continue
        out.append(" ".join(check.expression.split()))
    return out


def _unique_columns(table: Table) -> set[str]:
    """Lower-case names of columns that a single-column UNIQUE constraint covers."""
    return {u.columns[0].lower() for u in table.uniques if len(u.columns) == 1}


def _approx_rows(data: dict, table: Table, overlay: dict) -> int | None:
    """The table's row count from the config: fixed rows, its volume, or the default volume."""
    rows = overlay.get("rows")
    if isinstance(rows, list) and rows:
        return len(rows)
    volumes = _mapping(_mapping(data).get("volumes"))
    for value in (*(volumes.get(k) for k in (table.full_name, table.name)),
                  _mapping(data).get("default_volume")):
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    return None


def _column_docs(table: Table, parents: dict[tuple[str, str], tuple[list[str], bool]],
                 overlay: dict, table_id: str) -> list[ColumnDoc]:
    """Build the ColumnDoc rows of ``table`` from its overlay and the link lookup
    ``parents`` (keyed by child table and lower-case column).
    """
    columns = _mapping(overlay.get("columns"))
    docs = _mapping(overlay.get("column_docs"))
    pk = {c.lower() for c in table.primary_key}
    unique = _unique_columns(table)
    col_ids = ids.column_ids(table_id, [c.name for c in table.columns],
                             {k: _mapping(v).get("id") for k, v in docs.items()})
    out = []
    for col in table.columns:
        generator, settings = _generator_summary(columns.get(col.name))
        links, declared = parents.get((table.full_name, col.name.lower()), ([], False))
        note = _mapping(docs.get(col.name))
        values, truncated = _allowed(table, col.name)
        out.append(ColumnDoc(
            name=col.name, data_type=_data_type(col), nullable=col.nullable,
            primary_key=col.name.lower() in pk, identity=col.identity, links_to=links,
            link_declared=declared, generator=generator, settings=settings,
            description=_text(note.get("description")), label=_text(note.get("label")),
            allowed_values=values, values_truncated=truncated,
            unique=col.name.lower() in unique and col.name.lower() not in pk,
            range={k: settings[k] for k in _RANGE if k in settings}, id=col_ids[col.name]))
    return out


def marked_reviewed(data: dict, table: Table) -> bool:
    """Whether ``data`` (a draft or a shared config) marks the table reviewed."""
    return _overlay(data, table).get("reviewed") is True


def _reviewed(data: dict, adopted: dict | None, table: Table) -> bool:
    """Whether a table counts as reviewed: marked in ``data`` and, when the adopted settings are
    given (``data`` is a draft), marked there too. A mark only counts once an owner adopts it."""
    marked = _overlay(data, table).get("reviewed") is True
    if adopted is None:
        return marked
    return marked and _overlay(adopted, table).get("reviewed") is True


def build_dictionary(schema: Schema, data: dict, *, tables: Iterable[str] | None = None,
                     adopted: dict | None = None) -> Dictionary:
    """The dictionary for ``tables`` (all when None), from the schema and the raw config ``data``
    (the parsed YAML, so a draft that is not yet valid still works; bad shapes are ignored).

    When ``data`` is a user's draft, pass the shared (adopted) config as ``adopted``: a table
    counts as reviewed only when both mark it."""
    wanted = None if tables is None else set(tables)
    shown = sorted((t for t in schema.tables.values() if wanted is None or t.full_name in wanted),
                   key=lambda t: (t.full_name.casefold(), t.full_name))
    names = [t.full_name for t in shown]
    every = list(schema.tables.values())
    table_id = ids.table_ids([t.full_name for t in every],
                             {t.full_name: _overlay(data, t).get("id") for t in every})
    links = links_between(schema, names)
    parents: dict[tuple[str, str], tuple[list[str], bool]] = {}
    link_docs = []
    for link in links:
        for col, ref in zip(link.columns, link.ref_columns, strict=False):
            parents[(link.child, col.lower())] = ([f"{link.parent}.{ref}"], link.declared)
        child = schema.tables[link.child]
        child_cols = ids.column_ids(
            table_id[link.child], [c.name for c in child.columns],
            {k: _mapping(v).get("id")
             for k, v in _mapping(_overlay(data, child).get("column_docs")).items()})
        link_docs.append(LinkDoc(link.parent, link.child, link.columns, link.ref_columns,
                                 link.declared, link.optional, link.one_to_one,
                                 id=ids.link_id(table_id[link.child], table_id[link.parent],
                                                [child_cols[c] for c in link.columns])))
    out = []
    for table in shown:
        overlay = _overlay(data, table)
        out.append(TableDoc(
            name=table.full_name,
            columns=_column_docs(table, parents, overlay, table_id[table.full_name]),
            primary_key=table.primary_key, description=_text(overlay.get("description")),
            label=_text(overlay.get("label")), checks=_other_checks(table),
            approx_rows=_approx_rows(data, table, overlay), id=table_id[table.full_name],
            reviewed=_reviewed(data, adopted, table)))
    return Dictionary(out, link_docs)
