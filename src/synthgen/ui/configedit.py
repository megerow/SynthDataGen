"""Edit a config's YAML *text* without losing its comments, order, or layout.

Form edits arrive as small operations (set/delete a value at a path). They are applied to the
round-trip parse of the user's current text, so a review diff shows just the settings that
changed. Settings that decide *what files the tool reads* (the DDL, packs, extra denylist
files, and the ``safety`` section) can never be changed through the UI.
"""

from __future__ import annotations

import io
from typing import Any

import yaml
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from synthgen.yamlutil import round_trip_yaml

PROTECTED = (("schema", "ddl"), ("packs",), ("safety",))
MAX_PATH = 8


class EditError(ValueError):
    """An edit was refused (bad path, protected setting, or unparsable text)."""


def _yaml() -> YAML:
    return round_trip_yaml()


def to_plain(text: str) -> dict[str, Any]:
    """The config as ordinary Python data (for forms)."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise EditError(f"the config is not valid YAML: {exc}") from None
    if not isinstance(data, dict):
        raise EditError("the config must be a YAML mapping")
    return data


def _is_protected(path: list[Any]) -> bool:
    return any(list(path[:len(p)]) == list(p) for p in PROTECTED)


def apply_ops(text: str, ops: list[dict[str, Any]]) -> str:
    """Return ``text`` with every operation applied, comments and layout preserved."""
    y = _yaml()
    try:
        root = y.load(text)
    except YAMLError as exc:
        raise EditError(f"the config is not valid YAML: {exc}") from None
    if root is None or not hasattr(root, "keys"):
        raise EditError("the config must be a YAML mapping")

    for op in ops:
        kind = op.get("op")
        path = op.get("path")
        if kind not in {"set", "delete"} or not isinstance(path, list) or not path \
                or len(path) > MAX_PATH:
            raise EditError(f"invalid edit: {op!r}")
        if not all(isinstance(p, str | int) and not isinstance(p, bool) for p in path):
            raise EditError("an edit path holds only names and positions")
        if _is_protected(path):
            raise EditError("this setting cannot be changed here; it decides which files are "
                            "read. Edit the project files directly.")
        if kind == "set":
            _set(root, path, op.get("value"))
        else:
            _delete(root, path)
    buffer = io.StringIO()
    y.dump(root, buffer)
    return buffer.getvalue()


def _walk(root: Any, path: list[Any], create: bool) -> Any:
    node = root
    for step in path:
        if isinstance(step, int):
            if not isinstance(node, list) or not -len(node) <= step < len(node):
                raise EditError(f"there is no item {step} at that place in the config")
            node = node[step]
            continue
        if not hasattr(node, "keys"):
            raise EditError(f"{step!r} cannot be placed inside a value that is not a section")
        if step not in node:
            if not create:
                raise EditError(f"there is no setting {step!r} at that place in the config")
            node[step] = {}
        node = node[step]
    return node


def _set(root: Any, path: list[Any], value: Any) -> None:
    parent = _walk(root, path[:-1], create=True)
    key = path[-1]
    if isinstance(key, int):
        if not isinstance(parent, list) or not -len(parent) <= key < len(parent):
            raise EditError(f"there is no item {key} to replace")
        parent[key] = value
    elif hasattr(parent, "keys"):
        parent[key] = value
    else:
        raise EditError(f"cannot set {key!r} inside a value that is not a section")


def _delete(root: Any, path: list[Any]) -> None:
    parent = _walk(root, path[:-1], create=False)
    key = path[-1]
    try:
        del parent[key]
    except (KeyError, IndexError, TypeError):
        raise EditError(f"there is nothing at {'.'.join(map(str, path))} to remove") from None


def check_unprotected_unchanged(before: str, after: str) -> None:
    """Refuse text whose protected settings differ from the shipped version."""
    old, new = to_plain(before), to_plain(after)
    for path in PROTECTED:
        if _get(old, path) != _get(new, path):
            raise EditError("the DDL, packs, and safety settings cannot be changed through the "
                            "UI; edit the project files directly")


def _get(data: Any, path: tuple[str, ...]) -> Any:
    for step in path:
        if not isinstance(data, dict) or step not in data:
            return None
        data = data[step]
    return data
