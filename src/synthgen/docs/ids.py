"""Stable identifiers for tables, columns and links: the same rule everywhere an ID is written.

An ID is made from a name, so it needs no stored state, and it stays the same across exports as
long as the name does. To keep an ID across a rename, a config pins it (``tables.<T>.id``, and
``id`` in ``column_docs``). The rule, written out in ``docs/export-contract.md``:

* a *part* is the name in lower case with every run of characters other than ``a-z`` and ``0-9``
  turned into ``_``, and leading and trailing ``_`` dropped (``x`` if nothing is left);
* a table ID is its schema part, ``.``, then its name part (``pb.company``), or just the name part
  for a table in the default schema (``clients``);
* a column ID is its table ID, ``.``, then the column part (``pb.company.vc_name``);
* a link ID is ``<child table ID>><parent table ID>:<child column parts joined by ,>``;
* when two items of the same kind would get the same ID, the later one in sorted name order gets
  ``~2``, then ``~3``; a pinned ID is taken first and never gets a suffix.

IDs are worked out over the whole schema, never over a scoped subset, so a filter cannot change
them.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

_RUN = re.compile(r"[^a-z0-9]+")
_WORD = re.compile(r"[A-Za-z0-9]+")
_CAMEL_GAP = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
TABLE_ID = re.compile(r"^[a-z0-9][a-z0-9_]{0,62}(\.[a-z0-9][a-z0-9_]{0,62})?$")
COLUMN_PART = re.compile(r"^[a-z0-9][a-z0-9_]{0,62}$")


def part(name: str) -> str:
    """One name as an ID part: lower case, other characters as ``_``, never empty."""
    return _RUN.sub("_", name.lower()).strip("_") or "x"


def words(name: str) -> str:
    """A name such as ``ClosedAt`` or ``deal_item`` as words (``Closed At``): the inferred label
    the pack and the ontology both use when a person has written none."""
    found = _WORD.findall(_CAMEL_GAP.sub(" ", name))
    return " ".join(found) if found else " ".join(name.split())


def default_table_id(full_name: str) -> str:
    """The table ID the rule gives a schema-qualified (or bare) table name."""
    return ".".join(part(p) for p in full_name.split(".", 1))


def _assign(names: Iterable[str], pins: Mapping[str, str], default) -> dict[str, str]:
    """Give every name an ID: pins first, then defaults in sorted order with ``~n`` on clashes."""
    ordered = sorted(names, key=lambda n: (n.casefold(), n))
    out: dict[str, str] = {}
    taken: set[str] = set()
    for name in ordered:
        pin = pins.get(name)
        if pin and pin not in taken:
            out[name] = pin
            taken.add(pin)
    for name in ordered:
        if name in out:
            continue
        base = default(name)
        candidate, n = base, 1
        while candidate in taken:
            n += 1
            candidate = f"{base}~{n}"
        out[name] = candidate
        taken.add(candidate)
    return out


def table_ids(names: Iterable[str], pins: Mapping[str, str] | None = None) -> dict[str, str]:
    """Map each full table name to its ID. Pins that do not fit the format are ignored."""
    good = {k: v for k, v in (pins or {}).items() if isinstance(v, str) and TABLE_ID.match(v)}
    return _assign(names, good, default_table_id)


def column_ids(table_id: str, names: Iterable[str],
               pins: Mapping[str, str] | None = None) -> dict[str, str]:
    """Map each column name of one table to its full ID (``<table ID>.<part>``)."""
    good = {k: v for k, v in (pins or {}).items()
            if isinstance(v, str) and COLUMN_PART.match(v)}
    parts = _assign(names, good, part)
    return {name: f"{table_id}.{p}" for name, p in parts.items()}


def link_id(child_id: str, parent_id: str, child_column_ids: Iterable[str]) -> str:
    """The ID of a link from its child and parent table IDs and its child columns' IDs."""
    cols = ",".join(c.rsplit(".", 1)[-1] for c in child_column_ids)
    return f"{child_id}>{parent_id}:{cols}"


# --- source identity --------------------------------------------------------------------------

SOURCE_ID = re.compile(r"^[a-z][a-z0-9-]{2,62}$")
_SOURCE_RUN = re.compile(r"[^a-z0-9]+")


def default_source_id(project_name: str) -> str:
    """The ``source_id`` a project gets when none is set: its name as a lower-case slug.

    A slug that would start with a digit gets ``p-`` in front; one shorter than three characters
    gets ``-project`` after it, so every project has an ID that fits ``SOURCE_ID``."""
    slug = _SOURCE_RUN.sub("-", project_name.lower()).strip("-")[:62].strip("-")
    if not slug or not slug[0].isalpha():
        slug = ("p-" + slug)[:62].rstrip("-")
    if len(slug) < 3:
        slug = f"{slug}-project"
    return slug
