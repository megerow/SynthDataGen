"""Proposed edits: what the assistant may suggest changing, and the tool that carries a proposal.

A proposal is never saved by the server. The page shows it as a before/after change and the user
applies it to their own draft with the normal Settings edit. The allowed parts of a config are fixed
here: the shared settings that decide what files are read, packs and safety are never offered.
"""

from __future__ import annotations

import json
from typing import Any

from synthgen.assist.inputs import ChatInputs
from synthgen.assist.providers import ToolSpec
from synthgen.assist.registry import Tool, register_tool

ALLOWED_TOP = ("volumes", "tables", "distributions", "rules", "edge_cases", "presets", "load")
ALLOWED_PAIR = ("schema", "declared_fks")     # the one part of `schema` that may be proposed
FORBIDDEN_WORDS = {"safety", "packs", "ddl", "extra_denylist_files"}
MAX_OPS = 10
MAX_PATH = 8
MAX_VALUE_CHARS = 4000
MAX_WHY = 400


class EditRefused(ValueError):
    """The proposal touches something the assistant may not propose changing."""


def _leaves(path: list[Any], value: Any) -> list[list[Any]]:
    """Every place a set of ``value`` at ``path`` writes: the path itself and each key under it."""
    out = [list(path)]
    if isinstance(value, dict):
        for k, v in value.items():
            out += _leaves([*path, k], v)
    return out


def _marks_or_pins(path: list[Any]) -> bool:
    """Whether ``path`` is a table's ``reviewed`` mark or a pinned ``id`` of a table or column.
    Only a person says a table was reviewed, and pinned IDs keep what other tools know: the
    assistant never proposes either. (A column may be named ``id`` or ``reviewed``: only these
    places count.)"""
    if len(path) == 3 and path[0] == "tables":
        return path[2] in ("reviewed", "id")
    return len(path) == 5 and path[0] == "tables" and path[2] == "column_docs" and path[4] == "id"


def clean_ops(raw: Any) -> list[dict[str, Any]]:
    """The proposal's operations, checked. Raises ``EditRefused`` with a reason to show."""
    if not isinstance(raw, list) or not raw:
        raise EditRefused("The proposal has no changes in it.")
    if len(raw) > MAX_OPS:
        raise EditRefused(f"The proposal changes more than {MAX_OPS} things at once.")
    out: list[dict[str, Any]] = []
    for op in raw:
        if not isinstance(op, dict) or op.get("op") not in ("set", "delete"):
            raise EditRefused("A change in the proposal is not a set or a delete.")
        path = op.get("path")
        if (not isinstance(path, list) or not path or len(path) > MAX_PATH
                or not all((isinstance(p, str) and 0 < len(p) <= 100)
                           or (isinstance(p, int) and not isinstance(p, bool)) for p in path)):
            raise EditRefused("A change in the proposal has an invalid place in the settings.")
        if {str(p).lower() for p in path} & FORBIDDEN_WORDS:
            raise EditRefused("The proposal touches a setting that cannot be changed from here.")
        if not (path[0] in ALLOWED_TOP or list(path[:2]) == list(ALLOWED_PAIR)):
            raise EditRefused(f"{path[0]!r} is not a part of the settings the assistant may "
                              "propose changing.")
        if any(_marks_or_pins(p) for p in _leaves(path, op.get("value"))):
            raise EditRefused("A review mark or a pinned ID is set by a person, not proposed "
                              "by the assistant.")
        entry: dict[str, Any] = {"op": op["op"], "path": path}
        if op["op"] == "set":
            if "value" not in op:
                raise EditRefused("A change in the proposal has no value.")
            try:
                size = len(json.dumps(op["value"]))
            except (TypeError, ValueError):
                raise EditRefused("A value in the proposal is not plain data.") from None
            if size > MAX_VALUE_CHARS:
                raise EditRefused("A value in the proposal is too large.")
            entry["value"] = op["value"]
        out.append(entry)
    return out


def _propose(args: dict[str, Any], inputs: ChatInputs) -> dict[str, Any] | None:
    try:
        ops = clean_ops(args.get("ops"))
    except EditRefused as exc:
        return {"type": "note", "text": str(exc)}
    if inputs.check_edit is None:
        return None
    result = inputs.check_edit(ops)
    why = str(args.get("why") or "")[:MAX_WHY]
    return {"type": "propose_edit", "why": why, "ops": ops, "diff": result.get("diff", []),
            "problems": result.get("problems", []), "ok": bool(result.get("ok"))}


register_tool(Tool(
    ToolSpec(
        "propose_edit",
        "Propose a change to the person's own draft settings. The person sees it as a before/after "
        "change and decides whether to apply it; nothing is saved by this call. Use only for "
        "volumes, tables (column generators), distributions, rules, edge_cases, presets, load and "
        "schema.declared_fks. Use the exact setting names from the guide.",
        {"type": "object", "properties": {
            "ops": {"type": "array", "maxItems": MAX_OPS, "items": {
                "type": "object", "properties": {
                    "op": {"type": "string", "enum": ["set", "delete"]},
                    "path": {"type": "array", "items": {"type": ["string", "integer"]},
                             "description": "Where in the settings, e.g. [\"tables\", "
                                            "\"investors\", \"columns\", \"IsLeadInvestor\"]."},
                    "value": {"description": "The new value, for a set."}},
                "required": ["op", "path"]}},
            "why": {"type": "string",
                    "description": "One or two plain sentences: why this change."}},
         "required": ["ops", "why"]}),
    _propose))
