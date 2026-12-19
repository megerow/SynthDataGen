"""Mermaid ``erDiagram`` text for a schema: tables as boxes, foreign keys as lines.

Only names, types and keys are used (never data). The text is deterministic: the same schema gives
the same text, so it can be diffed or kept in documents. Every identifier is cleaned to plain ASCII
words and every shown name is escaped, so a table or column name cannot add diagram syntax.

Cardinality is *inferred* from the schema, not measured: the parent end is "exactly one" when every
linking column is NOT NULL and "zero or one" when any may be empty; the child end is "zero or more",
or "zero or one" when the linking columns are the child's whole primary key or a unique key.
Links declared in the config (not in the DDL) are drawn dashed.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field

from synthgen.schema.model import ForeignKey, Schema, Table

MAX_ENTITIES = 60
MAX_DEPTH = 5
DETAILS = ("keys", "all")
DEFAULT_SCHEMA = "dbo"

_NOT_WORD = re.compile(r"[^A-Za-z0-9_]+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
_ESCAPES = {"#": "#35;", '"': "#quot;", "<": "#lt;", ">": "#gt;", "&": "#amp;"}


class ErdError(ValueError):
    """A filter or option that cannot be used (shown to the person as is)."""


@dataclass
class ErdResult:
    """What the diagram endpoint returns."""

    mermaid: str                   # the diagram text, or "" when there are too many tables
    tables: list[str]              # full names of the tables drawn
    links: int                     # relationship lines drawn
    truncated: bool                # True: too many tables, nothing drawn
    reason: str = ""               # why it was not drawn
    relations: list[dict] = field(default_factory=list)   # the links drawn, as plain text rows
    all_tables: list[str] = field(default_factory=list)   # every table in the schema
    schemas: list[str] = field(default_factory=list)      # the schemas those tables belong to


def _label(text: str) -> str:
    """A name made safe to place between double quotes: no control characters, no quote, no
    angle bracket, and no ``#`` (which Mermaid reads as the start of an entity code)."""
    cleaned = _CONTROL.sub(" ", text).strip()
    return "".join(_ESCAPES.get(ch, ch) for ch in cleaned)


def _word(text: str, prefix: str) -> str:
    """Plain ASCII letters, digits and underscores, starting with a letter or underscore."""
    word = _NOT_WORD.sub("_", text).strip("_") or "x"
    return word if word[0].isalpha() or word[0] == "_" else f"{prefix}_{word}"


class _Names:
    """Hands out identifiers that are valid and never repeat within one scope."""

    def __init__(self, prefix: str):
        """Start a scope; ``prefix`` is put before a name that would start with a digit."""
        self.prefix = prefix
        self.used: set[str] = set()

    def make(self, text: str) -> str:
        """Return a valid identifier for ``text`` that this scope has not handed out before."""
        base = _word(text, self.prefix)
        name, n = base, 1
        while name.lower() in self.used:
            n += 1
            name = f"{base}_{n}"
        self.used.add(name.lower())
        return name


def _lookup(schema: Schema, name: str) -> Table | None:
    """The table a name refers to: exact, then ignoring case, then the bare name if unique."""
    if name in schema.tables:
        return schema.tables[name]
    lowered = name.lower()
    found = [t for key, t in schema.tables.items() if key.lower() == lowered]
    if len(found) == 1:
        return found[0]
    bare = [t for t in schema.tables.values() if t.name.lower() == lowered]
    return bare[0] if len(bare) == 1 else None


def _sorted_names(tables: Iterable[Table]) -> list[str]:
    """Full names of the tables, sorted without regard to case."""
    return sorted((t.full_name for t in tables), key=lambda n: (n.casefold(), n))


def _check_detail(detail: str) -> None:
    """Raise ErdError unless ``detail`` is one of DETAILS."""
    if detail not in DETAILS:
        raise ErdError(f"detail must be one of: {', '.join(DETAILS)}")


