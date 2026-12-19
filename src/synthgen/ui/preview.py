"""Data preview, the data browser, and the rule tester.

A preview generates a dataset in memory (never written anywhere), keeps the last few in a small
cache, and serves summaries, sorted/filtered pages of rows, and rule tests from it. Previews are
size-limited so a mistyped volume cannot exhaust memory; use a preset to preview a big config.
"""

from __future__ import annotations

import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

from synthgen.config import ConfigError, load_config
from synthgen.config.presets import PresetError, apply_preset
from synthgen.engine import Dataset, GenerationError, generate_dataset
from synthgen.parents import ParentLookup
from synthgen.pools.store import PoolError
from synthgen.predicates import PredicateError, compile_predicate
from synthgen.rules import parent_context, resolve_aliases
from synthgen.safety import SafetyError, safety_for
from synthgen.samples import describe_bytes
from synthgen.schema.report import condense_warnings
from synthgen.summary import jsonable, summarize
from synthgen.ui.service import Service, UiError
from synthgen.validators import run_validators
from synthgen.writers import write_csv, write_xlsx

MAX_PREVIEW_ROWS = 200_000
CACHE_SIZE = 3
MAX_PAGE = 200
MAX_FINDINGS = 50
EXPORT_FORMATS = {"xlsx": "an Excel workbook", "csv": "a zip of CSV files"}


class PreviewBody(BaseModel):
    project: str
    config: str = "config.yaml"
    preset: str | None = None
    use_draft: bool = True


class RuleTestBody(BaseModel):
    table: str
    expression: str
    via: dict[str, str] = {}


@dataclass
class Preview:
    id: str
    dataset: Dataset
    report: Any
    safety: Any
    project: str
    created: float


class PreviewManager:
    def __init__(self, service: Service):
        self.service = service
        self._cache: OrderedDict[str, Preview] = OrderedDict()
        self._lock = threading.Lock()

    def build(self, body: PreviewBody) -> Preview:
        path, is_draft = self.service.materialize(body.project, body.config, body.use_draft)
        try:
            config = load_config(path)
            if body.preset:
                config, _ = apply_preset(config, body.preset)
            total = sum(config.volume_for(t) for t in config.schema.tables)
            if total > MAX_PREVIEW_ROWS:
                raise UiError(
                    f"this would generate {total:,} rows, more than a preview allows "
                    f"({MAX_PREVIEW_ROWS:,}). Choose a smaller preset, or run Generate instead.")
            safety = safety_for(config)
            dataset = generate_dataset(config, safety)
            report = run_validators(dataset, safety)
        except ConfigError as exc:
            raise UiError(str(exc)) from None
        except (GenerationError, SafetyError, PoolError, PresetError) as exc:
            raise UiError(str(exc)) from None
        finally:
            if is_draft:
                path.unlink(missing_ok=True)
        preview = Preview(uuid.uuid4().hex[:12], dataset, report, safety, body.project,
                          time.time())
        with self._lock:
            self._cache[preview.id] = preview
            while len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
        return preview

    def get(self, preview_id: str) -> Preview:
        with self._lock:
            preview = self._cache.get(preview_id)
            if preview is not None:
                self._cache.move_to_end(preview_id)
        if preview is None:
            raise UiError("that preview has expired; build it again", 404)
        return preview

    def drop(self, preview_id: str) -> None:
        with self._lock:
            self._cache.pop(preview_id, None)

    # --- views -----------------------------------------------------------------------------------

    @staticmethod
    def validation(preview: Preview) -> dict[str, Any]:
        report = preview.report
        return {"passed": report.passed, "summary": report.summary(),
                "findings": [str(f) for f in report.findings[:MAX_FINDINGS]],
                "warnings": condense_warnings(preview.dataset.warnings)}

    def summary(self, preview: Preview, rows: int, sample_seed: int | None) -> dict[str, Any]:
        return summarize(preview.dataset, rows=max(1, min(rows, 50)), sample_seed=sample_seed,
                         safety=preview.safety)

    def rows(self, preview: Preview, table: str, *, offset: int, limit: int, sort: str | None,
             descending: bool, query: str | None) -> dict[str, Any]:
        data = preview.dataset.tables.get(table)
        if data is None:
            raise UiError(f"no table named {table!r}", 404)
        if sort is not None and sort not in data.columns:
            raise UiError(f"{table} has no column {sort!r}")
        rows = data.rows
        if query:
            needle = query.lower()
            rows = [r for r in rows if any(v is not None and needle in _text(v).lower()
                                           for v in r.values())]
        if sort is not None:
            present = [r for r in rows if r[sort] is not None]
            missing = [r for r in rows if r[sort] is None]
            present.sort(key=lambda r: r[sort], reverse=descending)
            rows = present + missing  # NULLs always last
        limit = max(1, min(limit, MAX_PAGE))
        page = rows[max(offset, 0):max(offset, 0) + limit]
        return {"table": table, "columns": data.columns, "total": len(rows),
                "offset": max(offset, 0), "limit": limit,
                "rows": [{c: jsonable(r[c]) for c in data.columns} for r in page]}

    def export(self, preview: Preview, fmt: str) -> tuple[Path, str, Path]:
        """Write the preview's data to a temporary file. Returns (file, download name, temp dir).

        Only a preview whose checks all passed can be exported, as with ``synthgen generate``.
        """
        if fmt not in EXPORT_FORMATS:
            raise UiError(f"choose a format: {', '.join(EXPORT_FORMATS)}")
        if not preview.report.passed:
            raise UiError("this preview failed its checks, so it cannot be exported; "
                          "fix the problems shown first", 409)
        temp = Path(tempfile.mkdtemp(prefix="synthgen-export-"))
        try:
            stem = f"{preview.project}-preview"
            if fmt == "xlsx":
                path = write_xlsx(preview.dataset, temp / f"{stem}.xlsx")
            else:
                files = write_csv(preview.dataset, temp / "csv")
                path = temp / f"{stem}-csv.zip"
                with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as bundle:
                    for file in files:
                        bundle.write(file, file.name)
        except (ValueError, RuntimeError, OSError) as exc:
            shutil.rmtree(temp, ignore_errors=True)
            raise UiError(str(exc)) from None
        return path, path.name, temp

    def test_rule(self, preview: Preview, body: RuleTestBody) -> dict[str, Any]:
        config = preview.dataset.config
        table = config.schema.tables.get(body.table)
        if table is None:
            raise UiError(f"no table named {body.table!r}", 404)
        try:
            aliases, alias_columns = resolve_aliases(config, table, body.via)
            predicate = compile_predicate(body.expression, table.column_names, alias_columns)
        except PredicateError as exc:
            return {"ok": False, "error": _plain(str(exc)), "checked": 0, "passed": 0,
                    "failed": 0, "unknown": 0, "examples": []}
        parents = ParentLookup(config.schema, preview.dataset.tables)
        passed = failed = unknown = 0
        examples: list[dict[str, Any]] = []
        for row in preview.dataset.tables[body.table].rows:
            context = parent_context(aliases, alias_columns, body.table, row, parents) \
                if aliases else row
            result = predicate(context)
            if result is True:
                passed += 1
            elif result is False:
                failed += 1
                if len(examples) < 5:
                    examples.append({k: jsonable(v) for k, v in context.items()})
            else:
                unknown += 1
        return {"ok": True, "error": None, "checked": passed + failed + unknown,
                "passed": passed, "failed": failed, "unknown": unknown, "examples": examples,
                "note": "Rows where a value is empty (NULL) count as unknown and pass, as in a "
                        "database CHECK."}


