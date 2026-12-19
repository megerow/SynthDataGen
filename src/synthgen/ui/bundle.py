"""Export and import a project definition in the web app.

Both use the same code as the command line (``synthgen.projectbundle``). Export is open to anyone
who can open the project; import is open to any user and creates a new project only. The uploaded
file is read with a hard size cap and treated as untrusted: it is never extracted to disk blindly.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import JSONResponse, Response

from synthgen.projectbundle import (
    MAX_UPLOAD_BYTES,
    BundleError,
    export_project,
    import_project,
)
from synthgen.ui.service import Service, UiError

FILE_FIELD = File(...)       # module-level defaults, as FastAPI expects
NAME_FIELD = Form("")
SOURCE_ID_FIELD = Form("")


def _export(service: Service, name: str) -> tuple[bytes, dict[str, Any]]:
    service.project(name)                                    # 404 if there is no such project
    with tempfile.TemporaryDirectory(dir=service.workspace.root) as tmp:
        out = Path(tmp) / "project.zip"
        try:
            summary = export_project(service.workspace, name, out, by=service.user)
        except BundleError as exc:
            raise UiError(str(exc)) from None
        return out.read_bytes(), summary.to_dict()


def register_bundle_routes(app: FastAPI, service: Service) -> None:
    @app.get("/api/projects/{name}/export-summary")
    def export_summary(name: str) -> dict[str, Any]:
        """What the file would hold and what would stay out (nothing is kept)."""
        return _export(service, name)[1]

    @app.get("/api/projects/{name}/export")
    def export(name: str) -> Response:
        data, _ = _export(service, name)
        filename = f"{name}.synthproject.zip"
        return Response(data, media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @app.post("/api/projects/import")
    async def import_(file: UploadFile = FILE_FIELD, name: str = NAME_FIELD,
                      source_id: str = SOURCE_ID_FIELD) -> Any:
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        try:
            result = import_project(service.workspace, data, name.strip() or None,
                                    by=service.user, source_id=source_id.strip() or None)
        except BundleError as exc:
            return JSONResponse({"error": "; ".join(exc.problems[:3])
                                 + (f" (and {len(exc.problems) - 3} more)"
                                    if len(exc.problems) > 3 else ""),
                                 "problems": exc.problems, "name_taken": exc.name_taken,
                                 "source_id_taken": exc.source_id_taken},
                                status_code=409 if exc.name_taken or exc.source_id_taken
                                else 400)
        return result.to_dict()