def _parent_links(schema: Schema) -> list[tuple[Table, ForeignKey, Table]]:
    """Every (child, key, parent) whose parent table exists in the schema."""
    out = []
    for child in schema.tables.values():
        for key in child.foreign_keys:
            parent = _lookup(schema, key.ref_table)
            if parent is not None:
                out.append((child, key, parent))
    return out


def select_tables(schema: Schema, *, schema_name: str | None = None, around: str | None = None,
                  depth: int = 1) -> list[str]:
    """The full names of the tables to draw, sorted.

    ``schema_name`` keeps one schema. ``around`` keeps that table and every table within ``depth``
    link steps of it (a link counts in either direction), staying inside ``schema_name`` if given.
    """
    if not isinstance(depth, int) or not 0 <= depth <= MAX_DEPTH:
        raise ErdError(f"depth must be a whole number from 0 to {MAX_DEPTH}")
    pool = list(schema.tables.values())
    if schema_name:
        wanted = schema_name.lower()
        pool = [t for t in pool if (t.schema or DEFAULT_SCHEMA).lower() == wanted]
        if not pool:
            raise ErdError(f"no schema {schema_name!r} in this project")
    if not around:
        return _sorted_names(pool)

    start = _lookup(schema, around)
    if start is None or start not in pool:
        raise ErdError(f"no table {around!r} in this project"
                       + (f" and schema {schema_name!r}" if schema_name else ""))
    in_pool = {t.full_name for t in pool}
    neighbours: dict[str, set[str]] = {name: set() for name in in_pool}
    for child, _key, parent in _parent_links(schema):
        if child.full_name in in_pool and parent.full_name in in_pool:
            neighbours[child.full_name].add(parent.full_name)
            neighbours[parent.full_name].add(child.full_name)
    seen = {start.full_name}
    queue = deque([(start.full_name, 0)])
    while queue:
        name, steps = queue.popleft()
        if steps == depth:
            continue
        for other in neighbours[name] - seen:
            seen.add(other)
            queue.append((other, steps + 1))
    return _sorted_names(schema.tables[n] for n in seen)


def _key_columns(schema: Schema, table: Table) -> set[str]:
    """Lower-case names of the columns shown in keys-only mode: the primary key, the table's own
    link columns, and any column another table's link points at."""
    keep = {c.lower() for c in table.primary_key}
    for key in table.foreign_keys:
        keep.update(c.lower() for c in key.columns)
    for _child, key, parent in _parent_links(schema):
        if parent is table:
            keep.update(c.lower() for c in key.ref_columns)
    return keep


def _is_nullable(table: Table, columns: Iterable[str]) -> bool:
    """Whether any of the named columns may be empty (or is missing from the table)."""
    for name in columns:
        try:
            if table.column(name).nullable:
                return True
        except KeyError:
            return True
    return False


def _is_whole_key(table: Table, columns: Iterable[str]) -> bool:
    """Whether the columns are exactly the table's primary key or a unique key."""
    wanted = {c.lower() for c in columns}
    keys = [table.primary_key] + [u.columns for u in table.uniques if not u.ignore_nulls]
    return any(k and {c.lower() for c in k} == wanted for k in keys)


def build_erd(schema: Schema, *, tables: Iterable[str] | None = None,
              detail: str = "keys") -> str:
    """Mermaid ``erDiagram`` text for the given tables (all of them when ``tables`` is None).

    ``detail`` is "keys" (key columns only) or "all" (every column). A link is drawn only when both
    of its tables are shown.
    """
    _check_detail(detail)
    if tables is None:
        shown = sorted(schema.tables.values(), key=lambda t: (t.full_name.casefold(), t.full_name))
    else:
        wanted = set(tables)
        shown = sorted((t for t in schema.tables.values() if t.full_name in wanted),
                       key=lambda t: (t.full_name.casefold(), t.full_name))
    ids = _Names("t")
    entity = {t.full_name: ids.make(t.full_name) for t in shown}

    out = ["erDiagram"]
    for table in shown:
        out.extend(_entity_lines(schema, table, entity[table.full_name], detail))

    rows = []
    for link in links_between(schema, entity):
        left = "|o" if link.optional else "||"
        right = "o|" if link.one_to_one else "o{"
        line = "..".join([left, right]) if link.declared else "--".join([left, right])
        label = _label(", ".join(link.columns))
        up, down = entity[link.parent], entity[link.child]
        rows.append((up, down, label, f'    {up} {line} {down} : "{label}"'))
    out.extend(row[3] for row in sorted(rows, key=lambda r: r[:3]))
    return "\n".join(out) + "\n"


