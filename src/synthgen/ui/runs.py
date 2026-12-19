"""Runs started from the UI: the same CLI commands, in a subprocess, with output streamed back.

The UI never reimplements generation: it launches ``synthgen`` with the chosen options, so a
run from the browser behaves exactly like one from a terminal, and every safety check applies.
Outputs go under ``<project>/runs/<user>/<run id>/``; the UI never accepts a path from the user.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

from synthgen.loaders.auth import AUTH_MODES, ENV_SQL_PWD, ENV_SQL_UID, sql_login_status
from synthgen.loaders.base import LoadError
from synthgen.loaders.databases import require_database_allowed
from synthgen.safety import host_allowed, load_safety
from synthgen.ui.service import Service, UiError
from synthgen.workspace import Workspace

FORMATS = ("csv", "json", "sql", "xlsx")
MAX_CONCURRENT = 3
MAX_LINES = 5000
_ID = re.compile(r"^[0-9a-f]{12}$")
_DB = re.compile(r"^[A-Za-z0-9_.\-]{1,128}$")
_TABLE = re.compile(r"^[A-Za-z0-9_. \-]{1,128}$")


class RunBody(BaseModel):
    project: str
    config: str = "config.yaml"
    action: Literal["validate", "generate", "load_sqlite", "load_sqlserver"]
    preset: str | None = None
    use_draft: bool = True
    formats: list[str] = ["csv"]
    sqlserver: str | None = None
    database: str | None = None
    auth: str | None = None
    replace: bool = False
    existing_schema: bool = False
    skip_tables: list[str] = []          # tables this run leaves out (added to the config's list)
    empty_first: bool = False            # delete the rows of the tables about to be filled
    confirm_database: str | None = None  # the database name, typed again, to confirm that
    plan_only: bool = False              # show what would be emptied and skipped, then stop


@dataclass
class Run:
    id: str
    project: str
    config: str
    action: str
    preset: str | None
    user: str
    directory: Path
    used_draft: bool
    created_utc: str
    status: str = "running"
    exit_code: int | None = None
    lines: list[str] = field(default_factory=list)
    created_ns: int = field(default_factory=time.time_ns)  # orders runs started in one second
    process: subprocess.Popen | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def meta(self) -> dict[str, Any]:
        return {"id": self.id, "project": self.project, "config": self.config,
                "action": self.action, "preset": self.preset, "user": self.user,
                "used_draft": self.used_draft, "created_utc": self.created_utc,
                "status": self.status, "exit_code": self.exit_code, "created_ns": self.created_ns}


def _table_options(body: RunBody) -> list[str]:
    options: list[str] = []
    for name in body.skip_tables:
        options += ["--skip-table", name]
    if body.empty_first:
        options.append("--empty-first")
        if body.confirm_database:
            options += ["--confirm-database", body.confirm_database]
    if body.plan_only:
        options.append("--plan")
    return options


def _utc() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class RunManager:
    def __init__(self, workspace: Workspace, service: Service):
        self.workspace = workspace
        self.service = service
        self.runs: dict[str, Run] = {}
        self._lock = threading.Lock()

    def active_for(self, project_name: str) -> bool:
        return any(r.project == project_name and r.status in {"running", "cancelling"}
                   for r in self.runs.values())

    # --- starting --------------------

    def start(self, body: RunBody) -> Run:
        project = self.service.project(body.project)
        formats = [f for f in body.formats if f in FORMATS] if body.action == "generate" else []
        if body.action == "generate" and not formats:
            raise UiError(f"choose at least one format: {', '.join(FORMATS)}")
        self._check_tables(body)
        if body.action == "load_sqlserver":
            self._check_sqlserver(body)
        with self._lock:
            if sum(r.status == "running" for r in self.runs.values()) >= MAX_CONCURRENT:
                raise UiError("the server is busy with other runs; try again in a minute or two",
                              429)
            run_id = uuid.uuid4().hex[:12]
            directory = project.path / "runs" / self.service.user / run_id
            directory.mkdir(parents=True)
            config_path, used_draft = self.service.materialize(body.project, body.config,
                                                               body.use_draft)
            run = Run(run_id, body.project, body.config, body.action, body.preset,
                      self.service.user, directory, used_draft, _utc())
            self.runs[run_id] = run
        command = self._command(body, config_path, directory, formats)
        run.lines.append("$ " + " ".join(["synthgen", *command[3:]]))
        self._save(run)
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8",
               "SYNTHGEN_WORKSPACE": str(self.workspace.root)}
        run.process = subprocess.Popen(  # noqa: S603
            command, cwd=directory, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace")
        threading.Thread(target=self._pump, args=(run, config_path if used_draft else None),
                         daemon=True).start()
        return run

    def start_pool_build(self, project_name: str, spec_path: Path, out_dir: Path) -> Run:
        """Run ``synthgen pool build`` for a spec in a subprocess, like any other run.

        The provider key stays in the environment of this process and is inherited by the child;
        nothing here reads it.
        """
        project = self.service.project(project_name)
        with self._lock:
            if sum(r.status == "running" for r in self.runs.values()) >= MAX_CONCURRENT:
                raise UiError("several runs are already in progress; wait for one to finish", 429)
            run_id = uuid.uuid4().hex[:12]
            directory = project.path / "runs" / self.service.user / run_id
            directory.mkdir(parents=True)
            run = Run(run_id, project_name, spec_path.name, "pool_build", None,
                      self.service.user, directory, False, _utc())
            self.runs[run_id] = run
        command = [sys.executable, "-m", "synthgen.cli", "pool", "build", str(spec_path),
                   "--out", str(out_dir)]
        run.lines.append("$ " + " ".join(["synthgen", *command[3:]]))
        self._save(run)
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8",
               "SYNTHGEN_WORKSPACE": str(self.workspace.root)}
        run.process = subprocess.Popen(  # noqa: S603
            command, cwd=directory, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace")
        threading.Thread(target=self._pump, args=(run, None), daemon=True).start()
        return run

    @staticmethod
    def _check_tables(body: RunBody) -> None:
        loads = body.action in {"load_sqlite", "load_sqlserver"}
        if not loads and (body.skip_tables or body.empty_first or body.plan_only):
            raise UiError("skipping or emptying tables only applies to a database load")
        for name in body.skip_tables:
            if not _TABLE.match(name):
                raise UiError(f"{name!r} is not a plain table name")
        if body.plan_only and body.action != "load_sqlserver":
            raise UiError("the plan is for SQL Server loads")
        if not body.empty_first:
            return
        if body.action != "load_sqlserver":
            raise UiError("emptying tables first is for SQL Server loads into existing tables")
        if not body.existing_schema:
            raise UiError("emptying tables first needs 'the tables already exist'")
        if body.replace:
            raise UiError("choose either replace or emptying tables first, not both")
        if not load_safety().allow_empty_tables:
            raise UiError("emptying tables before a load is not enabled. It is switched on only "
                          "in the locked safety settings (allow_empty_tables), by the owner.",
                          403)
        if not body.plan_only and body.confirm_database != body.database:
            raise UiError("type the database name to confirm that the tables are emptied")

    def _check_sqlserver(self, body: RunBody) -> None:
        if not body.sqlserver or not body.database:
            raise UiError("choose a SQL Server and a database name")
        if not _DB.match(body.database):
            raise UiError("the database name may only contain letters, digits, '_', '.', '-'")
        if not host_allowed(body.sqlserver, load_safety()):
            raise UiError(f"{body.sqlserver!r} is not on the list of permitted SQL Servers; "
                          "that list is locked and set by the deployment", 403)
        try:
            require_database_allowed(body.database, load_safety())
        except LoadError as exc:
            raise UiError(str(exc), 403) from None
        if body.auth and body.auth not in AUTH_MODES:
            raise UiError(f"sign-in must be one of: {', '.join(AUTH_MODES)}")
        if body.auth == "windows" and os.environ.get("SYNTHGEN_IN_DOCKER"):
            raise UiError("Windows sign-in is not available in the Docker image (it needs a "
                          "Windows machine joined to the domain). Use a SQL login or device-code "
                          "sign-in, or run the app on your Windows machine.")
        if body.auth == "windows" and not load_safety().windows_authentication:
            raise UiError("Windows sign-in is not enabled. It is switched on only in the locked "
                          "safety settings, by the owner; use browser sign-in instead.", 403)
        if body.auth == "sql":
            if not load_safety().sql_authentication:
                raise UiError("SQL login is not enabled. It is switched on only in the locked "
                              "safety settings, by the owner; use browser sign-in instead.", 403)
            if not sql_login_status(os.environ):
                raise UiError(f"SQL login needs {ENV_SQL_UID} and {ENV_SQL_PWD} to be set in the "
                              "environment the app was started from (they are never typed here)")

    @staticmethod
    def _command(body: RunBody, config: Path, directory: Path, formats: list[str]) -> list[str]:
        base = [sys.executable, "-m", "synthgen.cli"]
        preset = ["--preset", body.preset] if body.preset else []
        if body.action == "validate":
            return [*base, "validate", str(config), *preset]
        if body.action == "generate":
            return [*base, "generate", str(config), *preset, "--out", str(directory / "data"),
                    "--format", ",".join(formats), "--force"]
        if body.action == "load_sqlite":
            return [*base, "load", str(config), *preset, "--sqlite", str(directory / "dev.db"),
                    *_table_options(body)]
        command = [*base, "load", str(config), *preset, "--sqlserver", body.sqlserver or "",
                   "--database", body.database or ""]
        if body.auth:
            command += ["--auth", body.auth]
        if body.replace:
            command.append("--replace")
        if body.existing_schema:
            command.append("--existing-schema")
        command += _table_options(body)
        return command

    # --- running --------------------

    def _pump(self, run: Run, scratch: Path | None) -> None:
        assert run.process is not None and run.process.stdout is not None
        log = (run.directory / "output.log").open("w", encoding="utf-8", newline="\n")
        try:
            for line in run.process.stdout:
                text = line.rstrip("\n")
                with run.lock:
                    run.lines.append(text)
                    if len(run.lines) > MAX_LINES:
                        del run.lines[1:len(run.lines) - MAX_LINES + 1]
                log.write(text + "\n")
                log.flush()
            code = run.process.wait()
        finally:
            log.close()
            if scratch is not None:
                scratch.unlink(missing_ok=True)
        run.exit_code = code
        run.status = "succeeded" if code == 0 else ("cancelled" if code in (-15, 1)
                                                    and run.status == "cancelling" else "failed")
        self._save(run)

    def cancel(self, run_id: str) -> Run:
        run = self.get(run_id)
        if run.status == "running" and run.process is not None:
            run.status = "cancelling"
            run.process.terminate()
        return run

    def _save(self, run: Run) -> None:
        (run.directory / "run.json").write_text(json.dumps(run.meta(), indent=2), encoding="utf-8")

    # --- looking things up --------------------

    def get(self, run_id: str) -> Run:
        if not _ID.match(run_id):
            raise UiError("no such run", 404)
        run = self.runs.get(run_id)
        if run is None:
            run = self._load_from_disk(run_id)
        if run is None or run.user != self.service.user:   # a run is its owner's alone
            raise UiError("no such run", 404)
        return run

    def _load_from_disk(self, run_id: str) -> Run | None:
        for project in self.workspace.list_projects():
            meta_file = project.path / "runs" / self.service.user / run_id / "run.json"
            if meta_file.is_file():
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                run = Run(run_id, meta["project"], meta["config"], meta["action"],
                          meta.get("preset"), meta["user"], meta_file.parent,
                          meta.get("used_draft", False), meta["created_utc"],
                          meta.get("status", "failed"), meta.get("exit_code"),
                          created_ns=meta.get("created_ns", 0))
                log = meta_file.parent / "output.log"
                if log.is_file():
                    run.lines = log.read_text(encoding="utf-8").splitlines()
                if run.status == "running":  # the app restarted mid-run
                    run.status = "failed"
                return run
        return None

    def history(self, project_name: str) -> list[dict[str, Any]]:
        project = self.service.project(project_name)
        folder = project.path / "runs" / self.service.user
        items: list[dict[str, Any]] = []
        if folder.is_dir():
            for meta_file in folder.glob("*/run.json"):
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                live = self.runs.get(meta["id"])
                if live is not None:
                    meta = live.meta()
                items.append({**meta, **self._manifest_summary(meta_file.parent)})
        return sorted(items, key=lambda m: (m["created_utc"], m.get("created_ns", 0)), reverse=True)

    @staticmethod
    def _manifest_summary(directory: Path) -> dict[str, Any]:
        for candidate in (directory / "data" / "manifest.json",
                          directory / "dev.db.manifest.json"):
            if candidate.is_file():
                m = json.loads(candidate.read_text(encoding="utf-8"))
                return {"rows": sum(m["row_counts"].values()),
                        "validation_passed": m["validation"]["passed"],
                        "dataset_sha256": m["dataset_sha256"][:16],
                        "target": (m.get("target") or {}).get("type")}
        return {}

    def files(self, run: Run) -> list[dict[str, Any]]:
        out = []
        for path in sorted(run.directory.rglob("*")):
            if path.is_file() and path.name not in {"run.json", "output.log"}:
                out.append({"path": path.relative_to(run.directory).as_posix(),
                            "bytes": path.stat().st_size})
        return out

    def file_path(self, run: Run, relative: str) -> Path:
        target = (run.directory / relative).resolve()
        if not target.is_file() or not target.is_relative_to(run.directory.resolve()) \
                or target.name in {"run.json"}:
            raise UiError("no such file", 404)
        return target

    def zip_outputs(self, run: Run) -> Path:
        archive = run.directory / f"{run.id}-files.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            for item in self.files(run):
                if item["path"] != archive.name:
                    bundle.write(run.directory / item["path"], item["path"])
        return archive


def register_run_routes(app: FastAPI, service: Service, runs: RunManager) -> None:
    @app.post("/api/runs")
    def start(body: RunBody) -> dict[str, Any]:
        return runs.start(body).meta()

    @app.get("/api/runs/{run_id}")
    def status(run_id: str, after: int = 0) -> dict[str, Any]:
        run = runs.get(run_id)
        with run.lock:
            lines = run.lines[max(after, 0):]
            total = len(run.lines)
        return {**run.meta(), "lines": lines, "next": total,
                "files": runs.files(run) if run.status not in {"running", "cancelling"} else []}

    @app.post("/api/runs/{run_id}/cancel")
    def cancel(run_id: str) -> dict[str, Any]:
        return runs.cancel(run_id).meta()

    @app.get("/api/runs/{run_id}/files/{path:path}")
    def download(run_id: str, path: str) -> FileResponse:
        file = runs.file_path(runs.get(run_id), path)
        return FileResponse(file, filename=file.name)

    @app.get("/api/runs/{run_id}/download")
    def download_all(run_id: str) -> FileResponse:
        archive = runs.zip_outputs(runs.get(run_id))
        return FileResponse(archive, media_type="application/zip", filename=archive.name)

    @app.get("/api/projects/{name}/runs")
    def history(name: str) -> list[dict[str, Any]]:
        return runs.history(name)
