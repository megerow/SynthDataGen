"""Which tables a load touches: the skip list, the protected list, and the empty-first plan.

Shared by the SQL Server and SQLite loaders and by the config check, so the rules are one piece
of code:

* a *skip list* names tables a load leaves out entirely (not created, not replaced, not emptied,
  not loaded). A table other loaded tables point to cannot be skipped on its own, because their
  generated rows would refer to parent rows that were never loaded;
* *empty first* deletes the rows of the tables a load is about to fill, children before parents,
  but never a protected table and never a table outside the dataset.
"""

from __future__ import annotations

import difflib
from collections.abc import Iterable
from dataclasses import dataclass, field

from synthgen.engine import Dataset
from synthgen.safety import SafetySettings, protected_table_names
from synthgen.schema.model import Schema, Table


class TableSetError(ValueError):
    """The skip list or the empty-first request cannot be honoured; nothing was changed."""


def _names_of(table: Table) -> set[str]:
    """Every way a table can be named in a skip or protected list (lower case)."""
    return {table.name.lower(), table.full_name.lower(),
            f"{table.schema or 'dbo'}.{table.name}".lower()}


def resolve_tables(schema: Schema, names: Iterable[str]) -> frozenset[str]:
    """Schema keys (``Table.full_name``) for the names given: ``Name`` or ``schema.Name``,
    ignoring case. An unknown name, or a bare name used by two schemas, is an error."""
    found: set[str] = set()
    for raw in names:
        name = str(raw).strip()
        if not name:
            continue
        hits = [key for key, table in schema.tables.items() if name.lower() in _names_of(table)]
        if not hits:
            close = difflib.get_close_matches(name, list(schema.tables), n=1, cutoff=0.5)
            hint = f" Did you mean {close[0]!r}?" if close else ""
            raise TableSetError(f"table {name!r} is not in the schema.{hint}")
        if len(hits) > 1:
            raise TableSetError(f"table name {name!r} is ambiguous ({', '.join(sorted(hits))}); "
                                "write schema.name")
        found.add(hits[0])
    return frozenset(found)


def must_also_skip(schema: Schema, skip: frozenset[str]) -> list[str]:
    """Tables not in ``skip`` that point (directly or through others) at a skipped table."""
    chain = set(skip)
    changed = True
    while changed:
        changed = False
        for key, table in schema.tables.items():
            if key in chain:
                continue
            if any(fk.ref_table in chain and fk.ref_table != key for fk in table.foreign_keys):
                chain.add(key)
                changed = True
    return sorted(chain - skip)


def resolve_skip(schema: Schema, names: Iterable[str]) -> frozenset[str]:
    """The skip list as schema keys, checked: names exist, and no loaded table points at a
    skipped one."""
    skip = resolve_tables(schema, names)
    extra = must_also_skip(schema, skip)
    if extra:
        directly = sorted({key for key in extra for fk in schema.tables[key].foreign_keys
                           if fk.ref_table in skip})
        raise TableSetError(
            "a skipped table cannot be left out while tables that point to it are loaded "
            f"(their rows would refer to parents that are never loaded). {', '.join(directly)} "
            f"point{'s' if len(directly) == 1 else ''} to a skipped table: skip "
            f"{'it' if len(extra) == 1 else 'them'} too ({', '.join(extra)}), or do not skip "
            "the parent")
    return skip


def without_skipped(schema: Schema, skip: frozenset[str]) -> Schema:
    """A schema holding only the tables that are loaded."""
    return Schema(tables={k: t for k, t in schema.tables.items() if k not in skip},
                  warnings=list(schema.warnings))


def is_protected(table: Table, settings: SafetySettings) -> bool:
    return bool(_names_of(table) & protected_table_names(settings))


@dataclass
class EmptyPlan:
    """What an empty-first load would do, worked out from the dataset and the current counts."""
    target: str
    to_empty: list[tuple[str, int]] = field(default_factory=list)   # (table, rows now)
    untouched: list[str] = field(default_factory=list)              # loaded tables already empty
    skipped: list[str] = field(default_factory=list)

    @property
    def rows(self) -> int:
        return sum(n for _, n in self.to_empty)

    def lines(self) -> list[str]:
        out = [f"plan for {self.target}:"]
        if self.to_empty:
            out.append(f"  rows that would be deleted first ({self.rows:,} in "
                       f"{len(self.to_empty)} table(s), children before parents):")
            out += [f"    {name}: {count:,} row(s)" for name, count in self.to_empty]
        else:
            out.append("  no table holds rows, so nothing would be deleted")
        if self.untouched:
            out.append(f"  already empty: {', '.join(self.untouched)}")
        if self.skipped:
            out.append(f"  skipped (not created, emptied or loaded): {', '.join(self.skipped)}")
        return out


def load_order(dataset: Dataset, skip: frozenset[str]) -> list[str]:
    """Tables to load, parents first, without the skipped ones."""
    return [p.table for p in dataset.plan if p.table not in skip]


def build_empty_plan(dataset: Dataset, skip: frozenset[str], settings: SafetySettings,
                     current_rows: dict[str, int], target: str) -> EmptyPlan:
    """Decide which tables to empty. ``current_rows`` maps each loaded table to the rows it holds
    now. Only tables the load fills (rows to load > 0) are candidates; a protected candidate that
    holds rows stops the load rather than being skipped silently."""
    schema = dataset.config.schema
    wanted = dataset.row_counts()
    plan = EmptyPlan(target, skipped=sorted(skip))
    blocked: list[str] = []
    for name in reversed(load_order(dataset, skip)):          # children first
        if wanted.get(name, 0) == 0:
            continue                                          # nothing is loaded into it
        held = current_rows.get(name, 0)
        if held == 0:
            plan.untouched.append(name)
        elif is_protected(schema.tables[name], settings):
            blocked.append(name)
        else:
            plan.to_empty.append((name, held))
    if blocked:
        raise TableSetError(
            f"{', '.join(blocked)} {'is' if len(blocked) == 1 else 'are'} protected and "
            "hold rows, so a load will not empty "
            f"{'it' if len(blocked) == 1 else 'them'}. Skip "
            f"{'it' if len(blocked) == 1 else 'them'} (--skip-table), or empty "
            f"{'it' if len(blocked) == 1 else 'them'} yourself first. Nothing was changed.")
    return plan


def require_empty_allowed(settings: SafetySettings) -> None:
    if not settings.allow_empty_tables:
        raise TableSetError(
            "emptying tables before a load is not enabled. It is switched on only in the locked "
            "safety settings (allow_empty_tables: true); ask the owner. Nothing was changed.")