@dataclass(frozen=True)
class Link:
    """One link to draw: parent and child tables, the child's columns, and how its ends read."""
    parent: str                    # full table names
    child: str
    columns: tuple[str, ...]       # the child's linking columns
    ref_columns: tuple[str, ...]   # the parent columns they point at, in the same order
    optional: bool                 # child columns may be empty: parent end "zero or one"
    one_to_one: bool               # columns are the child's whole key: child end "zero or one"
    declared: bool


def links_between(schema: Schema, shown: Iterable[str]) -> list[Link]:
    """The links whose two tables are both in ``shown``, in a fixed order."""
    names = set(shown)
    links = []
    for child, key, parent in _parent_links(schema):
        if child.full_name in names and parent.full_name in names:
            links.append(Link(parent.full_name, child.full_name, key.columns, key.ref_columns,
                               _is_nullable(child, key.columns), _is_whole_key(child, key.columns),
                               key.declared))
    return sorted(links, key=lambda k: (k.parent.casefold(), k.child.casefold(), k.columns))


def _entity_lines(schema: Schema, table: Table, ident: str, detail: str) -> list[str]:
    """The diagram lines for one table: its box, and the column rows for ``detail``."""
    head = f'    {ident}["{_label(table.full_name)}"]'
    keep = _key_columns(schema, table) if detail == "keys" else None
    pk = {c.lower() for c in table.primary_key}
    fk = {c.lower() for key in table.foreign_keys for c in key.columns}
    names = _Names("c")
    rows = []
    for col in table.columns:
        if keep is not None and col.name.lower() not in keep:
            continue
        marks = [m for m, on in (("PK", col.name.lower() in pk), ("FK", col.name.lower() in fk))
                 if on]
        name = names.make(col.name)
        kind = _NOT_WORD.sub("_", col.data_type.lower()).strip("_") or "unknown"
        row = f"        {kind} {name}"
        if marks:
            row += " " + ", ".join(marks)
        if name != col.name:
            row += f' "{_label(col.name)}"'
        rows.append(row)
    if not rows:
        return [head]
    return [head + " {", *rows, "    }"]


def make_erd(schema: Schema, *, schema_name: str | None = None, around: str | None = None,
             depth: int = 1, detail: str = "keys") -> ErdResult:
    """Choose the tables, then draw them, unless there are more than ``MAX_ENTITIES``."""
    _check_detail(detail)
    everything = _sorted_names(schema.tables.values())
    schemas = sorted({t.schema or DEFAULT_SCHEMA for t in schema.tables.values()},
                     key=lambda s: (s.casefold(), s))
    chosen = select_tables(schema, schema_name=schema_name, around=around, depth=depth)
    if len(chosen) > MAX_ENTITIES:
        reason = (f"{len(chosen)} tables is more than the {MAX_ENTITIES} a diagram can show "
                  "readably. Pick one schema, or one table and its neighbours.")
        return ErdResult("", [], 0, True, reason, [], everything, schemas)
    text = build_erd(schema, tables=chosen, detail=detail)
    relations = [{"parent": k.parent, "child": k.child, "columns": list(k.columns),
                  "declared": k.declared, "optional": k.optional}
                 for k in links_between(schema, chosen)]
    return ErdResult(text, chosen, len(relations), False, "", relations, everything, schemas)
