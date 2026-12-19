"""Dependency planning: generate and load parent tables before their children.

Foreign keys that cannot be satisfied by ordering alone are *deferred*: the
generator inserts NULL first and fills the value in a second pass. That applies to
self-referencing keys automatically and to any key named in ``break_fks`` (used to
break a cycle between tables). Deferred keys must have nullable columns.
"""

from __future__ import annotations

import heapq
from collections.abc import Iterable
from dataclasses import dataclass

from synthgen.schema.model import ForeignKey, Schema, Table


class PlanError(ValueError):
    """The schema cannot be ordered with the given configuration."""


class CycleError(PlanError):
    """Tables reference each other in a cycle that needs an explicit break point."""

    def __init__(self, cycle: list[str], fk_names: list[str]):
        self.cycle = cycle
        self.fk_names = fk_names
        path = " -> ".join([*cycle, cycle[0]])
        hint = (
            f" Name one of these foreign keys in break_fks: {', '.join(fk_names)}."
            if fk_names
            else " The cycle uses unnamed foreign keys; name one in the DDL so it can be broken."
        )
        super().__init__(f"foreign-key cycle between tables: {path}.{hint}")


@dataclass(frozen=True)
class TablePlan:
    table: str
    deferred: tuple[ForeignKey, ...] = ()  # insert NULL first, update in a second pass


def plan_order(schema: Schema, break_fks: Iterable[str] = ()) -> list[TablePlan]:
    """Return tables in a deterministic parents-first order with their deferred keys."""
    break_set = set(break_fks)
    all_fk_names = {fk.name for t in schema.tables.values() for fk in t.foreign_keys if fk.name}
    unknown = break_set - all_fk_names
    if unknown:
        raise PlanError(f"break_fks names unknown foreign keys: {', '.join(sorted(unknown))}")

    deferred: dict[str, list[ForeignKey]] = {name: [] for name in schema.tables}
    edges: dict[str, set[str]] = {name: set() for name in schema.tables}  # child -> parents

    for table in schema.tables.values():
        for fk in table.foreign_keys:
            if fk.ref_table not in schema.tables:
                continue  # dangling reference; the parser already warned
            is_self = fk.ref_table == table.full_name
            if is_self or (fk.name in break_set):
                _require_nullable(table, fk, is_self)
                deferred[table.full_name].append(fk)
            else:
                edges[table.full_name].add(fk.ref_table)

    order = _topological_order(edges, schema)
    return [TablePlan(name, tuple(deferred[name])) for name in order]


def _require_nullable(table: Table, fk: ForeignKey, is_self: bool) -> None:
    not_null = [c for c in fk.columns if not table.column(c).nullable]
    if not_null:
        kind = "self-referencing" if is_self else "cycle-breaking"
        label = fk.name or ", ".join(fk.columns)
        raise PlanError(
            f"{kind} foreign key {label!r} on {table.full_name} needs nullable columns to be "
            f"filled in a second pass, but {', '.join(not_null)} is NOT NULL"
        )


def _topological_order(edges: dict[str, set[str]], schema: Schema) -> list[str]:
    remaining_parents = {child: set(parents) for child, parents in edges.items()}
    children: dict[str, set[str]] = {name: set() for name in edges}
    for child, parents in edges.items():
        for parent in parents:
            children[parent].add(child)

    ready = [name for name, parents in remaining_parents.items() if not parents]
    heapq.heapify(ready)  # alphabetical tie-break keeps the order deterministic
    order: list[str] = []
    while ready:
        name = heapq.heappop(ready)
        order.append(name)
        for child in sorted(children[name]):
            remaining_parents[child].discard(name)
            if not remaining_parents[child]:
                heapq.heappush(ready, child)

    if len(order) != len(edges):
        stuck = {n for n, p in remaining_parents.items() if p}
        raise _cycle_error(stuck, edges, schema)
    return order


def _cycle_error(stuck: set[str], edges: dict[str, set[str]], schema: Schema) -> CycleError:
    """Walk parent links inside the stuck set until a node repeats; that is a cycle."""
    node = min(stuck)
    seen: list[str] = []
    while node not in seen:
        seen.append(node)
        node = min(p for p in edges[node] if p in stuck)
    cycle = seen[seen.index(node):]
    return CycleError(cycle, cycle_fk_names(schema, cycle))


def cycle_fk_names(schema: Schema, cycle: list[str]) -> list[str]:
    """Names of the named foreign keys that form the given cycle, for error messages."""
    names: list[str] = []
    for i, child in enumerate(cycle):
        parent = cycle[(i + 1) % len(cycle)]
        # cycle lists nodes following parent links: child references the next node
        for fk in schema.tables[child].foreign_keys:
            if fk.ref_table == parent and fk.name:
                names.append(fk.name)
    return names
