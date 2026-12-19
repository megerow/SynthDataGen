"""Help from the app itself: search the user guide (no AI), read a section, and project hints.

Everything here is deterministic and local. The assistant that talks to an AI service is a separate,
opt-in part (see docs/specs/ai-assist).
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from typing import Any

import yaml
from fastapi import FastAPI
from pydantic import BaseModel, Field

from synthgen import exclusion
from synthgen.assist.audit import AuditLog
from synthgen.assist.corpus import Section, section_by_id
from synthgen.assist.hints import ProjectState, build_hints
from synthgen.assist.inputs import ChatInputs
from synthgen.assist.search import search
from synthgen.assist.service import AssistRefused, make_provider, provider_ready, run_chat
from synthgen.docs.snapshot import read_snapshot
from synthgen.fsutil import read_script
from synthgen.pools.providers import Transport
from synthgen.safety import load_safety
from synthgen.schema import parse_ddl
from synthgen.schema.additions import add_from_settings
from synthgen.schema.declared import apply_declared_fks
from synthgen.ui.configedit import EditError, apply_ops, to_plain
from synthgen.ui.docs import description_leaks
from synthgen.ui.pools import PoolService
from synthgen.ui.runs import RunManager
from synthgen.ui.service import Service, UiError

MAX_QUERY = 200
MAX_RESULTS = 10
MAX_RUN_LINES = 80
MAX_SHOWN = 600       # characters of a value shown in a proposed change


def section_summary(section: Section) -> dict[str, Any]:
    return {"id": section.id, "title": section.title, "crumb": section.crumb,
            "route": section.route}


def load_project_state(service: Service, pools: PoolService, name: str, config: str,
                       previewed: bool = False) -> ProjectState:
    """What the rules (and the assistant) may look at, from the user's current settings (their
    draft, if any): the schema with declared links, the settings as plain data, and problems."""
    project = service._project_config(name, config)
    payload = service.config(name, config)
    data = payload["data"] if isinstance(payload["data"], dict) else {}
    schema = parse_ddl(read_script(project.ddl_path))
    add_from_settings(schema, data)
    declared = (data.get("schema") or {}).get("declared_fks") or []
    if isinstance(declared, list):
        apply_declared_fks(schema, [d for d in declared if _declared_ok(d)])
    schema = exclusion.for_screens(schema, data)
    return ProjectState(
        schema=schema, config=data, config_problems=list(payload["errors"]),
        pools=pools.list_pools(name), has_draft=payload["has_draft"],
        draft_base=project.base_status(service.user, config) if payload["has_draft"] else "same",
        previewed=previewed, exported=read_snapshot(project.path))


def project_hints(service: Service, pools: PoolService, name: str, config: str,
                  previewed: bool) -> dict[str, Any]:
    state = load_project_state(service, pools, name, config, previewed)
    return {"hints": [h.to_dict() for h in build_hints(state)]}


def _declared_ok(entry: Any) -> bool:
    from synthgen.ui.service import _declared_shape_ok
    return _declared_shape_ok(entry)


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatBody(BaseModel):
    task: str = "ask"
    messages: list[ChatMessage] = Field(max_length=500)
    tab: str = ""
    config: str = "config.yaml"
    run_id: str | None = None             # the failed run to explain (explain_failure)


def _value_at(data: Any, path: list[Any]) -> Any:
    for step in path:
        try:
            data = data[step]
        except (KeyError, IndexError, TypeError):
            return None
    return data


def _shown(value: Any, empty: str) -> str:
    if value is None:
        return empty
    if isinstance(value, str):
        text = value
    elif isinstance(value, bool | int | float):
        text = json.dumps(value)                     # a plain value, without YAML's "..." marker
    else:
        text = yaml.safe_dump(value, default_flow_style=False, allow_unicode=True,
                              sort_keys=False).strip()
    return text if len(text) <= MAX_SHOWN else text[: MAX_SHOWN - 1] + "…"


def make_check_edit(project: Any, config: str, text: str):
    """A checker for proposed edits: applies them to a copy of the user's current settings and
    reports what would change and whether the settings still pass the check. Saves nothing."""
    before_problems = project.validate_text(text, config)
    before_data = to_plain(text)
    before_leaks = description_leaks(before_data, load_safety())

    def check(ops: list[dict[str, Any]]) -> dict[str, Any]:
        try:
            new_text = apply_ops(text, ops)
            after_data = to_plain(new_text)
        except EditError as exc:
            return {"ok": False, "problems": [str(exc)], "diff": []}
        problems = [p for p in project.validate_text(new_text, config) if p not in before_problems]
        blocked = [h for h in description_leaks(after_data, load_safety())
                   if h not in before_leaks]
        problems += [f"{h} would match the blocked-terms list or look like a real identifier"
                     for h in blocked]
        diff = [{"path": " › ".join(str(p) for p in op["path"]),
                 "before": _shown(_value_at(before_data, op["path"]), "(not set)"),
                 "after": _shown(_value_at(after_data, op["path"]), "(removed)")}
                for op in ops]
        return {"ok": not problems, "problems": problems[:5], "diff": diff}

    return check


class AssistApi:
    """The assistant's endpoints. ``env`` and ``transport`` can be replaced in tests."""

    def __init__(self, service: Service, pools: PoolService, runs: RunManager):
        self.service = service
        self.pools = pools
        self.runs = runs
        self.env: Mapping[str, str] = os.environ
        self.transport: Transport | None = None
        self.audit = AuditLog(service.workspace.root / "assist.log")

    def status(self) -> dict[str, Any]:
        safety = load_safety()
        a = safety.assistant
        ready, reason = provider_ready(safety, self.env)
        return {"enabled": a.enabled, "ready": ready, "reason": reason, "model": a.model,
                "user": self.service.user,
                "tasks": list(a.tasks), "max_messages": a.max_messages,
                "history_messages": a.history_messages}

    def _failed_run_lines(self, name: str, run_id: str | None) -> list[str]:
        """The end of a failed run's output (this user's run of this project only)."""
        if not run_id:
            raise UiError("choose the run to explain")
        run = self.runs.get(run_id)
        if run.project != name or run.user != self.service.user:
            raise UiError("no such run", 404)
        if run.status != "failed":
            raise UiError("There is no failed run to explain.")
        return list(run.lines[-MAX_RUN_LINES:])

    def chat(self, name: str, body: ChatBody) -> dict[str, Any]:
        safety = load_safety()
        ready, reason = provider_ready(safety, self.env)
        if not ready:
            raise UiError(reason, 403 if not safety.assistant.enabled else 503)
        if body.task not in safety.assistant.tasks:        # before looking at anything else
            raise UiError("The owner has not allowed the assistant to do that.", 403)
        state = load_project_state(self.service, self.pools, name, body.config)
        inputs = ChatInputs(
            question="", project=name, user=self.service.user, tab=body.tab[:30],
            schema=state.schema, config=state.config, config_problems=state.config_problems,
            findings=[h.to_dict() for h in build_hints(state)],
            hosts=tuple(dict.fromkeys([*safety.sql_hosts, *safety.trust_cert_hosts])))
        project = self.service._project_config(name, body.config)
        inputs.check_edit = make_check_edit(
            project, body.config, project.read_config_text(self.service.user, body.config))
        if body.task == "explain_failure":
            inputs.run_lines = self._failed_run_lines(name, body.run_id)
        try:
            provider = make_provider(safety, self.env, self.transport)
            result = run_chat(body.task, [m.model_dump() for m in body.messages], inputs, safety,
                              provider, self.audit)
        except AssistRefused as exc:
            raise UiError(str(exc), exc.status) from None
        return result.to_dict()


