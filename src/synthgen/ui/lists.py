"""A project's lists in the web app: text files of values that a `choice` column can draw from.

Anyone who can open a project can add, replace, look at, download and remove its lists, as for
the project's own sample files. A list is data and must be fictional, so every upload needs the
"fictional" confirmation and every value goes through the leak check. Changes are logged with
names and counts only, never values. The AI assistant is never shown list contents.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any

import yaml
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import Response

from synthgen import lists
from synthgen.safety import load_safety
from synthgen.ui.service import Service, UiError

LOG = "lists-audit.log"
PREVIEW_VALUES = 40
NAME_FIELD_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}")
UPLOAD_READ = lists.MAX_BYTES + 1
FILE_FIELD = File(...)      # a module-level default, as FastAPI expects
NAME_FIELD = Form(...)
CONFIRM_FIELD = Form(False)


def _utc() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class ListService:
    def __init__(self, service: Service):
        self.service = service

    # --- where things live ---------------------------------------------------------------------

    def _folder(self, project: str) -> Path:
        return self.service.project(project).path / lists.LIST_DIR

    def _path(self, project: str, name: str) -> Path:
        """The file for a list name (the part before `.txt`), refusing anything but a plain name."""
        if not NAME_FIELD_PATTERN.fullmatch(name or ""):
            raise UiError("a list name starts with a letter or digit and uses letters, digits, "
                          "'-' and '_' (at most 60 characters)")
        try:
            return lists.resolve(self.service.project(project).path, f"lists/{name}.txt")
        except lists.ListError as exc:
            raise UiError(str(exc)) from None

    def _files(self, project: str) -> list[Path]:
        folder = self._folder(project)
        if not folder.is_dir() or folder.is_symlink():
            return []
        return sorted(p for p in folder.iterdir()
                      if p.is_file() and not p.is_symlink()
                      and lists.FILE_NAME_PATTERN.fullmatch(p.name))

    def _log(self, project: str, record: dict[str, Any]) -> None:
        path = self.service.project(project).path / LOG
        with path.open("a", encoding="utf-8", newline="\n") as log:
            log.write(json.dumps(record) + "\n")

    # --- reading -------------------------------------------------------------------------------

    def _describe(self, project: str, path: Path, used: dict[str, list[str]]) -> dict[str, Any]:
        name = path.stem
        entry: dict[str, Any] = {"name": name, "file": f"lists/{path.name}",
                                 "bytes": path.stat().st_size,
                                 "used_by": used.get(f"lists/{path.name}", [])}
        try:
            parsed = lists.check_text(lists.decode(path.read_bytes(), name),
                                      f"lists/{path.name}", load_safety())
        except (lists.ListError, OSError) as exc:
            entry.update({"values": None, "weighted": False, "problem": str(exc)})
        else:
            entry.update({"values": len(parsed.values), "weighted": parsed.weights is not None,
                          "sha256": parsed.sha256, "problem": None})
        return entry

    def listing(self, project: str) -> dict[str, Any]:
        used = self._used_by(project)
        return {"lists": [self._describe(project, p, used) for p in self._files(project)],
                "max_lists": lists.MAX_PROJECT_LISTS, "max_bytes": lists.MAX_BYTES,
                "max_values": lists.MAX_VALUES, "max_value_chars": lists.MAX_VALUE_CHARS,
                "preview_values": PREVIEW_VALUES}

    def view(self, project: str, name: str) -> dict[str, Any]:
        path = self._path(project, name)
        if not path.is_file():
            raise UiError("no such list", 404)
        try:
            parsed = lists.check_text(lists.decode(path.read_bytes(), name),
                                      f"lists/{path.name}", load_safety())
        except lists.ListError as exc:
            raise UiError(str(exc)) from None
        shown = [{"value": v, "weight": (parsed.weights[i] if parsed.weights else None)}
                 for i, v in enumerate(parsed.values[:PREVIEW_VALUES])]
        return {"name": name, "file": f"lists/{path.name}", "count": len(parsed.values),
                "shown": shown, "weighted": parsed.weights is not None}

    def download(self, project: str, name: str) -> tuple[bytes, str]:
        path = self._path(project, name)
        if not path.is_file():
            raise UiError("no such list", 404)
        return path.read_bytes(), f"{name}.txt"

    # --- changing ------------------------------------------------------------------------------

    def add(self, project: str, name: str, data: bytes, confirm_fictional: bool) -> dict[str, Any]:
        path = self._path(project, name)
        if not confirm_fictional:
            raise UiError("tick the box confirming this list is fictional. A list must never "
                          "contain real client, matter, personnel or other real data.")
        try:
            parsed = lists.check_text(lists.decode(data, f"{name}.txt"), f"lists/{name}.txt",
                                      load_safety())
        except lists.ListError as exc:
            raise UiError(f"list refused: {exc}. Nothing was saved.") from None
        existing = self._files(project)
        replacing = path in existing
        if not replacing and len(existing) >= lists.MAX_PROJECT_LISTS:
            raise UiError(f"a project can hold at most {lists.MAX_PROJECT_LISTS} lists; remove "
                          "one first")
        folder = self._folder(project)
        folder.mkdir(exist_ok=True)
        if replacing:
            self._keep_aside(folder, path)
        path.write_bytes(data)
        self._log(project, {"action": "replaced" if replacing else "added", "name": name,
                            "values": len(parsed.values), "bytes": len(data),
                            "sha256": parsed.sha256, "by": self.service.user, "utc": _utc()})
        return {"added": name, "replaced": replacing, "values": len(parsed.values),
                "weighted": parsed.weights is not None}

    @staticmethod
    def _keep_aside(folder: Path, path: Path) -> None:
        aside = folder / ".removed"
        aside.mkdir(exist_ok=True)
        path.replace(aside / f"{path.name}.{_utc().replace(':', '')}")

    def remove(self, project: str, name: str) -> dict[str, Any]:
        path = self._path(project, name)
        if not path.is_file():
            raise UiError("no such list", 404)
        used = self._used_by(project).get(f"lists/{path.name}", [])
        if used:
            raise UiError(f"{name!r} is used by {', '.join(used)}; take it out of those settings "
                          "first. Nothing was removed.", 409)
        self._keep_aside(self._folder(project), path)
        self._log(project, {"action": "removed", "name": name, "by": self.service.user,
                            "utc": _utc()})
        return {"removed": name}

    def _used_by(self, project: str) -> dict[str, list[str]]:
        """Where each list is named: the project's configs and every user's drafts."""
        base = self.service.project(project)
        places = [(base.path / c, c) for c in base.configs]
        drafts = base.path / "drafts"
        if drafts.is_dir():
            for user_dir in sorted(d for d in drafts.iterdir() if d.is_dir()):
                places += [(f, f"{user_dir.name}'s draft of {f.name}")
                           for f in sorted(user_dir.glob("*.yaml"))]
        found: dict[str, list[str]] = {}
        for path, label in places:
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
                tables = (data.get("tables") or {}).values()
                columns = [c for t in tables for c in ((t or {}).get("columns") or {}).values()]
            except (OSError, ValueError, AttributeError, yaml.YAMLError):
                continue
            for column in columns:
                if isinstance(column, dict) and isinstance(column.get("values_file"), str):
                    where = found.setdefault(column["values_file"], [])
                    if label not in where:
                        where.append(label)
        return found


def register_list_routes(app: FastAPI, service: Service) -> ListService:
    project_lists = ListService(service)

    @app.get("/api/projects/{project}/lists")
    def listing(project: str) -> dict[str, Any]:
        return project_lists.listing(project)

    @app.get("/api/projects/{project}/lists/{name}")
    def view(project: str, name: str) -> dict[str, Any]:
        return project_lists.view(project, name)

    @app.get("/api/projects/{project}/lists/{name}/download")
    def download(project: str, name: str) -> Response:
        data, filename = project_lists.download(project, name)
        return Response(data, media_type="text/plain; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @app.post("/api/projects/{project}/lists")
    async def add(project: str, name: str = NAME_FIELD, confirm_fictional: bool = CONFIRM_FIELD,
                  file: UploadFile = FILE_FIELD) -> dict[str, Any]:
        data = await file.read(UPLOAD_READ)
        return project_lists.add(project, name.strip(), data, confirm_fictional)

    @app.delete("/api/projects/{project}/lists/{name}")
    def remove(project: str, name: str) -> dict[str, Any]:
        return project_lists.remove(project, name)

    return project_lists
