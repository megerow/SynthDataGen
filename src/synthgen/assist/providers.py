"""What the assistant needs from an AI service, as one small interface.

Claude is the only implementation today (``claude.py``). Another service would implement
``AssistProvider`` and be named in the locked ``assistant_provider`` setting; nothing else changes.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol


class AssistError(RuntimeError):
    """The AI service could not be used. The message is safe to show: it never holds a key or the
    service's own text."""


@dataclass(frozen=True)
class ToolSpec:
    """A tool the model may ask for. ``writes`` marks one that would change shared state; the
    registry refuses those (a change is only ever a proposal the user applies)."""

    name: str
    description: str
    input_schema: dict[str, Any]
    writes: bool = False


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass(frozen=True)
class Reply:
    text: str
    tool_calls: tuple[ToolCall, ...] = ()
    input_tokens: int = 0
    output_tokens: int = 0
    stop_reason: str = ""
    raw_blocks: tuple[dict[str, Any], ...] = field(default=(), repr=False)


Message = dict[str, str]          # {"role": "user" | "assistant", "content": "..."}


class AssistProvider(Protocol):
    name: str

    def chat(self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec],
             max_tokens: int) -> Reply: ...
