"""Tasks, tools and context providers: how the assistant is extended without being rewritten.

* A **task** is one thing the assistant can do (its prompt, the context it needs, the tools it
  may use). The locked ``assistant_tasks`` setting says which are on.
* A **context provider** builds one part of what the model is shown and declares its **data
  class** (``help``, ``names``, ``settings``, ``messages``, ``descriptions``). The locked
  ``assistant_data_classes`` setting says which classes may be sent at all.
* A **tool** is something the model may ask for. It never changes anything: its result is an
  *action* for the page to offer (an open-this-tab button, or later a proposed edit the user
  applies).
  Registering a tool that writes shared state is refused.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from synthgen.assist.inputs import ChatInputs
from synthgen.assist.providers import ToolSpec
from synthgen.safety import ASSISTANT_DATA_CLASSES, ASSISTANT_TASKS, SafetySettings

PROMPTS = Path(__file__).with_name("prompts")
TABS = ("overview", "settings", "rules", "pools", "samples", "preview", "run", "history", "drafts")
SETTINGS_SECTIONS = ("general", "volumes", "columns", "distributions", "presets", "relationships",
                     "loading")


class PolicyError(RuntimeError):
    """Something was registered that the assistant's rules do not allow."""


@dataclass(frozen=True)
class Prompt:
    name: str
    version: int
    text: str


def load_prompt(name: str) -> Prompt:
    raw = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    found = re.match(r"<!--\s*version:\s*(\d+)\s*-->\s*\n", raw)
    if not found:
        raise PolicyError(f"prompt {name} has no version line")
    return Prompt(name, int(found.group(1)), raw[found.end():].strip())


@dataclass(frozen=True)
class Tool:
    spec: ToolSpec
    to_action: Callable[[dict[str, Any], ChatInputs], dict[str, Any] | None]


@dataclass(frozen=True)
class ContextProvider:
    id: str
    data_class: str
    build: Callable[[ChatInputs, SafetySettings], str]


@dataclass(frozen=True)
class Task:
    id: str
    prompt: str
    context: tuple[str, ...]
    tools: tuple[str, ...] = ()


TOOLS: dict[str, Tool] = {}
CONTEXT: dict[str, ContextProvider] = {}
TASKS: dict[str, Task] = {}


def register_tool(tool: Tool) -> Tool:
    if tool.spec.writes:
        raise PolicyError(f"tool {tool.spec.name} would change shared state; a change must be a "
                          "proposal the user applies")
    TOOLS[tool.spec.name] = tool
    return tool


def register_context(provider: ContextProvider) -> ContextProvider:
    if provider.data_class not in ASSISTANT_DATA_CLASSES:
        raise PolicyError(
            f"context {provider.id} has an unknown data class {provider.data_class!r}")
    CONTEXT[provider.id] = provider
    return provider


def register_task(task: Task) -> Task:
    if task.id not in ASSISTANT_TASKS:
        raise PolicyError(f"task {task.id} is not one the locked settings know")
    missing = [c for c in task.context if c not in CONTEXT]
    missing += [t for t in task.tools if t not in TOOLS]
    if missing:
        raise PolicyError(f"task {task.id} uses unregistered parts: {', '.join(missing)}")
    load_prompt(task.prompt)
    TASKS[task.id] = task
    return task


# --- the tool every version has: offer a button that opens a screen ---------------------------


def _open_tab(args: dict[str, Any], _inputs: ChatInputs) -> dict[str, Any] | None:
    tab = args.get("tab")
    if tab not in TABS:
        return None
    route: dict[str, str] = {"tab": tab}
    section = args.get("section")
    if tab == "settings" and section in SETTINGS_SECTIONS:
        route["section"] = section
    return {"type": "open_tab", "route": route}


register_tool(Tool(
    ToolSpec("open_tab",
             "Offer the person a button that opens a screen of the app. Use it when opening a "
             "screen would help. It does not change anything.",
             {"type": "object", "properties": {
                 "tab": {"type": "string", "enum": list(TABS)},
                 "section": {"type": "string", "enum": list(SETTINGS_SECTIONS),
                             "description": "Only for the settings tab."}},
              "required": ["tab"]}),
    _open_tab))
