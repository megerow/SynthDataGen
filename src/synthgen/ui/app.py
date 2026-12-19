"""The local web app: a JSON API plus a single static page. Bind it to 127.0.0.1 only."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from synthgen import __version__
from synthgen.audit import ENV_IMAGE_VERSION
from synthgen.safety import load_safety
from synthgen.ui.assist import register_assist_routes
from synthgen.ui.bundle import register_bundle_routes
from synthgen.ui.databases import register_database_routes
from synthgen.ui.examples import register_example_routes
from synthgen.ui.lists import register_list_routes
from synthgen.ui.pools import register_pool_routes
from synthgen.ui.preview import register_preview_routes
from synthgen.ui.review import register_review_routes
from synthgen.ui.runs import RunManager, register_run_routes
from synthgen.ui.samples import register_sample_routes
from synthgen.ui.security import (
    VIEWER_PATH,
    HostedSettings,
    LocalOnlyMiddleware,
    local_hosts,
    new_token,
    user_token,
    validate_base_path,
)
from synthgen.ui.service import MAX_UPLOAD, Service, UiError
from synthgen.workspace import Workspace, WorkspaceError

STATIC = Path(__file__).parent / "static"
UPLOAD = File(...)  # a module-level default, as FastAPI expects


class DocsHtmlBody(BaseModel):
    config: str
    schema_name: str | None = None
    around: str | None = None
    depth: int = 1
    svg: str | None = None
    css_href: str | None = None


class TextBody(BaseModel):
    text: str


class DescriptionBody(BaseModel):
    description: str


class SourceIdBody(BaseModel):
    source_id: str = Field(..., max_length=80)


class DeleteBody(BaseModel):
    confirm: str


class EditBody(BaseModel):
    ops: list[dict[str, Any]]
    dry_run: bool = False       # check the result (errors and all) without saving it


class LinkBody(BaseModel):
    entry: dict[str, Any]


class RemoveLinkBody(BaseModel):
    index: int


def create_app(workspace_root: Path | None = None, *, port: int = 8765,
               token: str | None = None, user: str | None = None,
               extra_hosts: tuple[str, ...] = (), hosted: HostedSettings | None = None,
               base_path: str = "") -> FastAPI:
    try:
        workspace = Workspace(workspace_root, create=True)
    except WorkspaceError as exc:
        raise SystemExit(f"error: {exc}") from None
    service = Service(workspace, user, hosted=hosted is not None)
    session_token = token or new_token()
    base_path = validate_base_path(base_path)
    runs = RunManager(workspace, service)

    app = FastAPI(title="SynthDataGen", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(LocalOnlyMiddleware,
                       allowed_hosts=local_hosts(port) | set(extra_hosts), token=session_token,
                       hosted=hosted)
    app.state.service = service
    app.state.runs = runs

    @app.exception_handler(UiError)
    async def ui_error(_: Request, exc: UiError):
        return JSONResponse({"error": str(exc)}, status_code=exc.status)

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        token = user_token(hosted.secret, service.user) if hosted else session_token
        return (html.replace("__TOKEN__", token).replace("__VERSION__", __version__)
                .replace("__BASE__", base_path))

    @app.get(VIEWER_PATH, response_class=HTMLResponse)
    def erd_viewer() -> str:
        """The page that draws a diagram, shown in a sandboxed frame (it has its own headers)."""
        html = (STATIC / "erd-view.html").read_text(encoding="utf-8")
        return html.replace("__BASE__", base_path)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/api/session")
    def session() -> dict[str, Any]:
        settings = load_safety()
        return {"user": service.user, "display_name": service.display_name,
                "version": __version__, "image_version": os.environ.get(ENV_IMAGE_VERSION) or None,
                "workspace": str(workspace.root),
                "warnings": workspace.warnings, "can_approve": service.is_approver(),
                "approvers": list(settings.approvers),
                "approver_groups": list(settings.approver_groups)}

    # --- projects --------------------

    @app.get("/api/projects")
    def projects() -> list[dict[str, Any]]:
        return service.list_projects()

    @app.post("/api/projects")
    async def create_project(name: str = Form(...), description: str = Form(""),
                             ddl: UploadFile = UPLOAD) -> dict[str, Any]:
        data = await ddl.read(MAX_UPLOAD + 1)
        return service.create_project(name, description, data)

    @app.post("/api/projects/blank")
    def create_blank_project(name: str = Form(...), description: str = Form("")) -> dict[str, Any]:
        return service.create_blank_project(name, description)

    @app.get("/api/projects/{name}")
    def project(name: str) -> dict[str, Any]:
        return service.describe(service.project(name))

    @app.put("/api/projects/{name}/description")
    def set_description(name: str, body: DescriptionBody) -> dict[str, Any]:
        return service.set_description(name, body.description)

    @app.put("/api/projects/{name}/source-id")
    def set_source_id(name: str, body: SourceIdBody) -> dict[str, Any]:
        """The ID documentation exports name as their source (see Service.set_source_id)."""
        return service.set_source_id(name, body.source_id)

    @app.get("/api/projects/{name}/footprint")
    def footprint(name: str) -> dict[str, Any]:
        return service.footprint(name)

    @app.delete("/api/projects/{name}")
    def delete_project(name: str, body: DeleteBody) -> dict[str, Any]:
        return service.delete_project(name, body.confirm, runs.active_for(name))

    @app.get("/api/projects/{name}/report")
    def report(name: str, azure: bool = False) -> dict[str, Any]:
        return service.schema_report(name, azure)

    @app.get("/api/projects/{name}/tables")
    def tables(name: str, config: str | None = None) -> dict[str, Any]:
        return service.tables(name, config)

    @app.get("/api/projects/{name}/ddl")
    def ddl_script(name: str, config: str) -> Response:
        """The schema as a T-SQL script: the DDL file plus what the settings add."""
        text = service.ddl_script(name, config)
        return Response(text, media_type="text/plain; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="{name}-schema.sql"'})

    @app.get("/api/projects/{name}/exclusions")
    def exclusions(name: str, config: str) -> dict[str, Any]:
        """Tables and columns with what the settings leave out and why some cannot be."""
        return service.exclusions(name, config)

    @app.get("/api/projects/{name}/erd")
    def erd(name: str, config: str | None = None, schema: str | None = None,
            around: str | None = None, depth: int = 1, detail: str = "keys") -> dict[str, Any]:
        """Mermaid text for the project's tables and links (see Service.erd)."""
        return service.erd(name, config, schema_name=schema, around=around, depth=depth,
                           detail=detail)

    @app.get("/api/projects/{name}/docs")
    def docs(name: str, config: str, schema: str | None = None, around: str | None = None,
             depth: int = 1) -> dict[str, Any]:
        """Dictionary, ontology preview and sizes (see Service.docs)."""
        return service.docs(name, config, schema_name=schema, around=around, depth=depth)

    def _file_response(made: tuple[bytes, str, str]) -> Response:
        """Wrap (content, media type, file name) as a download."""
        content, media_type, filename = made
        return Response(content, media_type=media_type,
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @app.get("/api/projects/{name}/docs/download")
    def docs_download(name: str, config: str, format: str, schema: str | None = None,
                      around: str | None = None, depth: int = 1,
                      generation: bool = False) -> Response:
        """One file: md, csv, xlsx, html, ttl, llm-md or llm-json. ``generation`` adds to the LLM
        pack how each column is generated."""
        return _file_response(service.docs_file(name, config, format, schema_name=schema,
                                                around=around, depth=depth,
                                                include_generation=generation))

    @app.get("/api/projects/{name}/docs/archive")
    def docs_archive(name: str, config: str, schema: str | None = None, around: str | None = None,
                     depth: int = 1, generation: bool = False) -> Response:
        """The whole documentation export as one ``<source_id>.sdgdocs.zip`` (for an MCP server),
        the same bytes as `synthgen docs --zip`."""
        return _file_response(service.docs_archive(name, config, schema_name=schema,
                                                   around=around, depth=depth,
                                                   include_generation=generation))

    @app.post("/api/projects/{name}/docs/html")
    def docs_html(name: str, body: DocsHtmlBody) -> Response:
        """The data model page with the drawn diagram embedded (the browser sends the SVG).
        ``css_href`` makes the page print-ready for a window opened from the app."""
        made = service.docs_file(name, body.config, "html", schema_name=body.schema_name,
                                 around=body.around, depth=body.depth, svg=body.svg,
                                 css_href=body.css_href)
        if body.css_href:                       # shown in a window, not saved
            return Response(made[0], media_type=made[1])
        return _file_response(made)

    # --- configs and drafts --------------------

    @app.get("/api/projects/{name}/config/{config}")
    def config(name: str, config: str) -> dict[str, Any]:
        return service.config(name, config)

    @app.put("/api/projects/{name}/config/{config}")
    def save(name: str, config: str, body: TextBody) -> dict[str, Any]:
        return service.save_text(name, config, body.text)

    @app.post("/api/projects/{name}/config/{config}/edit")
    def edit(name: str, config: str, body: EditBody) -> dict[str, Any]:
        return service.edit(name, config, body.ops, dry_run=body.dry_run)

    @app.post("/api/projects/{name}/config/{config}/links")
    def add_link(name: str, config: str, body: LinkBody) -> dict[str, Any]:
        """Declare a link and set its child columns, as one draft save."""
        return service.add_link(name, config, body.entry)

    @app.post("/api/projects/{name}/config/{config}/links/remove")
    def remove_link(name: str, config: str, body: RemoveLinkBody) -> dict[str, Any]:
        """Remove a declared link and clear the settings of its child columns."""
        return service.remove_link(name, config, body.index)

    @app.delete("/api/projects/{name}/config/{config}/draft")
    def discard(name: str, config: str) -> dict[str, Any]:
        return service.discard(name, config)

    @app.get("/api/projects/{name}/config/{config}/diff", response_class=PlainTextResponse)
    def diff(name: str, config: str) -> str:
        return service.diff(name, config)

    @app.post("/api/projects/{name}/export")
    def export(name: str) -> FileResponse:
        path = service.export_bundle(name)
        return FileResponse(path, media_type="application/zip", filename=path.name)

    # --- reference --------------------

    @app.get("/api/catalogue")
    def catalogue() -> dict[str, Any]:
        return service.catalogue()

    @app.get("/api/safety")
    def safety() -> dict[str, Any]:
        return service.safety()

    register_run_routes(app, service, runs)
    app.state.previews = register_preview_routes(app, service)
    app.state.pools = register_pool_routes(app, service, runs)
    app.state.review = register_review_routes(app, service)
    app.state.samples = register_sample_routes(app, service)
    app.state.lists = register_list_routes(app, service)
    app.state.examples = register_example_routes(app, service)
    register_bundle_routes(app, service)
    register_database_routes(app, service)
    app.state.assist = register_assist_routes(app, service, app.state.pools, runs)
    return app
