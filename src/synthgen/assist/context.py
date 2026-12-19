"""What the model is shown: the parts of a question's context, masked and leak-checked.

Only four kinds of thing are ever built here (data classes): ``help`` (our own guide sections),
``names`` (table and column names), ``settings`` (the config, without safety or packs) and
``messages`` (validation findings and a failed run's output). Nothing here can reach generated or
preview rows, sample files or pool items: ``ChatInputs`` has no place to hold them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import yaml

from synthgen.assist import edits  # noqa: F401  (registers the propose_edit tool)
from synthgen.assist.corpus import load_sections
from synthgen.assist.hints import link_candidates
from synthgen.assist.inputs import ChatInputs
from synthgen.assist.registry import (
    TABS,
    ContextProvider,
    Task,
    register_context,
    register_task,
)
from synthgen.assist.search import search
from synthgen.safety import SafetySettings

MAX_DOC_CHARS = 9000
MAX_SECTION_CHARS = 2500
MAX_NAMES_CHARS = 6000
MAX_SETTINGS_CHARS = 8000
MAX_RUN_LINES = 40
MAX_NOTICED_CHARS = 4000
MAX_DESCRIPTION_CHARS = 6000
DOC_KEYS = ("description", "label", "column_docs")
MAX_CANDIDATES = 30
MAX_PROBLEMS = 10
_FILE_EXTENSIONS = {"json", "yaml", "yml", "sql", "md", "txt", "log", "csv", "xlsx", "py", "js",
                    "zip", "pool", "css", "html", "sqlite", "db"}

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_UNC = re.compile(r"\\\\[^\s\"'<>|]+")
_WIN_PATH = re.compile(r"\b[A-Za-z]:[\\/][^\s\"'<>|]*")
_UNIX_PATH = re.compile(
    r"(?<![\w.:/-])/(?:workspace|home|Users|opt|tmp|var|mnt|srv|root|usr|etc)(?:/[^\s\"'<>|]*)?")
_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_HOST = re.compile(r"\b[A-Za-z0-9][A-Za-z0-9-]*(?:\.[A-Za-z0-9-]+){2,}\b")


class ContextRefused(RuntimeError):
    """Part of the context cannot be sent (for example it holds a term on the denylist)."""


def mask(text: str, *, user: str = "", hosts: tuple[str, ...] = ()) -> str:
    """Replace what identifies a place or a person: addresses, paths, hosts and the user's name."""
    text = _EMAIL.sub("<email>", text)
    text = _UNC.sub("<path>", text)
    text = _WIN_PATH.sub("<path>", text)
    text = _UNIX_PATH.sub("<path>", text)
    text = _IP.sub("<ip>", text)
    for host in sorted((h for h in hosts if h), key=len, reverse=True):
        text = re.sub(re.escape(host), "<server>", text, flags=re.IGNORECASE)

    def host_or_file(match: re.Match[str]) -> str:
        word = match.group(0)
        return word if word.rsplit(".", 1)[-1].lower() in _FILE_EXTENSIONS else "<host>"

    text = _HOST.sub(host_or_file, text)
    names = {n for n in re.split(r"[\\/]", user) if len(n) >= 3}
    if len(user) >= 3:
        names.add(user)
    for name in names:
        text = re.sub(rf"(?<![\w]){re.escape(name)}(?![\w])", "<user>", text, flags=re.IGNORECASE)
    return text


def _cap(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 20].rstrip() + "\n… (cut short)"


# --- context providers ----------------------------------------------------------------------


def _guide(inputs: ChatInputs, _safety: SafetySettings) -> str:
    query = inputs.question
    if inputs.run_lines:                    # explaining a failure: look up what the output says
        query += " " + " ".join(inputs.run_lines[-6:])
    sections = [h.section for h in search(query, 4)]
    if not sections and inputs.tab in TABS:
        sections = [s for s in load_sections() if (s.route or {}).get("tab") == inputs.tab][:2]
    out: list[str] = []
    used = 0
    for s in sections:
        body = _cap(s.plain, MAX_SECTION_CHARS)
        piece = f"[{s.id}] {s.crumb}\n{body}"
        if used + len(piece) > MAX_DOC_CHARS:
            break
        out.append(piece)
        used += len(piece)
    return "\n\n".join(out)


def _names(inputs: ChatInputs, _safety: SafetySettings) -> str:
    lines: list[str] = []
    for table in inputs.schema.tables.values():
        keys = {c.lower() for c in table.primary_key}
        cols = ", ".join(
            f"{c.name} {c.data_type}{' PK' if c.name.lower() in keys else ''}"
            f"{'' if c.nullable else ' NOT NULL'}" for c in table.columns)
        lines.append(f"{table.full_name}({cols})")
        for fk in table.foreign_keys:
            kind = " (declared in settings)" if fk.declared else ""
            lines.append(f"  link: {', '.join(fk.columns)} -> {fk.ref_table}"
                         f"({', '.join(fk.ref_columns)}){kind}")
    return _cap("\n".join(lines), MAX_NAMES_CHARS)


def _without_documentation(tables: Any) -> Any:
    """The ``tables`` setting minus the words people wrote (descriptions, labels): those are their
    own data class and are sent only for the ontology-labels task."""
    if not isinstance(tables, dict):
        return tables
    return {name: ({k: v for k, v in overlay.items() if k not in DOC_KEYS}
                   if isinstance(overlay, dict) else overlay)
            for name, overlay in tables.items()}


