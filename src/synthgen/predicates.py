"""Evaluate T-SQL predicates (CHECK-style) against a row of Python values.

Follows SQL's three-valued logic: a comparison involving NULL is *unknown* (``None``), and a
CHECK or rule is satisfied unless it evaluates to false. Supported: column references, number
and string literals, NULL, parentheses, AND/OR/NOT, comparisons, IS [NOT] NULL, IN, BETWEEN,
LIKE, + - * /, unary minus, and the functions LEN, ABS, UPPER, LOWER, COALESCE. Anything else
raises ``PredicateError`` so an unenforceable rule is never silently ignored.

Strings compare case-sensitively here (SQL Server's default collation is case-insensitive);
date columns compared with string literals are coerced from ISO format.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError


class PredicateError(ValueError):
    """The expression cannot be parsed or uses something this evaluator does not support."""


Evaluator = Callable[[Mapping[str, Any]], Any]
Predicate = Callable[[Mapping[str, Any]], "bool | None"]


def _known_columns(columns: Sequence[str],
                   aliases: Mapping[str, Sequence[str]] | None) -> dict[str, str]:
    """Lower-case lookup: own columns by name, and ``alias.column`` for each parent alias.

    The row passed to the compiled expression holds the same keys (``alias.column``)."""
    known = {c.lower(): c for c in columns}
    for alias, alias_columns in (aliases or {}).items():
        for c in alias_columns:
            known[f"{alias}.{c}".lower()] = f"{alias}.{c}"
    return known


def compile_value(sql: str, columns: Sequence[str],
                  aliases: Mapping[str, Sequence[str]] | None = None) -> Evaluator:
    """Compile an expression that yields a value (number, date, text, or truth value)."""
    try:
        tree = sqlglot.parse_one(sql, read="tsql")
    except SqlglotError as exc:
        raise PredicateError(f"cannot parse {sql!r}: {str(exc).splitlines()[0]}") from None
    return _compile(tree, _known_columns(columns, aliases))


def compile_predicate(sql: str, columns: Sequence[str],
                      aliases: Mapping[str, Sequence[str]] | None = None) -> Predicate:
    """Compile ``sql`` over the given column names. The result returns True/False/None.

    ``aliases`` maps a parent alias to that parent table's columns, so the expression can use
    ``alias.column``; the row must then carry keys of the form ``"alias.column"``."""
    try:
        tree = sqlglot.parse_one(sql, read="tsql")
    except SqlglotError as exc:
        raise PredicateError(f"cannot parse {sql!r}: {str(exc).splitlines()[0]}") from None
    known = _known_columns(columns, aliases)
    evaluator = _compile(tree, known)

    def predicate(row: Mapping[str, Any]) -> bool | None:
        result = evaluator(row)
        if result is None or isinstance(result, bool):
            return result
        raise PredicateError(f"{sql!r} is not a true/false condition")

    return predicate


# --- compilation ----------------------------------------------------------


def _compile(node: exp.Expression, known: dict[str, str]) -> Evaluator:
    if isinstance(node, exp.Paren):
        return _compile(node.this, known)
    if isinstance(node, exp.Column):
        qualified = f"{node.table}.{node.name}" if node.table else node.name
        name = known.get(qualified.lower())
        if name is None:
            raise PredicateError(f"unknown column {qualified!r}")
        return lambda row: row.get(name)
    if isinstance(node, exp.Literal):
        value: Any = node.name if node.is_string else _number(node.name)
        return lambda row: value
    if isinstance(node, exp.Null):
        return lambda row: None
    if isinstance(node, exp.Boolean):
        flag = bool(node.this)
        return lambda row: flag
    if isinstance(node, exp.Neg):
        inner = _compile(node.this, known)
        return lambda row: _arith(lambda a, b: a - b, 0, inner(row))

    if isinstance(node, exp.And):
        return _logic(node, known, is_and=True)
    if isinstance(node, exp.Or):
        return _logic(node, known, is_and=False)
    if isinstance(node, exp.Not):
        inner = _compile(node.this, known)
        return lambda row: None if (v := inner(row)) is None else (not v)

    comparisons = {exp.EQ: lambda a, b: a == b, exp.NEQ: lambda a, b: a != b,
                   exp.GT: lambda a, b: a > b, exp.GTE: lambda a, b: a >= b,
                   exp.LT: lambda a, b: a < b, exp.LTE: lambda a, b: a <= b}
    for kind, op in comparisons.items():
        if isinstance(node, kind):
            return _binary(node, known, lambda a, b, op=op: _compare(op, a, b))

    arithmetic = {exp.Add: lambda a, b: a + b, exp.Sub: lambda a, b: a - b,
                  exp.Mul: lambda a, b: a * b, exp.Div: _divide}
    for kind, op in arithmetic.items():
        if isinstance(node, kind):
            return _binary(node, known, lambda a, b, op=op: _arith(op, a, b))

    if isinstance(node, exp.Is):
        left = _compile(node.this, known)
        if not isinstance(node.expression, exp.Null):
            raise PredicateError("IS is only supported with NULL")
        return lambda row: left(row) is None
    if isinstance(node, exp.In):
        return _in_list(node, known)
    if isinstance(node, exp.Between):
        return _between(node, known)
    if isinstance(node, exp.Like):
        return _like(node, known)
    if isinstance(node, exp.Cast):
        return _cast(node, known)
    if isinstance(node, (exp.Length, exp.Abs, exp.Upper, exp.Lower, exp.Coalesce)):
        return _function(node, known)

    raise PredicateError(f"unsupported expression: {node.sql(dialect='tsql')}")


def _logic(node: exp.Expression, known: dict[str, str], *, is_and: bool) -> Evaluator:
    left, right = _compile(node.this, known), _compile(node.expression, known)

    def evaluate(row: Mapping[str, Any]) -> bool | None:
        a, b = left(row), right(row)
        if is_and:
            if a is False or b is False:
                return False
            return None if a is None or b is None else True
        if a is True or b is True:
            return True
        return None if a is None or b is None else False

    return evaluate


def _binary(
    node: exp.Expression, known: dict[str, str], op: Callable[[Any, Any], Any]
) -> Evaluator:
    left, right = _compile(node.this, known), _compile(node.expression, known)
    return lambda row: op(left(row), right(row))


def _in_list(node: exp.In, known: dict[str, str]) -> Evaluator:
    if node.args.get("query") is not None or node.args.get("unnest") is not None:
        raise PredicateError("IN with a subquery is not supported")
    target = _compile(node.this, known)
    options = [_compile(e, known) for e in node.expressions]

    def evaluate(row: Mapping[str, Any]) -> bool | None:
        value = target(row)
        if value is None:
            return None
        saw_unknown = False
        for option in options:
            result = _compare(lambda a, b: a == b, value, option(row))
            if result:
                return True
            saw_unknown = saw_unknown or result is None
        return None if saw_unknown else False

    return evaluate


def _between(node: exp.Between, known: dict[str, str]) -> Evaluator:
    target = _compile(node.this, known)
    low, high = _compile(node.args["low"], known), _compile(node.args["high"], known)

    def evaluate(row: Mapping[str, Any]) -> bool | None:
        v = target(row)
        ge = _compare(lambda a, b: a >= b, v, low(row))
        le = _compare(lambda a, b: a <= b, v, high(row))
        if ge is False or le is False:
            return False
        return None if ge is None or le is None else True

    return evaluate


def _like(node: exp.Like, known: dict[str, str]) -> Evaluator:
    target, pattern = _compile(node.this, known), _compile(node.expression, known)

    def evaluate(row: Mapping[str, Any]) -> bool | None:
        value, pat = target(row), pattern(row)
        if value is None or pat is None:
            return None
        regex = "".join(".*" if c == "%" else "." if c == "_" else re.escape(c) for c in pat)
        return re.fullmatch(regex, str(value), re.DOTALL) is not None

    return evaluate


_TEXT_TYPES = {exp.DType.TEXT, exp.DType.VARCHAR, exp.DType.NVARCHAR, exp.DType.CHAR,
               exp.DType.NCHAR}
_INT_TYPES = {exp.DType.INT, exp.DType.BIGINT, exp.DType.SMALLINT, exp.DType.TINYINT}


def _cast(node: exp.Cast, known: dict[str, str]) -> Evaluator:
    inner = _compile(node.this, known)
    target = node.args["to"].this
    if target in _TEXT_TYPES:
        return lambda row: None if (v := inner(row)) is None else str(v)
    if target in _INT_TYPES:
        return lambda row: None if (v := inner(row)) is None else int(v)
    if target in {exp.DType.DECIMAL, exp.DType.FLOAT, exp.DType.DOUBLE}:
        return lambda row: None if (v := inner(row)) is None else Decimal(str(v))
    raise PredicateError(f"unsupported CAST target: {node.sql(dialect='tsql')}")


def _function(node: exp.Expression, known: dict[str, str]) -> Evaluator:
    if isinstance(node, exp.Coalesce):
        args = [_compile(a, known) for a in [node.this, *node.expressions]]
        return lambda row: next((v for a in args if (v := a(row)) is not None), None)
    inner = _compile(node.this, known)
    if isinstance(node, exp.Length):
        return lambda row: None if (v := inner(row)) is None else len(str(v))
    if isinstance(node, exp.Abs):
        return lambda row: None if (v := inner(row)) is None else abs(v)
    if isinstance(node, exp.Upper):
        return lambda row: None if (v := inner(row)) is None else str(v).upper()
    return lambda row: None if (v := inner(row)) is None else str(v).lower()


# --- value handling -------------------------------------------------------


def _number(text: str) -> int | Decimal:
    return int(text) if text.lstrip("-").isdigit() else Decimal(text)


def _divide(a: Any, b: Any) -> Any:
    if b == 0:
        return None  # SQL would raise; treat as unknown rather than crash a generation run
    if isinstance(a, int) and isinstance(b, int):
        return a // b  # integer division, as in T-SQL
    return a / b


def _arith(op: Callable[[Any, Any], Any], a: Any, b: Any) -> Any:
    if a is None or b is None:
        return None
    a, b = _numeric(a), _numeric(b)
    if isinstance(a, Decimal) != isinstance(b, Decimal):
        a, b = Decimal(str(a)), Decimal(str(b))
    return op(a, b)


def _numeric(value: Any) -> Any:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, float):
        return Decimal(str(value))
    return value


def _compare(op: Callable[[Any, Any], bool], a: Any, b: Any) -> bool | None:
    if a is None or b is None:
        return None
    a, b = _coerce_pair(a, b)
    try:
        return op(a, b)
    except TypeError:
        raise PredicateError(f"cannot compare {a!r} with {b!r}") from None


def _coerce_pair(a: Any, b: Any) -> tuple[Any, Any]:
    if isinstance(a, dt.date | dt.datetime) and isinstance(b, str):
        b = _parse_temporal(b, a)
    elif isinstance(b, dt.date | dt.datetime) and isinstance(a, str):
        a = _parse_temporal(a, b)
    if isinstance(a, dt.datetime) != isinstance(b, dt.datetime) and (
        isinstance(a, dt.date) and isinstance(b, dt.date)
    ):
        a = a if isinstance(a, dt.datetime) else dt.datetime.combine(a, dt.time())
        b = b if isinstance(b, dt.datetime) else dt.datetime.combine(b, dt.time())
    if isinstance(a, Decimal) != isinstance(b, Decimal) and not isinstance(a, str | dt.date) \
            and not isinstance(b, str | dt.date):
        a, b = Decimal(str(_numeric(a))), Decimal(str(_numeric(b)))
    return a, b


def _parse_temporal(text: str, like: dt.date) -> dt.date | dt.datetime:
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        raise PredicateError(f"cannot read {text!r} as a date") from None
    return parsed if isinstance(like, dt.datetime) else parsed.date()