def register_assist_routes(app: FastAPI, service: Service, pools: PoolService,
                           runs: RunManager) -> AssistApi:
    api = AssistApi(service, pools, runs)

    @app.get("/api/assist/status")
    def assist_status() -> dict[str, Any]:
        return api.status()

    @app.post("/api/projects/{name}/assist/chat")
    def assist_chat(name: str, body: ChatBody) -> dict[str, Any]:
        return api.chat(name, body)

    @app.get("/api/projects/{name}/hints")
    def hints(name: str, config: str = "config.yaml", previewed: bool = False) -> dict[str, Any]:
        return project_hints(service, pools, name, config, previewed)

    @app.get("/api/assist/search")
    def assist_search(q: str = "", limit: int = 5) -> dict[str, Any]:
        query = q.strip()
        if len(query) > MAX_QUERY:
            raise UiError(f"the question is longer than {MAX_QUERY} characters")
        hits = search(query, max(1, min(limit, MAX_RESULTS)))
        return {"query": query, "results": [
            {**section_summary(h.section), "snippet": h.snippet, "terms": list(h.terms)}
            for h in hits]}

    @app.get("/api/assist/sections/{section_id}")
    def assist_section(section_id: str) -> dict[str, Any]:
        section = section_by_id(section_id)
        if section is None:
            raise UiError("there is no such section of the guide", 404)
        return {**section_summary(section), "text": section.plain}

    return api
