"""The sample-file library in the web app.

Everyone can see the samples and download one to look at it. Only a named approver can add a
sample to the shared library or remove one, because a sample is data and must be fictional: an
uploaded real document would break the tool's one rule. Every addition is checked (size, type,
content, the leak check on any text in it) and logged.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import yaml
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import Response

from synthgen.fsutil import atomic_write_text
from synthgen.safety import load_safety
from synthgen.samples import (
    ALLOWED_TYPES,
    MANIFEST,
    MAX_PROJECT_BYTES,
    MAX_PROJECT_FILES,
    MAX_SAMPLE_BYTES,
    MAX_TAGS,
    SampleError,
    clean_tags,
    content_problem,
    load_library,
    readable_text,
    valid_name,
)
from synthgen.ui.service import Service, UiError

LOG = "additions.log"
PROJECT_LOG = "audit.log"
_EXT_ALIASES = {"jpeg": "jpg", "text": "txt"}
CONTENT_TYPES = {
    "pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "gif": "image/gif",
    "bmp": "image/bmp", "txt": "text/plain", "csv": "text/csv", "rtf": "application/rtf",
    "eml": "message/rfc822",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
UPLOAD_READ = MAX_SAMPLE_BYTES + 1
FILE_FIELD = File(...)      # a module-level default, as FastAPI expects
NAME_FIELD = Form(...)
CONFIRM_FIELD = Form(False)
TAGS_FIELD = Form("")


def _split_tags(text: str) -> list[str]:
    return [t for t in re.split(r"[,\s]+", text.strip().lower()) if t]


def _utc() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class SampleService:
    def __init__(self, service: Service):
        self.service = service

    # --- where things live ---------------------------------------------------------------------

    @property
    def folder(self) -> Path:
        return self.service.workspace.root / "samples"

    def _folder(self, project: str | None) -> Path:
        """The shared library, or a project's own ``samples`` folder."""
        return self.service.project(project).path / "samples" if project else self.folder

    def _library(self, project: str | None = None):
        # The workspace library is found from a config folder, so pass a (possibly missing)
        # project folder: its parent is the workspace.
        base = (self.service.project(project).path if project
                else self.service.workspace.root / "_")
        try:
            return load_library(base)
        except SampleError as exc:
            raise UiError(f"the sample library has a problem: {exc}") from None

    def can_manage(self) -> bool:
        """Return True if the asker may change the shared sample library (approvers only)."""
        return self.service.is_approver()

    def listing(self, project: str | None = None) -> dict[str, Any]:
        library = self._library(project)
        out = {"types": library.types(), "samples": library.listing(),
               "tags": library.tags(), "can_manage": self.can_manage(),
               "approvers": list(load_safety().approvers),
               "approver_groups": list(load_safety().approver_groups),
               "allowed_types": list(ALLOWED_TYPES),
               "max_bytes": MAX_SAMPLE_BYTES, "max_tags": MAX_TAGS}
        if project:
            out.update({"can_manage_project": True, "max_project_files": MAX_PROJECT_FILES,
                        "max_project_bytes": MAX_PROJECT_BYTES})
        return out

    def download(self, name: str, project: str | None = None) -> tuple[bytes, str, str]:
        sample = self._library(project).get(name)
        if sample is None:
            raise UiError("no such sample", 404)
        return sample.data, f"{sample.name}.{sample.type}", CONTENT_TYPES.get(
            sample.type, "application/octet-stream")

    # --- changing ----------------------------------------------------------------------------
    # The shared library: named approvers only. A project's own files: any user of the project.

    def _require_allowed(self, project: str | None) -> None:
        if project:
            self.service.project(project)        # must be a real project
        elif not self.can_manage():
            raise UiError("only a named approver can change the shared sample library. The "
                          "approvers are set by the owner in the locked safety settings.", 403)

    def _manifest(self, folder: Path) -> list[dict[str, Any]]:
        path = folder / MANIFEST
        if not path.is_file():
            return []
        try:
            return list(json.loads(path.read_text(encoding="utf-8"))["samples"])
        except (OSError, ValueError, KeyError, TypeError):
            raise UiError("the library's manifest is unreadable; ask the owner to check "
                          f"{path}") from None

    def _save_manifest(self, folder: Path, entries: list[dict[str, Any]]) -> None:
        atomic_write_text(folder / MANIFEST, json.dumps({"samples": entries}, indent=2) + "\n")

    def _log(self, folder: Path, project: str | None, record: dict[str, Any]) -> None:
        with (folder / (PROJECT_LOG if project else LOG)).open(
                "a", encoding="utf-8", newline="\n") as log:
            log.write(json.dumps(record) + "\n")

    def add(self, name: str, filename: str, data: bytes, confirm_fictional: bool,
            tags: list[str] | None = None, project: str | None = None) -> dict[str, Any]:
        self._require_allowed(project)
        if not valid_name(name):
            raise UiError("a sample name starts with a letter and uses letters, digits, '-' and "
                          "'_' (at most 64 characters)")
        if not confirm_fictional:
            raise UiError("tick the box confirming this file is fictional. A sample must never "
                          "contain a real client, matter, person, or any real document.")
        if len(data) > MAX_SAMPLE_BYTES:
            raise UiError(f"the file is larger than {MAX_SAMPLE_BYTES // 1024 // 1024} MB")
        try:
            clean = clean_tags(tags or [])
        except SampleError as exc:
            raise UiError(str(exc)) from None
        ext = Path(filename).suffix.lstrip(".").lower()
        kind = _EXT_ALIASES.get(ext, ext)
        problem = content_problem(kind, data)
        if problem:
            raise UiError(f"{Path(filename).name}: {problem}")
        if self._library(project).get(name) is not None:
            raise UiError(f"a sample named {name!r} already exists (built-in, shared or in this "
                          "project); choose another name")
        refs = sorted({hit.ref for hit in load_safety().find(readable_text(kind, data))})
        if refs:
            raise UiError("sample refused: its text matches the safety checks "
                          f"({', '.join(refs)}). A sample must be fictional. Nothing was saved.")
        folder = self._folder(project)
        entries = self._manifest(folder)
        if project:
            used = sum(int(e.get("bytes") or 0) for e in entries)
            if len(entries) >= MAX_PROJECT_FILES:
                raise UiError(f"a project can hold at most {MAX_PROJECT_FILES} sample files; "
                              "remove one first")
            if used + len(data) > MAX_PROJECT_BYTES:
                raise UiError("a project can hold at most "
                              f"{MAX_PROJECT_BYTES // 1024 // 1024} MB of sample files; "
                              "remove one first")
        folder.mkdir(parents=True, exist_ok=True)
        file = f"{name}.{kind}"
        (folder / file).write_bytes(data)
        entry = {"name": name, "type": kind, "file": file, "bytes": len(data),
                 "sha256": hashlib.sha256(data).hexdigest(), "added_by": self.service.user,
                 "added_utc": _utc()}
        if clean:
            entry["tags"] = list(clean)
        entries.append(entry)
        self._save_manifest(folder, entries)
        self._log(folder, project, {**entry, "action": "added"})
        checked = bool(readable_text(kind, data))
        return {"added": name, "type": kind, "bytes": len(data), "tags": list(clean),
                "text_checked": checked,
                "note": None if checked else
                "This file has no text the tool can check, so look at it yourself to be sure it "
                "contains nothing real."}

    def _used_by(self, project: str, name: str) -> list[str]:
        """Where a config or a draft of the project names this sample in ``samples:``."""
        base = self.service.project(project)
        places = [(base.path / c, c) for c in base.configs]
        drafts = base.path / "drafts"
        if drafts.is_dir():
            for user_dir in sorted(d for d in drafts.iterdir() if d.is_dir()):
                places += [(f, f"{user_dir.name}'s draft of {f.name}")
                           for f in sorted(user_dir.glob("*.yaml"))]
        found = []
        for path, label in places:
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
                tables = (data.get("tables") or {}).values()
                columns = [c for t in tables for c in ((t or {}).get("columns") or {}).values()]
            except (OSError, ValueError, AttributeError, yaml.YAMLError):
                continue
            if any(isinstance(c, dict) and c.get("generator") == "sample_file"
                   and name in (c.get("samples") or []) for c in columns):
                found.append(label)
        return found

    def remove(self, name: str, project: str | None = None) -> dict[str, Any]:
        self._require_allowed(project)
        folder = self._folder(project)
        entries = self._manifest(folder)
        entry = next((e for e in entries if e.get("name") == name), None)
        if entry is None:
            where = "this project's own" if project else "the shared library's"
            raise UiError(f"only {where} samples can be removed here", 404)
        if project:
            used = self._used_by(project, name)
            if used:
                raise UiError(f"{name!r} is named in {', '.join(used)}; take it out of those "
                              "settings first. Nothing was removed.", 409)
        removed = folder / ".removed"
        removed.mkdir(parents=True, exist_ok=True)
        source = folder / entry["file"]
        if source.is_file():
            source.replace(removed / f"{entry['file']}.{_utc().replace(':', '')}")
        self._save_manifest(folder, [e for e in entries if e is not entry])
        self._log(folder, project, {"name": name, "action": "removed", "by": self.service.user,
                                    "utc": _utc()})
        return {"removed": name}


