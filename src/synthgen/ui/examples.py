"""A project's example queries in the web app: question-and-SQL pairs in ``queries/``.

Anyone who can open a project can list, check, add, change and delete its pairs. A pair is saved
only when it passes every check (see ``synthgen.docs.examples``), with the "fictional"
confirmation. A change names the version it replaces (``base_sha256``), so two people cannot
overwrite each other unseen. A deleted or replaced pair is kept aside in ``queries/.removed/``.
Changes are logged with names, sizes and hashes only, never the question or the SQL. The text of a
pair is never sent to the AI assistant.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, Field

from synthgen.docs import examples as docs_examples
from synthgen.safety import load_safety
from synthgen.schema.model import Schema
from synthgen.ui.service import Service, UiError

LOG = "queries-audit.log"
FICTIONAL = ("tick the box confirming this pair is fictional. A pair must never contain real "
             "client, matter, personnel or other real data.")


def _utc() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class PairBody(BaseModel):
    """A pair as the web app edits it."""
    question: str = Field("", max_length=4 * docs_examples.MAX_TEXT_CHARS)
    sql: str = Field("", max_length=2 * docs_examples.MAX_SQL_CHARS)
    dialect: str = Field("tsql", max_length=20)
    note: str = Field("", max_length=4 * docs_examples.MAX_TEXT_CHARS)
    extra: dict[str, str] = Field(default_factory=dict)      # proc, params, columns, may_be_empty


class NewPairBody(PairBody):
    name: str = Field(..., max_length=80)
    confirm_fictional: bool = False


class ChangePairBody(PairBody):
    base_sha256: str = Field(..., max_length=64)
    confirm_fictional: bool = False


class CheckPairBody(PairBody):
    name: str = Field("check", max_length=80)


class ExampleService:
    def __init__(self, service: Service):
        self.service = service

    # --- where things live ---------------------------------------------------------------------

    def _folder(self, project: str) -> Path:
        return self.service.project(project).path / docs_examples.QUERY_DIR

    def _path(self, project: str, name: str) -> Path:
        if not docs_examples.NAME_PATTERN.fullmatch(name or ""):
            raise UiError("a pair's name starts with a letter or digit and uses letters, digits, "
                          "'-' and '_' (at most 60 characters)")
        folder = self._folder(project)
        if folder.is_symlink():
            raise UiError("the queries folder is a link, which is not allowed")
        path = folder / f"{name}.sql"
        if path.is_symlink():
            raise UiError("that pair is a link, which is not allowed")
        return path

    def _schema(self, project: str, config: str | None) -> Schema:
        """The schema the pairs are checked against: as the Documentation tab shows it, for this
        user's draft of ``config`` (the project's first config when none is given)."""
        base = self.service.project(project)
        return self.service._schema_with_links(project, config or base.configs[0])

    def _log(self, project: str, record: dict[str, Any]) -> None:
        path = self.service.project(project).path / LOG
        with path.open("a", encoding="utf-8", newline="\n") as log:
            log.write(json.dumps(record) + "\n")

    # --- reading -------------------------------------------------------------------------------

    def listing(self, project: str, config: str | None = None) -> dict[str, Any]:
        """Every pair with its question, tables and problem (a pair with a problem is not used)."""
        found = docs_examples.load(self.service.project(project).path,
                                   self._schema(project, config), load_safety())
        rows = [{"name": e.name, "id": e.id, "question": e.question, "dialect": e.dialect,
                 "tables": e.tables, "sha256": e.sha256, "problem": None}
                for e in found.examples]
        rows += [{"name": p.name, "id": None, "question": None, "dialect": None, "tables": [],
                  "sha256": None, "problem": p.message} for p in found.problems]
        rows.sort(key=lambda r: (r["name"].casefold(), r["name"]))
        return {"pairs": rows, "max_pairs": docs_examples.MAX_EXAMPLES,
                "max_sql_chars": docs_examples.MAX_SQL_CHARS,
                "max_text_chars": docs_examples.MAX_TEXT_CHARS,
                "dialects": docs_examples.DIALECTS}

    def get(self, project: str, name: str, config: str | None = None) -> dict[str, Any]:
        """One pair's fields for editing, with its problem if it has one."""
        path = self._path(project, name)
        if not path.is_file():
            raise UiError("no such pair", 404)
        data = path.read_bytes()
        if len(data) > docs_examples.MAX_FILE_BYTES:
            raise UiError(f"the file is over {docs_examples.MAX_FILE_BYTES // 1024} KB; it cannot "
                          "be edited here")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise UiError("the file is not UTF-8 text; it cannot be edited here") from None
        settings = load_safety()
        if settings.find(text):
            raise UiError("this pair matches the blocked-terms list or looks like a real "
                          "identifier, so it is not shown; delete it")
        fields, sql = docs_examples.split(text)
        problem = None
        try:
            docs_examples.check(name, text, self._schema(project, config), settings)
        except docs_examples.ExampleError as exc:
            problem = str(exc)
        return {"name": name, "question": fields.get("question", ""),
                "dialect": fields.get("dialect", "tsql"), "note": fields.get("note", ""),
                "extra": {k: fields[k] for k in docs_examples.EXTRA_KEYS if k in fields},
                "sql": sql, "sha256": hashlib.sha256(data).hexdigest(), "problem": problem}

    # --- checking and changing -----------------------------------------------------------------

    def _text(self, body: PairBody) -> str:
        unknown = sorted(set(body.extra) - set(docs_examples.EXTRA_KEYS))
        if unknown:
            raise UiError(f"extra fields are {', '.join(docs_examples.EXTRA_KEYS)} only")
        fields = {"question": body.question, "dialect": body.dialect.strip().lower(),
                  "note": body.note, **body.extra}
        try:
            return docs_examples.render(fields, body.sql)
        except docs_examples.ExampleError as exc:
            raise UiError(f"pair refused: {exc}. Nothing was saved.") from None

    def _checked(self, project: str, name: str, body: PairBody, config: str | None
                 ) -> tuple[str, docs_examples.Example]:
        text = self._text(body)
        if len(text.encode("utf-8")) > docs_examples.MAX_FILE_BYTES:
            raise UiError(f"a pair is limited to {docs_examples.MAX_FILE_BYTES // 1024} KB")
        try:
            return text, docs_examples.check(name, text, self._schema(project, config),
                                             load_safety())
        except docs_examples.ExampleError as exc:
            raise UiError(f"pair refused: {exc}. Nothing was saved.") from None

    def check(self, project: str, body: CheckPairBody, config: str | None = None
              ) -> dict[str, Any]:
        """Check a pair without saving it."""
        try:
            _, example = self._checked(project, body.name, body, config)
        except UiError as exc:
            return {"ok": False, "problem": str(exc).removeprefix("pair refused: ")
                    .removesuffix(". Nothing was saved.")}
        return {"ok": True, "problem": None, "tables": example.tables}

    def create(self, project: str, body: NewPairBody, config: str | None = None
               ) -> dict[str, Any]:
        name = body.name.strip()
        path = self._path(project, name)
        if not body.confirm_fictional:
            raise UiError(FICTIONAL)
        if path.exists():
            raise UiError(f"a pair named {name!r} already exists; choose another name", 409)
        if len(docs_examples.files(self.service.project(project).path)) >= \
                docs_examples.MAX_EXAMPLES:
            raise UiError(f"a project can hold at most {docs_examples.MAX_EXAMPLES} pairs; delete "
                          "one first")
        text, example = self._checked(project, name, body, config)
        data = self._write(path, text)
        self._log(project, {"action": "added", "name": name, "bytes": len(data),
                            "sha256": hashlib.sha256(data).hexdigest(), "by": self.service.user,
                            "utc": _utc()})
        return {"added": name, "tables": example.tables,
                "sha256": hashlib.sha256(data).hexdigest()}

    def replace(self, project: str, name: str, body: ChangePairBody, config: str | None = None
                ) -> dict[str, Any]:
        path = self._path(project, name)
        if not path.is_file():
            raise UiError("no such pair", 404)
        if not body.confirm_fictional:
            raise UiError(FICTIONAL)
        self._current(path, body.base_sha256)
        text, example = self._checked(project, name, body, config)
        self._keep_aside(path)
        data = self._write(path, text)
        self._log(project, {"action": "replaced", "name": name, "bytes": len(data),
                            "sha256": hashlib.sha256(data).hexdigest(), "by": self.service.user,
                            "utc": _utc()})
        return {"replaced": name, "tables": example.tables,
                "sha256": hashlib.sha256(data).hexdigest()}

    def remove(self, project: str, name: str, base_sha256: str | None = None) -> dict[str, Any]:
        path = self._path(project, name)
        if not path.is_file():
            raise UiError("no such pair", 404)
        if base_sha256:
            self._current(path, base_sha256)
        self._keep_aside(path)
        self._log(project, {"action": "removed", "name": name, "by": self.service.user,
                            "utc": _utc()})
        return {"removed": name}

    @staticmethod
    def _current(path: Path, base_sha256: str) -> None:
        if hashlib.sha256(path.read_bytes()).hexdigest() != base_sha256:
            raise UiError("someone changed this pair after you opened it; open it again to see "
                          "the latest version. Nothing was saved.", 409)

    @staticmethod
    def _write(path: Path, text: str) -> bytes:
        data = text.encode("utf-8")
        path.parent.mkdir(exist_ok=True)
        part = path.with_name(f".{path.name}.part")
        part.write_bytes(data)
        part.replace(path)
        return data

    @staticmethod
    def _keep_aside(path: Path) -> None:
        aside = path.parent / ".removed"
        aside.mkdir(exist_ok=True)
        stem = f"{path.name}.{_utc().replace(':', '')}"
        target, n = aside / stem, 1
        while target.exists():                  # two changes in one second keep both copies
            n += 1
            target = aside / f"{stem}-{n}"
        path.replace(target)


def register_example_routes(app: FastAPI, service: Service) -> ExampleService:
    pairs = ExampleService(service)
    base = "/api/projects/{project}/queries"

    @app.get(base)
    def listing(project: str, config: str | None = None) -> dict[str, Any]:
        return pairs.listing(project, config)

    @app.post(f"{base}/check")
    def check(project: str, body: CheckPairBody, config: str | None = None) -> dict[str, Any]:
        return pairs.check(project, body, config)

    @app.get(base + "/{name}")
    def get(project: str, name: str, config: str | None = None) -> dict[str, Any]:
        return pairs.get(project, name, config)

    @app.post(base)
    def create(project: str, body: NewPairBody, config: str | None = None) -> dict[str, Any]:
        return pairs.create(project, body, config)

    @app.put(base + "/{name}")
    def replace(project: str, name: str, body: ChangePairBody,
                config: str | None = None) -> dict[str, Any]:
        return pairs.replace(project, name, body, config)

    @app.delete(base + "/{name}")
    def remove(project: str, name: str, base_sha256: str | None = None) -> dict[str, Any]:
        return pairs.remove(project, name, base_sha256)

    return pairs