def _text(value: Any) -> str:
    """What a cell looks like on screen, for searching (a file reads as '<pdf, 1,042 bytes>')."""
    return describe_bytes(value) if isinstance(value, bytes) else str(value)


def _plain(message: str) -> str:
    return message.replace("PredicateError: ", "")


def register_preview_routes(app: FastAPI, service: Service) -> PreviewManager:
    manager = PreviewManager(service)

    @app.post("/api/preview")
    def build(body: PreviewBody) -> dict[str, Any]:
        preview = manager.build(body)
        return {"id": preview.id, "summary": manager.summary(preview, 5, None),
                "validation": manager.validation(preview)}

    @app.get("/api/preview/{preview_id}/summary")
    def summary(preview_id: str, rows: int = 5, sample_seed: int | None = None) -> dict[str, Any]:
        return manager.summary(manager.get(preview_id), rows, sample_seed)

    @app.get("/api/preview/{preview_id}/tables/{table}/rows")
    def rows(preview_id: str, table: str, offset: int = 0, limit: int = 50,
             sort: str | None = None, desc: bool = False, q: str | None = None) -> dict[str, Any]:
        return manager.rows(manager.get(preview_id), table, offset=offset, limit=limit,
                            sort=sort, descending=desc, query=q)

    @app.get("/api/preview/{preview_id}/export")
    def export(preview_id: str, format: str = "xlsx") -> FileResponse:  # noqa: A002
        path, name, temp = manager.export(manager.get(preview_id), format)
        return FileResponse(path, filename=name,
                            background=BackgroundTask(shutil.rmtree, temp, ignore_errors=True))

    @app.post("/api/preview/{preview_id}/rule-test")
    def rule_test(preview_id: str, body: RuleTestBody) -> dict[str, Any]:
        return manager.test_rule(manager.get(preview_id), body)

    @app.delete("/api/preview/{preview_id}")
    def drop(preview_id: str) -> dict[str, bool]:
        manager.drop(preview_id)
        return {"ok": True}

    return manager

