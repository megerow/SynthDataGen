"""The assistant's connection to the Claude API (the Messages API, with tool use).

The host is fixed, the key comes from the environment only, and errors name the host and the
status, never the key or the service's own text. The transport is injectable, so tests use a fake.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from typing import Any

from synthgen.assist.providers import AssistError, Message, Reply, ToolCall, ToolSpec
from synthgen.pools.providers import (
    ANTHROPIC_URL,
    ANTHROPIC_VERSION,
    ProviderError,
    Transport,
    UrllibTransport,
)

CHAT_TIMEOUT = 60.0
_STATUS = re.compile(r"^(HTTP \d{3}) from ([^\s:]+)")


def _friendly(exc: ProviderError) -> AssistError:
    """A message that is safe to show: what failed and where, not what the service said."""
    found = _STATUS.match(str(exc))
    if found:
        status, host = found.groups()
        hint = {"HTTP 401": " (the key was refused)",
                "HTTP 403": " (the key may not use this model)",
                "HTTP 404": " (the model was not found; the owner sets it in the locked settings)",
                "HTTP 429": " (too many requests; try again shortly)"}.get(status, "")
        return AssistError(f"The assistant could not be reached: {status} from {host}{hint}.")
    return AssistError("The assistant could not be reached. Check the network and try again.")


class ClaudeProvider:
    name = "anthropic"

    def __init__(self, model: str, *, env: Mapping[str, str] | None = None,
                 transport: Transport | None = None):
        env = os.environ if env is None else env
        key = str(env.get("ANTHROPIC_API_KEY", "")).strip()
        if not key:
            raise AssistError("ANTHROPIC_API_KEY is not set where the app runs.")
        if not model:
            raise AssistError("No assistant model is set in the locked settings.")
        self._key = key
        self.model = model
        self._transport = transport or UrllibTransport()

    def chat(self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec],
             max_tokens: int) -> Reply:
        payload: dict[str, Any] = {
            "model": self.model, "max_tokens": max_tokens, "system": system,
            "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
        }
        if tools:
            payload["tools"] = [{"name": t.name, "description": t.description,
                                 "input_schema": t.input_schema} for t in tools]
        headers = {"x-api-key": self._key, "anthropic-version": ANTHROPIC_VERSION}
        try:
            reply = self._transport.post_json(ANTHROPIC_URL, headers, payload, CHAT_TIMEOUT)
        except ProviderError as exc:
            raise _friendly(exc) from None
        return _parse(reply)


def _parse(reply: Any) -> Reply:
    if not isinstance(reply, dict) or not isinstance(reply.get("content"), list):
        raise AssistError("The assistant returned an unexpected reply.")
    text: list[str] = []
    calls: list[ToolCall] = []
    for block in reply["content"]:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            text.append(block["text"])
        elif block.get("type") == "tool_use" and isinstance(block.get("name"), str):
            args = block.get("input")
            calls.append(ToolCall(str(block.get("id", "")), block["name"],
                                  args if isinstance(args, dict) else {}))
    usage = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}

    def count(key: str) -> int:
        value = usage.get(key, 0)
        return value if isinstance(value, int) and not isinstance(value, bool) else 0

    return Reply("".join(text).strip(), tuple(calls), count("input_tokens"),
                 count("output_tokens"), str(reply.get("stop_reason") or ""))
