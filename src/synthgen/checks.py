"""Read a CHECK constraint to find the values a column is allowed to hold.

Handles ``col IN ('a', 'b')`` and the form SQL Server stores it as, ``(col = 'a' OR col = 'b')``,
so a schema read from a live database behaves the same as one written by hand.
"""

from __future__ import annotations

from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError


def _literal(node: exp.Expression) -> tuple[bool, Any]:
    while isinstance(node, exp.Paren):
        node = node.this
    if isinstance(node, exp.Literal):
        return True, node.name if node.is_string else (
            int(node.name) if node.name.lstrip("-").isdigit() else float(node.name))
    if isinstance(node, exp.Neg) and isinstance(node.this, exp.Literal):
        ok, value = _literal(node.this)
        return ok, -value if ok else None
    return False, None


def _is_column(node: exp.Expression, name: str) -> bool:
    return isinstance(node, exp.Column) and node.name.lower() == name.lower() and not node.table


def _or_terms(node: exp.Expression) -> list[exp.Expression]:
    while isinstance(node, exp.Paren):
        node = node.this
    if isinstance(node, exp.Or):
        return _or_terms(node.this) + _or_terms(node.expression)
    return [node]


def _in_values(node: exp.In, column_name: str) -> list[Any]:
    """The values of ``column IN (literals)``, or [] if it is anything else."""
    if not _is_column(node.this, column_name) or not node.expressions \
            or node.args.get("query") is not None:
        return []
    found = [_literal(e) for e in node.expressions]
    return [value for ok, value in found if ok] if all(ok for ok, _ in found) else []


def allowed_values(expression: str, column_name: str) -> list[Any]:
    """The listed values, or ``[]`` if the check is not a plain list of allowed values."""
    try:
        node = sqlglot.parse_one(expression, read="tsql")
    except SqlglotError:
        return []
    while isinstance(node, exp.Paren):
        node = node.this
    if isinstance(node, exp.In):
        return _in_values(node, column_name)
    values: list[Any] = []
    for term in _or_terms(node):
        while isinstance(term, exp.Paren):
            term = term.this
        if isinstance(term, exp.Is) and _is_column(term.this, column_name) \
                and isinstance(term.expression, exp.Null):
            continue  # "col IS NULL OR ...": NULL is also allowed, which a nullable column has
        if isinstance(term, exp.In):
            listed = _in_values(term, column_name)
            if not listed:
                return []
            values.extend(listed)
            continue
        if not isinstance(term, exp.EQ):
            return []
        for column_side, value_side in ((term.this, term.expression), (term.expression, term.this)):
            ok, value = _literal(value_side)
            if _is_column(column_side, column_name) and ok:
                values.append(value)
                break
        else:
            return []
    return values


def column_allowed_values(checks: list, column_name: str) -> list[Any]:
    """Allowed values for a column from the first CHECK that is a list for that column."""
    for check in checks:
        values = allowed_values(check.expression, column_name)
        if values:
            return values
    return []
