"""Everything the assistant is allowed to look at, in one object.

It holds the question, the schema (names), the config as plain settings, and messages. It has no
field for generated rows, preview rows, sample files or pool items, so nothing built from it can
contain them.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from synthgen.schema.model import Schema


@dataclass
class ChatInputs:
    question: str                                  # the user's latest message
    project: str
    user: str
    tab: str = ""                                  # the tab the user is looking at
    schema: Schema = field(default_factory=Schema)  # with the config's declared keys applied
    config: dict[str, Any] = field(default_factory=dict)       # plain settings (draft if any)
    config_problems: list[str] = field(default_factory=list)
    run_lines: list[str] = field(default_factory=list)         # a failed run's output
    hosts: tuple[str, ...] = ()                    # server names to hide (the locked allow-list)
    # What the tool's own rules noticed (the Suggestions panel's hints, as plain dicts). Worked out
    # from names and settings, never from data.
    findings: list[dict[str, Any]] = field(default_factory=list)
    # Checks a proposed edit against the user's current settings without saving anything: returns
    # {"ok", "problems", "diff"}. It is how a proposal is vetted; the model never sees its inputs.
    check_edit: Callable[[list[dict[str, Any]]], dict[str, Any]] | None = None