def register_sample_routes(app: FastAPI, service: Service) -> SampleService:
    samples = SampleService(service)

    def attachment(data: bytes, filename: str, media: str) -> Response:
        return Response(data, media_type=media,
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @app.get("/api/samples")
    def listing() -> dict[str, Any]:
        return samples.listing()

    @app.get("/api/projects/{name}/samples")
    def project_listing(name: str) -> dict[str, Any]:
        return samples.listing(name)

    @app.get("/api/samples/{name}/download")
    def download(name: str) -> Response:
        return attachment(*samples.download(name))

    @app.get("/api/projects/{project}/samples/{name}/download")
    def project_download(project: str, name: str) -> Response:
        return attachment(*samples.download(name, project))

    @app.post("/api/samples")
    async def add(name: str = NAME_FIELD, confirm_fictional: bool = CONFIRM_FIELD,
                  tags: str = TAGS_FIELD, file: UploadFile = FILE_FIELD) -> dict[str, Any]:
        data = await file.read(UPLOAD_READ)
        return samples.add(name, file.filename or "", data, confirm_fictional, _split_tags(tags))

    @app.post("/api/projects/{project}/samples")
    async def project_add(project: str, name: str = NAME_FIELD,
                          confirm_fictional: bool = CONFIRM_FIELD, tags: str = TAGS_FIELD,
                          file: UploadFile = FILE_FIELD) -> dict[str, Any]:
        data = await file.read(UPLOAD_READ)
        return samples.add(name, file.filename or "", data, confirm_fictional, _split_tags(tags),
                           project)

    @app.delete("/api/samples/{name}")
    def remove(name: str) -> dict[str, Any]:
        return samples.remove(name)

    @app.delete("/api/projects/{project}/samples/{name}")
    def project_remove(project: str, name: str) -> dict[str, Any]:
        return samples.remove(name, project)

    return samples
