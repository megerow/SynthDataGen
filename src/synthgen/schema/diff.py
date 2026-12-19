"""Compare two schema models and list how they differ (drift detection).

Typical use: ``expected`` is the DDL a config was written for, ``actual`` is a live database that
was introspected. Names are compared case-insensitively. Check constraints are compared by their
normalized expression, not their names. For SQLite (whose types are only affinities) pass
``type_of`` to map expected types and ``compare_sizes=False``/``compare_checks=False``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import reduce

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from synthgen.schema.model import Column, ForeignKey, Schema, Table


@dataclass(frozen=True)
class Difference:
    kind: str
    table: str | None
    detail: str

    def __str__(self) -> str:
        where = f"{self.table}: " if self.table else ""
        return f"[{self.kind}] {where}{self.detail}"


def _atomic(node: exp.Expression) -> bool:
    return isinstance(node, exp.Literal | exp.Column | exp.Null) or (
        isinstance(node, exp.Neg) and isinstance(node.this, exp.Literal))


def _strip_atomic_parens(node: exp.Expression) -> exp.Expression:
    # SQL Server stores literals as (0); parentheses around a single value mean nothing
    if isinstance(node, exp.Paren) and _atomic(node.this):
        return node.this
    return node


def _expand(node: exp.Expression) -> exp.Expression:
    # SQL Server stores `x IN (a, b)` as `(x = a OR x = b)` and BETWEEN as two comparisons
    if isinstance(node, exp.In) and node.expressions and node.args.get("query") is None:
        terms = [exp.EQ(this=node.this.copy(), expression=e.copy()) for e in node.expressions]
        return exp.Paren(this=reduce(lambda a, b: exp.Or(this=a, expression=b), terms))
    if isinstance(node, exp.Between):
        return exp.Paren(this=exp.And(
            this=exp.GTE(this=node.this.copy(), expression=node.args["low"].copy()),
            expression=exp.LTE(this=node.this.copy(), expression=node.args["high"].copy())))
    return node


def _normalize_check(expression: str) -> str:
    """Canonical text of a CHECK expression, equal for forms SQL Server treats as the same."""
    try:
        tree = sqlglot.parse_one(expression, read="tsql")
        tree = tree.transform(_strip_atomic_parens).transform(_expand)
        tree = tree.transform(_strip_atomic_parens)
        while isinstance(tree, exp.Paren):  # SQL Server wraps the whole definition
            tree = tree.this
        return tree.sql(dialect="tsql", normalize=True).replace("[", "").replace("]", "").lower()
    except SqlglotError:
        return " ".join(expression.lower().split())


normalize_check = _normalize_check                  # public name, for schema fingerprints


def _fk_key(fk: ForeignKey) -> tuple:
    return (tuple(c.lower() for c in fk.columns), fk.ref_table.lower(),
            tuple(c.lower() for c in fk.ref_columns))


def _columns(table: Table) -> dict[str, Column]:
    return {c.name.lower(): c for c in table.columns}


def diff_schemas(expected: Schema, actual: Schema, *,
                 type_of: Callable[[Column], str] | None = None,
                 compare_sizes: bool = True, compare_checks: bool = True) -> list[Difference]:
    type_of = type_of or (lambda c: c.data_type)
    out: list[Difference] = []
    want = {n.lower(): t for n, t in expected.tables.items()}
    have = {n.lower(): t for n, t in actual.tables.items()}

    for name in sorted(want.keys() - have.keys()):
        out.append(Difference("missing-table", want[name].full_name,
                              "defined in the DDL but not found in the database"))
    for name in sorted(have.keys() - want.keys()):
        out.append(Difference("extra-table", have[name].full_name,
                              "in the database but not in the DDL"))

    for name in sorted(want.keys() & have.keys()):
        out.extend(_diff_table(want[name], have[name], type_of, compare_sizes, compare_checks))
    return out


def _diff_table(want: Table, have: Table, type_of: Callable[[Column], str],
                compare_sizes: bool, compare_checks: bool) -> list[Difference]:
    name = want.full_name
    out: list[Difference] = []
    wc, hc = _columns(want), _columns(have)
    for col in sorted(wc.keys() - hc.keys()):
        out.append(Difference("missing-column", name, f"{wc[col].name} is not in the database"))
    for col in sorted(hc.keys() - wc.keys()):
        out.append(Difference("extra-column", name, f"{hc[col].name} is not in the DDL"))
    for key in sorted(wc.keys() & hc.keys()):
        w, h = wc[key], hc[key]
        if type_of(w).upper() != h.data_type.upper():
            out.append(Difference("type", name, f"{w.name}: DDL says {type_of(w)}, database has "
                                  f"{h.data_type}"))
        elif compare_sizes and (w.length, w.precision, w.scale) != (h.length, h.precision,
                                                                    h.scale):
            out.append(Difference("size", name, f"{w.name}: DDL says "
                                  f"{(w.length, w.precision, w.scale)}, database has "
                                  f"{(h.length, h.precision, h.scale)} (length, precision, scale)"))
        if w.nullable != h.nullable:
            out.append(Difference("nullability", name, f"{w.name}: DDL says "
                                  f"{'NULL' if w.nullable else 'NOT NULL'}, database has "
                                  f"{'NULL' if h.nullable else 'NOT NULL'}"))

    if tuple(c.lower() for c in want.primary_key) != tuple(c.lower() for c in have.primary_key):
        out.append(Difference("primary-key", name, f"DDL says {want.primary_key}, database has "
                              f"{have.primary_key}"))
    out.extend(_diff_sets(name, "unique",
                          {tuple(c.lower() for c in u.columns) for u in want.uniques},
                          {tuple(c.lower() for c in u.columns) for u in have.uniques}))
    out.extend(_diff_sets(name, "foreign-key", {_fk_key(f) for f in want.foreign_keys},
                          {_fk_key(f) for f in have.foreign_keys}))
    if compare_checks:
        out.extend(_diff_sets(name, "check", {_normalize_check(c.expression) for c in want.checks},
                              {_normalize_check(c.expression) for c in have.checks}))
    return out


def _diff_sets(table: str, kind: str, want: set, have: set) -> list[Difference]:
    out = [Difference(f"missing-{kind}", table, f"{item} is in the DDL but not the database")
           for item in sorted(want - have, key=str)]
    out += [Difference(f"extra-{kind}", table, f"{item} is in the database but not the DDL")
            for item in sorted(have - want, key=str)]
    return out
