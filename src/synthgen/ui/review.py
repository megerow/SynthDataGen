"""Review and adopt drafts in the web app.

Analysts keep editing private drafts. A named approver (a locked list in the safety settings)
can open anyone's draft, read the difference from the shared config, see whether it still
generates cleanly, and adopt it. The server refuses everyone else, so hiding a button is never
the only protection. The user name is the operating-system user: a guardrail and an audit record
(every adoption is logged and the previous config is kept), not authentication.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import uuid
from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel

from synthgen.config import ConfigError, load_config
from synthgen.engine import GenerationError, generate_dataset
from synthgen.pools.store import PoolError
from synthgen.safety import SafetyError, load_safety, safety_for
from synthgen.ui.preview import MAX_PREVIEW_ROWS
from synthgen.ui.service import Service, UiError
from synthgen.validators import run_validators
from synthgen.workspace import _USER_UNSAFE, Project, WorkspaceError

_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
MAX_FINDINGS = 20


class AdoptBody(BaseModel):
    confirm: str = ""
    adopt_anyway: bool = False


def _iso(timestamp: float) -> str:
    return dt.datetime.fromtimestamp(timestamp, dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class ReviewService:
    def __init__(self, service: Service):
        self.service = service

    # --- who -------------------------------------------------------------------------------

    def can_approve(self) -> bool:
        """Return True if the asker is a named approver or in an approver group."""
        return self.service.is_approver()

    def _require_approver(self) -> None:
        if not self.can_approve():
            raise UiError("only a named approver can do this. The approvers are set by the owner "
                          "in the locked safety settings; use Export for review instead.", 403)

    def _draft_project(self, name: str, user: str, config: str) -> tuple[Project, str]:
        if not _ID.match(user):
            raise UiError("no such draft", 404)
        project = self.service.project(name)
        folder = _USER_UNSAFE.sub("_", user)
        try:
            if not project.draft_path(folder, config).is_file():
                raise UiError("no such draft", 404)
        except WorkspaceError:
            raise UiError("no such draft", 404) from None
        return project, folder

    # --- the queue -------------------------------------------------------------------------

    def queue(self) -> dict[str, Any]:
        settings = load_safety()
        me = _USER_UNSAFE.sub("_", self.service.user)
        approver = self.can_approve()
        entries: list[dict[str, Any]] = []
        for project in self.service.workspace.list_projects():
            folder = project.path / "drafts"
            if not folder.is_dir():
                continue
            for user_dir in sorted(p for p in folder.iterdir() if p.is_dir()):
                if not approver and user_dir.name != me:
                    continue                      # others only see their own drafts
                for config in project.configs:
                    draft = user_dir / config
                    if not draft.is_file():
                        continue
                    shared = project.config_path(config)
                    entries.append({
                        "project": project.name, "user": user_dir.name, "config": config,
                        "mine": user_dir.name == me, "edited_utc": _iso(draft.stat().st_mtime),
                        "changed": draft.read_bytes() != shared.read_bytes(),
                        "base": project.base_status(user_dir.name, config),
                    })
        entries.sort(key=lambda e: e["edited_utc"], reverse=True)
        return {"can_approve": approver, "approvers": list(settings.approvers),
                "approver_groups": list(settings.approver_groups),
                "user": self.service.user, "queue": entries}

    # --- looking at one draft --------------------------------------------------------------

    def detail(self, name: str, user: str, config: str) -> dict[str, Any]:
        self._require_approver()
        project, folder = self._draft_project(name, user, config)
        text = project.draft_path(folder, config).read_text(encoding="utf-8")
        problems = project.validate_text(text, config)
        return {
            "project": project.name, "user": folder, "config": config,
            "diff": project.diff_draft(folder, config),
            "base": project.base_status(folder, config), "problems": problems,
            "check": self._generation_check(project, text) if not problems else
            {"checked": False, "reason": "the draft has problems (listed above); fix them first"},
            "adoptions": project.adoptions(5),
        }

    @staticmethod
    def _generation_check(project: Project, text: str) -> dict[str, Any]:
        """Generate in memory from the draft and run every check, as Preview does."""
        scratch = project.path / f".review-{os.getpid()}-{uuid.uuid4().hex[:8]}.yaml"
        try:
            scratch.write_text(text, encoding="utf-8", newline="\n")
            config = load_config(scratch)
            total = sum(config.volume_for(t) for t in config.schema.tables)
            if total > MAX_PREVIEW_ROWS:
                return {"checked": False, "reason": f"it would generate {total:,} rows, too many "
                        "to check here; check it with a smaller preset on the Preview screen"}
            safety = safety_for(config)
            dataset = generate_dataset(config, safety)
            report = run_validators(dataset, safety)
        except (ConfigError, GenerationError, SafetyError, PoolError) as exc:
            return {"checked": True, "passed": False, "summary": {},
                    "findings": [str(exc).replace(str(scratch), "the draft")]}
        finally:
            scratch.unlink(missing_ok=True)
        return {"checked": True, "passed": report.passed, "summary": report.summary(),
                "findings": [str(f) for f in report.findings[:MAX_FINDINGS]]}

    # --- adopting --------------------------------------------------------------------------

    def adopt(self, name: str, user: str, config: str, body: AdoptBody) -> dict[str, Any]:
        self._require_approver()
        project, folder = self._draft_project(name, user, config)
        if body.confirm != project.name:
            raise UiError("type the project's exact name to confirm")
        base = project.base_status(folder, config)
        if base != "same" and not body.adopt_anyway:
            what = ("the shared settings were changed after this draft was started"
                    if base == "changed" else "it is not known which shared version this draft "
                    "was started from")
            raise UiError(f"{what}, so adopting it may undo someone else's change. Read the "
                          "difference and choose Adopt anyway if it is right.", 409)
        try:
            backup = project.adopt_draft(folder, config, by=self.service.user)
        except WorkspaceError as exc:
            raise UiError(str(exc)) from None
        return {"adopted": True, "project": project.name, "config": config,
                "draft_of": folder, "backup": backup.name}


def register_review_routes(app: FastAPI, service: Service) -> ReviewService:
    review = ReviewService(service)

    @app.get("/api/review")
    def queue() -> dict[str, Any]:
        return review.queue()

    @app.get("/api/review/{project}/{user}/{config}")
    def detail(project: str, user: str, config: str) -> dict[str, Any]:
        return review.detail(project, user, config)

    @app.post("/api/review/{project}/{user}/{config}/adopt")
    def adopt(project: str, user: str, config: str, body: AdoptBody) -> dict[str, Any]:
        return review.adopt(project, user, config, body)

    return review