def _settings(inputs: ChatInputs, _safety: SafetySettings) -> str:
    cfg = {k: v for k, v in inputs.config.items() if k not in ("safety", "packs")}
    if "tables" in cfg:
        cfg["tables"] = _without_documentation(cfg["tables"])
    head = f"The person is on the {inputs.tab or 'overview'} tab of project {inputs.project}.\n"
    body = yaml.safe_dump(cfg, sort_keys=False, default_flow_style=False, allow_unicode=True)
    return head + _cap(body, MAX_SETTINGS_CHARS)


# Findings worked out from the settings; they are left out when the owner has not allowed settings.
_BY_SETTINGS = {"needs-generator", "config-problems", "pool-missing", "pool-not-approved"}


def _noticed(inputs: ChatInputs, safety: SafetySettings) -> str:
    """What the tool's fixed rules found: candidate links between tables (from names alone), and,
    when the owner allows settings, the other findings of the Suggestions panel."""
    lines: list[str] = []
    candidates = link_candidates(inputs.schema)
    if candidates:
        lines.append("Possible links between tables that the DDL does not state and the settings "
                     "have not declared. They are guesses from the names and types; the person "
                     "must confirm each:")
        for c in candidates[:MAX_CANDIDATES]:
            lines.append(f"- {c.table}.{c.column} -> {c.parent}.{c.parent_column}: {c.reason}")
    if "settings" in safety.assistant.data_classes:
        other = [f for f in inputs.findings
                 if f.get("id") != "link-candidates" and any(
                     str(f.get("id", "")).startswith(k) for k in _BY_SETTINGS)]
        if other:
            lines.append("Other things the tool noticed:")
            lines += [f"- {f.get('text', '')} {f.get('why', '')}".rstrip() for f in other]
    return _cap("\n".join(lines), MAX_NOTICED_CHARS)


def _descriptions(inputs: ChatInputs, _safety: SafetySettings) -> str:
    """The labels and descriptions people wrote for tables and columns, one line each. Only these
    two kinds of text are read from the settings; nothing else under ``tables`` is."""
    tables = inputs.config.get("tables")
    if not isinstance(tables, dict):
        return ""
    lines: list[str] = []

    def line(name: str, note: Any) -> None:
        """Add one line for ``name`` holding its label and description, if it has any."""
        if not isinstance(note, dict):
            return
        label, text = note.get("label"), note.get("description")
        parts = []
        if isinstance(label, str) and label.strip():
            parts.append(f"label: {label.strip()}")
        if isinstance(text, str) and text.strip():
            parts.append(" ".join(text.split()))
        if parts:
            lines.append(f"{name}: " + "; ".join(parts))

    for tname, overlay in tables.items():
        if not isinstance(overlay, dict):
            continue
        line(str(tname), overlay)
        columns = overlay.get("column_docs")
        for cname, note in (columns.items() if isinstance(columns, dict) else ()):
            line(f"{tname}, column {cname}", note)
    return _cap("\n".join(lines), MAX_DESCRIPTION_CHARS)


def _messages(inputs: ChatInputs, _safety: SafetySettings) -> str:
    parts: list[str] = []
    if inputs.config_problems:
        parts.append("Problems the settings check found:\n" + "\n".join(
            f"- {p}" for p in inputs.config_problems[:MAX_PROBLEMS]))
    if inputs.run_lines:
        parts.append("The end of the last run's output:\n" + "\n".join(
            inputs.run_lines[-MAX_RUN_LINES:]))
    return "\n\n".join(parts)


register_context(ContextProvider("guide", "help", _guide))
register_context(ContextProvider("names", "names", _names))
register_context(ContextProvider("suggestions", "names", _noticed))
register_context(ContextProvider("settings", "settings", _settings))
register_context(ContextProvider("messages", "messages", _messages))
register_context(ContextProvider("descriptions", "descriptions", _descriptions))
ALL_CONTEXT = ("guide", "names", "suggestions", "settings", "messages")
register_task(Task("ask", "ask", ALL_CONTEXT, ("open_tab",)))
register_task(Task("propose_edit", "propose_edit", ALL_CONTEXT, ("open_tab", "propose_edit")))
register_task(Task("explain_failure", "explain_failure", ALL_CONTEXT,
                   ("open_tab", "propose_edit")))
# Names and the words people wrote only: no guide, settings, findings or run output.
register_task(Task("ontology_labels", "ontology_labels", ("names", "descriptions"),
                   ("propose_edit",)))


# --- assembling ------------------------------------------------------------------------------


@dataclass(frozen=True)
class ContextPart:
    id: str
    data_class: str
    text: str


def build_context(task: Task, inputs: ChatInputs, safety: SafetySettings) -> list[ContextPart]:
    """The task's context parts the owner allows, masked; refused if one holds a denylisted term."""
    from synthgen.assist.registry import CONTEXT

    allowed = set(safety.assistant.data_classes)
    parts: list[ContextPart] = []
    for cid in task.context:
        provider = CONTEXT[cid]
        if provider.data_class not in allowed:
            continue
        text = provider.build(inputs, safety).strip()
        if provider.data_class != "help":
            text = mask(text, user=inputs.user, hosts=inputs.hosts).strip()
            if safety.find(text):
                raise ContextRefused(
                    f"The {provider.data_class} of this project contain a term on the locked "
                    "denylist, so the assistant cannot be used here. Search and suggestions "
                    "still work.")
        if text:
            parts.append(ContextPart(cid, provider.data_class, text))
    return parts
