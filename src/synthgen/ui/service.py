"""What the UI does, as plain Python (no web framework), so it can be tested directly.

Everything here works on a *workspace*: projects, their configs, and the current user's drafts.
Nothing here can change the DDL, the safety settings, or another user's files.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

from synthgen import exclusion
from synthgen.config.generators import COMMON_PARAMS, GENERATORS
from synthgen.config.schema_build import build_config_schema
from synthgen.docs import examples as docs_examples
from synthgen.docs.ontology import OntologyError
from synthgen.erd import ErdError, make_erd
from synthgen.fsutil import read_script
from synthgen.loaders.auth import sql_login_status
from synthgen.safety import ALWAYS_PROTECTED_TABLES, is_approver, load_safety
from synthgen.schema import parse_ddl
from synthgen.schema.additions import (
    add_from_settings,
    additions_tsql,
    combined_ddl,
    restrict,
)
from synthgen.schema.declared import apply_declared_fks, declared_shape_ok
from synthgen.schema.model import Schema
from synthgen.schema.report import build_report
from synthgen.ui import docs as docs_files
from synthgen.ui.configedit import EditError, apply_ops, check_unprotected_unchanged, to_plain
from synthgen.ui.links import LinkError, add_link_ops, remove_link_ops
from synthgen.ui.security import REQUEST_DISPLAY_NAME, REQUEST_GROUPS, REQUEST_USER
from synthgen.workspace import Project, Workspace, WorkspaceError, current_user

MAX_UPLOAD = 5 * 1024 * 1024
DOCS_EXPORT_LOG = "docs-exports.log"     # each zip downloaded: source ID, sizes, hash, who, when
PROVIDERS = ["azure_openai", "anthropic", "ollama"]


class UiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


_declared_shape_ok = declared_shape_ok           # kept for older imports


class Service:
    def __init__(self, workspace: Workspace, user: str | None = None, hosted: bool = False):
        self.workspace = workspace
        self.hosted = hosted
        self._user = user or current_user()

    @property
    def user(self) -> str:
        """Who is asking: the signed-in user of this request when hosted, else the process user."""
        signed_in = REQUEST_USER.get()
        if signed_in:
            return signed_in
        if self.hosted:
            raise UiError("sign in required", 401)
        return self._user

    @property
    def groups(self) -> tuple[str, ...]:
        """The signed-in user's groups for this request (none unless a groups header is set)"""
        return REQUEST_GROUPS.get()

    @property
    def display_name(self) -> str | None:
        """The signed-in user's preferred name for this request: display only, never an identity"""
        return REQUEST_DISPLAY_NAME.get()

    def is_approver(self) -> bool:
        """Is the asker a named approver or in an approver group? Read from the locked settings."""
        return is_approver(self.user, load_safety(), self.groups)

    # --- projects --------------------

    def project(self, name: str) -> Project:
        try:
            return self.workspace.project(name)
        except WorkspaceError as exc:
            raise UiError(str(exc), 404) from None

    def list_projects(self) -> list[dict[str, Any]]:
        return [self.describe(p) for p in self.workspace.list_projects()]

    def _presets(self, project: Project, config: str) -> list[dict[str, Any]]:
        """The presets this user can pick: the shared ones, plus any only their draft has."""
        def read(path: Path) -> dict[str, Any]:
            try:
                found = to_plain(path.read_text(encoding="utf-8")).get("presets") or {}
            except (EditError, OSError):
                return {}
            return found if isinstance(found, dict) else {}

        shared = read(project.config_path(config))
        mine = read(project.draft_path(self.user, config)) if project.has_draft(
            self.user, config) else shared
        return [{"name": str(k), "draft_only": k not in shared,
                 "description": (v or {}).get("description", "") if isinstance(v, dict) else ""}
                for k, v in mine.items()]

    def describe(self, project: Project) -> dict[str, Any]:
        configs = []
        for name in project.configs:
            presets = self._presets(project, name)
            configs.append({"name": name, "has_draft": project.has_draft(self.user, name),
                            "presets": presets})
        return {"name": project.name, "description": project.manifest.get("description", ""),
                "configs": configs, "source_id": project.source_id,
                "source_id_set": project.source_id_is_set,
                "last_docs_export": self._last_docs_export(project)}

    @staticmethod
    def _last_docs_export(project: Project) -> dict[str, Any] | None:
        """The last documentation zip downloaded from the web app: its source ID and when."""
        try:
            lines = (project.path / DOCS_EXPORT_LOG).read_text(encoding="utf-8").splitlines()
            record = json.loads(lines[-1]) if lines else None
        except (OSError, ValueError):
            return None
        if not isinstance(record, dict):
            return None
        return {"source_id": record.get("source_id"), "utc": record.get("utc")}

    def set_source_id(self, name: str, source_id: str) -> dict[str, Any]:
        """Set the ID documentation exports name as their source. The reply warns when an export
        was already downloaded under another ID: tools that loaded it see a new source."""
        try:
            project = self.workspace.set_source_id(name, source_id)
        except WorkspaceError as exc:
            raise UiError(str(exc), 404 if "no project" in str(exc).lower() else 400) from None
        out = self.describe(project)
        last = out["last_docs_export"]
        out["warning"] = (
            f"A documentation export was already downloaded with the source ID "
            f"{last['source_id']!r}. A tool that loaded it will see this as a new source; load the "
            "new export there and remove the old one." if last and last["source_id"]
            and last["source_id"] != project.source_id else None)
        return out

    def create_project(self, name: str, description: str, ddl_bytes: bytes) -> dict[str, Any]:
        if not ddl_bytes:
            raise UiError("the DDL file is empty")
        if len(ddl_bytes) > MAX_UPLOAD:
            raise UiError("the DDL file is larger than 5 MB")
        with tempfile.TemporaryDirectory() as scratch:
            source = Path(scratch) / "upload.sql"
            source.write_bytes(ddl_bytes)
            try:
                project = self.workspace.create_project(name, source, description=description)
            except WorkspaceError as exc:
                raise UiError(str(exc)) from None
        return {"project": self.describe(project),
                "report": self.schema_report(project.name)}

    def create_blank_project(self, name: str, description: str) -> dict[str, Any]:
        """A project with no DDL: its tables are built in the settings."""
        try:
            project = self.workspace.create_blank_project(name, description=description)
        except WorkspaceError as exc:
            raise UiError(str(exc)) from None
        return {"project": self.describe(project)}

    def footprint(self, name: str) -> dict[str, Any]:
        """What deleting this project would also remove, shown before the person confirms."""
        project = self.project(name)
        users = self.workspace.footprint(project.name)
        return {"name": project.name, "users": users,
                "others": sorted(u for u in users if u != self.user)}

    def set_description(self, name: str, description: str) -> dict[str, Any]:
        self.project(name)                       # a missing project is a 404
        try:
            return self.describe(self.workspace.set_description(name, description))
        except WorkspaceError as exc:
            raise UiError(str(exc)) from None

    def delete_project(self, name: str, confirm: str, runs_active: bool) -> dict[str, Any]:
        project = self.project(name)
        if confirm != project.name:
            raise UiError("type the project's exact name to confirm the delete")
        if runs_active:
            raise UiError("a run is still in progress for this project; wait for it to finish "
                          "or cancel it first", 409)
        try:
            kept = self.workspace.delete_project(project.name, self.user)
        except WorkspaceError as exc:
            raise UiError(str(exc)) from None
        return {"deleted": project.name, "recoverable_at": str(kept)}

    # --- schema --------------------

    def schema_report(self, name: str, azure: bool = False) -> dict[str, Any]:
        project = self.project(name)
        text = read_script(project.ddl_path)
        return build_report(parse_ddl(text), ddl_text=text, azure=azure).to_dict()

    def _schema_with_links(self, name: str, config: str | None, *,
                           left_out: bool = True) -> Schema:
        """The parsed DDL; with ``config``, also the keys that config declares, using this user's
        draft when they have one. An unreadable draft leaves just the DDL's own keys. Tables and
        columns the settings leave out are removed, unless ``left_out`` is False."""
        schema, data = self._schema_and_settings(name, config)
        return exclusion.for_screens(schema, data) if left_out and data else schema

    def _schema_and_settings(self, name: str, config: str | None) -> tuple[Schema, dict[str, Any]]:
        """The parsed DDL with declared links applied, and the settings it came with (this user's
        draft when they have one; empty when unreadable or no config is given)."""
        schema = parse_ddl(read_script(self.project(name).ddl_path))
        data: dict[str, Any] = {}
        if config:
            project = self._project_config(name, config)
            try:
                plain = to_plain(project.read_config_text(self.user, config))
                data = plain if isinstance(plain, dict) else {}
                add_from_settings(schema, data)
                declared = (data.get("schema") or {}).get("declared_fks") or []
                if isinstance(declared, list):
                    apply_declared_fks(schema, [d for d in declared if _declared_shape_ok(d)])
            except EditError:
                data = {}
        return schema, data

    def ddl_script(self, name: str, config: str) -> str:
        """The project's schema as T-SQL: the DDL file's text, then what this user's settings add
        (what they leave out is not written). Names only: no data."""
        text = read_script(self.project(name).ddl_path)
        schema = parse_ddl(text)
        _, data = self._schema_and_settings(name, config)
        added = add_from_settings(schema, data)
        existing = {t.schema for k, t in schema.tables.items()
                    if t.schema and k not in added.tables}
        left_out = exclusion.resolve(schema, data)
        added = restrict(added, exclusion.apply(schema, left_out))
        return combined_ddl(text, additions_tsql(schema, added, existing_schemas=existing))

    def exclusions(self, name: str, config: str) -> dict[str, Any]:
        """Every table and column with whether the settings leave it out, who needs it, and why a
        column cannot be left out, for the Tables panel on the Settings tab (names only)."""
        schema, data = self._schema_and_settings(name, config)
        left = exclusion.resolve(schema, data)
        protected = exclusion.protected_columns(schema, data, left.tables)
        needed_by: dict[str, list[str]] = {key: [] for key in schema.tables}
        for table in schema.tables.values():
            for fk in table.foreign_keys:
                if fk.ref_table in needed_by and fk.ref_table != table.full_name \
                        and table.full_name not in needed_by[fk.ref_table]:
                    needed_by[fk.ref_table].append(table.full_name)
        tables = []
        for key, table in schema.tables.items():
            gone = key in left.tables
            tables.append({
                "name": key, "excluded": gone, "required_by": sorted(needed_by[key]),
                "columns": [{"name": c.name, "type": c.data_type,
                             "excluded": c.name in left.columns.get(key, ()),
                             "protected": "" if gone else protected.get(key, {}).get(c.name, "")}
                            for c in table.columns]})
        _, ignored = exclusion.prune(data, schema, left)
        return {"tables": tables, "problems": [p.message for p in left.problems],
                "ignored_settings": ignored}

    def erd(self, name: str, config: str | None = None, *, schema_name: str | None = None,
            around: str | None = None, depth: int = 1, detail: str = "keys") -> dict[str, Any]:
        """The project's tables and links as Mermaid diagram text, for the Diagram tab.

        Uses the DDL's keys plus the links the config declares (this user's draft when they have
        one, so a change can be checked before it is adopted). Names only: no data.
        """
        schema = self._schema_with_links(name, config)
        try:
            return asdict(make_erd(schema, schema_name=schema_name, around=around, depth=depth,
                                   detail=detail))
        except ErdError as exc:
            raise UiError(str(exc)) from None

    def tables(self, name: str, config: str | None = None) -> dict[str, Any]:
        """Tables, columns, and keys, for pickers in the rule builder and generator forms.

        With ``config``, the keys that config declares (the DDL does not state them) are added,
        marked ``declared``, using this user's draft when they have one."""
        schema = self._schema_with_links(name, config)
        out: dict[str, Any] = {}
        for table in schema.tables.values():
            out[table.full_name] = {
                "columns": [{"name": c.name, "type": c.data_type, "nullable": c.nullable,
                             "length": c.length, "identity": c.identity}
                            for c in table.columns],
                "primary_key": list(table.primary_key),
                "foreign_keys": [{"name": f.name, "columns": list(f.columns),
                                  "ref_table": f.ref_table, "ref_columns": list(f.ref_columns),
                                  "declared": f.declared}
                                 for f in table.foreign_keys],
            }
        return out

    # --- configs and drafts --------------------

    def config(self, name: str, config: str) -> dict[str, Any]:
        project = self._project_config(name, config)
        text = project.read_config_text(self.user, config)
        return self._payload(project, config, text)

    def _project_config(self, name: str, config: str) -> Project:
        project = self.project(name)
        try:
            project.config_path(config)
        except WorkspaceError as exc:
            raise UiError(str(exc), 404) from None
        return project

    def _payload(self, project: Project, config: str, text: str) -> dict[str, Any]:
        try:
            data: Any = to_plain(text)
            parse_error = None
        except EditError as exc:
            data, parse_error = None, str(exc)
        errors = [parse_error] if parse_error else project.validate_text(text, config)
        return {"text": text, "data": data, "errors": errors,
                "has_draft": project.has_draft(self.user, config)}

    def save_text(self, name: str, config: str, text: str) -> dict[str, Any]:
        project = self._project_config(name, config)
        try:
            check_unprotected_unchanged(project.config_path(config).read_text(encoding="utf-8"),
                                        text)
        except EditError as exc:
            raise UiError(str(exc)) from None
        self._check_descriptions(text)
        project.save_draft(self.user, config, text)
        return self._payload(project, config, text)

    def edit(self, name: str, config: str, ops: list[dict[str, Any]], *,
             dry_run: bool = False) -> dict[str, Any]:
        project = self._project_config(name, config)
        current = project.read_config_text(self.user, config)
        try:
            text = apply_ops(current, ops)
        except EditError as exc:
            raise UiError(str(exc)) from None
        self._check_descriptions(text)
        if not dry_run:
            project.save_draft(self.user, config, text)
        return self._payload(project, config, text)

    def _check_descriptions(self, text: str) -> None:
        """Refuse a draft whose descriptions or labels hit the blocked-terms list."""
        try:
            data = to_plain(text)
        except EditError:
            return                                  # not YAML: the config check reports that
        try:
            docs_files.check_descriptions(data, load_safety())
        except docs_files.DocsError as exc:
            raise UiError(str(exc)) from None

    # --- data documentation --------------------

    def _docs_inputs(self, name: str, config: str | None) -> tuple[Schema, dict[str, Any]]:
        schema = self._schema_with_links(name, config)
        data: dict[str, Any] = {}
        if config:
            try:
                data = to_plain(self._project_config(name, config).read_config_text(self.user,
                                                                                    config))
            except EditError:
                pass
        return schema, data if isinstance(data, dict) else {}

    def _docs_context(self, name: str, config: str | None) -> dict[str, Any]:
        """What the docs builders need besides the schema and draft: the adopted settings (when
        this user documents a draft, so a reviewed mark counts only once adopted) and the
        project's source ID."""
        project = self.workspace.project(name)
        adopted: dict[str, Any] | None = None
        if config and project.has_draft(self.user, config):
            try:
                shared = to_plain(project.config_path(config).read_text(encoding="utf-8"))
            except (EditError, OSError):
                shared = {}
            adopted = shared if isinstance(shared, dict) else {}
        return {"adopted": adopted, "source_id": project.source_id}

    def _docs_examples(self, name: str, schema: Schema, chosen: list[str]) -> list[Any]:
        """The project's checked example queries whose tables are all in scope."""
        found = docs_examples.load(self.workspace.project(name).path, schema, load_safety())
        return docs_examples.in_scope(found.examples, chosen)

    def docs(self, name: str, config: str, *, schema_name: str | None = None,
             around: str | None = None, depth: int = 1) -> dict[str, Any]:
        """The dictionary, ontology preview and sizes for the Documentation tab (this user's draft
        when there is one). Names, types, keys, settings and descriptions only: no data."""
        schema, data = self._docs_inputs(name, config)
        try:
            chosen = docs_files.scope(schema, schema_name=schema_name, around=around, depth=depth)
            return docs_files.overview(schema, data, name, chosen,
                                       examples=self._docs_examples(name, schema, chosen),
                                       **self._docs_context(name, config))
        except (docs_files.DocsError, OntologyError) as exc:
            raise UiError(str(exc)) from None

    def docs_file(self, name: str, config: str, fmt: str, *, schema_name: str | None = None,
                  around: str | None = None, depth: int = 1, svg: str | None = None,
                  css_href: str | None = None,
                  include_generation: bool = False) -> tuple[bytes, str, str]:
        """Make one downloadable file: (content, media type, file name).

        Args:
            name: The project.
            config: The configuration whose draft (or shared version) is documented.
            fmt: A key of ``synthgen.ui.docs.FORMATS``.
            schema_name: Keep only this schema's tables.
            around: Keep only this table and its neighbours.
            depth: How many links away the neighbours may be.
            svg: The drawn diagram to embed (``html`` only).
            css_href: This server's print stylesheet, to link instead of carrying style.
            include_generation: Say in the LLM pack how each column is generated.

        Raises:
            UiError: If the scope, format or text is not acceptable.
        """
        schema, data = self._docs_inputs(name, config)
        try:
            chosen = docs_files.scope(schema, schema_name=schema_name, around=around, depth=depth)
            return docs_files.make_file(fmt, schema, data, name, chosen, load_safety(), svg=svg,
                                        css_href=css_href, include_generation=include_generation,
                                        examples=self._docs_examples(name, schema, chosen),
                                        **self._docs_context(name, config))
        except docs_files.DocsError as exc:
            raise UiError(str(exc)) from None

    def docs_archive(self, name: str, config: str, *, schema_name: str | None = None,
                     around: str | None = None, depth: int = 1,
                     include_generation: bool = False) -> tuple[bytes, str, str]:
        """The whole documentation export as one ``<source_id>.sdgdocs.zip``, for other tools:
        (content, media type, file name). It is made from this user's draft when there is one,
        exactly as `synthgen docs --zip` makes it from that file, so the bytes are the same.

        Raises:
            UiError: If an example query is not valid, or the scope or any file is refused.
        """
        from synthgen.docs import archive, snapshot
        from synthgen.docs import export as docs_export

        project = self._project_config(name, config)
        path = project.draft_path(self.user, config) if project.has_draft(self.user, config) \
            else project.config_path(config)
        try:
            inputs, made = docs_export.export_config(
                path, load_safety(), schema_name=schema_name, around=around, depth=depth,
                include_generation=include_generation)
            if inputs.problems:
                names = ", ".join(sorted(p.name for p in inputs.problems))
                raise UiError(f"fix or delete the example queries that are not valid ({names}) "
                              "before downloading for MCP")
            data = archive.build_archive(made)
        except docs_export.DocsError as exc:
            raise UiError(str(exc)) from None
        record = {"source_id": inputs.source_id, "config": config, "entries": len(made.files),
                  "bytes": len(data), "manifest_sha256": hashlib.sha256(
                      made.files["manifest.json"]).hexdigest(),
                  "by": self.user, "utc": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}
        with (project.path / DOCS_EXPORT_LOG).open("a", encoding="utf-8", newline="\n") as log:
            log.write(json.dumps(record) + "\n")
        snapshot.write_snapshot(project.path, snapshot.make_snapshot(inputs.schema, inputs.data,
                                                                     inputs.source_id))
        return data, archive.MEDIA, archive.archive_name(inputs.source_id)

    def add_link(self, name: str, config: str, entry: Any) -> dict[str, Any]:
        """Declare a parent/child link and set its child columns to ``foreign_key`` with no nulls,
        as one draft save. The reply carries ``changes``: each column set and what it held."""
        project = self._project_config(name, config)
        if not _declared_shape_ok(entry):
            raise UiError("the link needs a child table and columns, and a parent table and the "
                          "same number of parent columns")
        current = project.read_config_text(self.user, config)
        try:
            schema = parse_ddl(read_script(project.ddl_path))
            add_from_settings(schema, to_plain(current))
            ops, changes = add_link_ops(to_plain(current), schema, entry)
            text = apply_ops(current, ops)
        except (EditError, LinkError) as exc:
            raise UiError(str(exc)) from None
        project.save_draft(self.user, config, text)
        return {**self._payload(project, config, text), "changes": changes}

    def remove_link(self, name: str, config: str, index: int) -> dict[str, Any]:
        """Remove declared link number ``index`` and clear the settings of its child columns."""
        project = self._project_config(name, config)
        current = project.read_config_text(self.user, config)
        try:
            data = to_plain(current)
            others = [d for i, d in enumerate((data.get("schema") or {}).get("declared_fks") or [])
                      if i != index and _declared_shape_ok(d)]
            schema = parse_ddl(read_script(project.ddl_path))
            add_from_settings(schema, data)
            apply_declared_fks(schema, others)
            text = apply_ops(current, remove_link_ops(data, schema, index))
        except (EditError, LinkError) as exc:
            raise UiError(str(exc)) from None
        project.save_draft(self.user, config, text)
        return self._payload(project, config, text)

    def discard(self, name: str, config: str) -> dict[str, Any]:
        project = self._project_config(name, config)
        project.discard_draft(self.user, config)
        return self._payload(project, config, project.read_config_text(self.user, config))

    def diff(self, name: str, config: str) -> str:
        project = self._project_config(name, config)
        return project.diff_draft(self.user, config) if project.has_draft(self.user, config) \
            else ""

    def export_bundle(self, name: str) -> Path:
        project = self.project(name)
        out = Path(tempfile.mkdtemp(prefix="synthgen-review-")) / f"{project.name}-review.zip"
        try:
            return project.export_bundle(self.user, out)
        except WorkspaceError as exc:
            raise UiError(str(exc)) from None

    def materialize(self, name: str, config: str, use_draft: bool) -> tuple[Path, bool]:
        """A runnable copy of the config (the draft if wanted) in the project folder, so its
        relative paths resolve. The caller removes it. Returns (path, is_draft)."""
        project = self._project_config(name, config)
        is_draft = use_draft and project.has_draft(self.user, config)
        if not is_draft:
            return project.config_path(config), False
        scratch = project.path / f".run-{self.user}-{config}"
        scratch.write_text(project.read_config_text(self.user, config), encoding="utf-8",
                           newline="\n")
        return scratch, True

    # --- the catalogue and the safety view --------------------

    @staticmethod
    def catalogue() -> dict[str, Any]:
        """What forms need to know: every generator, its settings, and the column types it fits."""
        common = {p.name: p.schema for p in COMMON_PARAMS}
        generators = {}
        for name, spec in sorted(GENERATORS.items()):
            generators[name] = {
                "description": spec.description,
                "use_for": spec.use_for, "needs": spec.needs, "example": spec.example,
                "categories": sorted(spec.categories),
                "params": {p.name: {**p.schema, "required": p.required} for p in spec.params},
            }
        return {"generators": generators, "common_params": common,
                "schema": build_config_schema()}

    @staticmethod
    def safety() -> dict[str, Any]:
        """Read-only. Shows what is in force, never a denylist term."""
        settings = load_safety()
        return {
            "editable": False,
            "note": "These settings are locked. They come from the deployment, not from any "
                    "config, and cannot be changed in this tool.",
            "using_default_safety_directory": settings.is_default_source,
            "denylist_entries": settings.entry_count,
            "denylist_fingerprint": settings.fingerprint[:16],
            "denylist_files": [Path(s).name for s in settings.sources],
            "allowed_sql_servers": list(settings.sql_hosts),
            "sql_login_allowed": settings.sql_authentication,
            "windows_login_allowed": settings.windows_authentication,
            "in_docker": bool(os.environ.get("SYNTHGEN_IN_DOCKER")),   # no Windows account here
            "unverified_certificate_servers": list(settings.trust_cert_hosts),
            "empty_tables_allowed": settings.allow_empty_tables,
            "protected_tables": sorted({*ALWAYS_PROTECTED_TABLES, *settings.protected_tables}),
            "sql_login_variables_set": sql_login_status(os.environ),   # yes/no only, never values
            "allowed_local_models": list(settings.ollama_model_patterns),
            "azure_deployments": list(settings.azure_deployments),
            "assistant": {
                "enabled": settings.assistant.enabled, "provider": settings.assistant.provider,
                "model": settings.assistant.model, "tasks": list(settings.assistant.tasks),
                "data_classes": list(settings.assistant.data_classes),
                "max_messages": settings.assistant.max_messages,
                "max_calls_per_day": settings.assistant.max_calls_per_day,
                "key_set": bool(os.environ.get("ANTHROPIC_API_KEY", "").strip()),   # yes/no only
            },
            "database_picker": {"enabled": settings.db_picker.enabled,
                                "prefix": settings.db_picker.prefix},
            "approved_ai_providers": PROVIDERS,
        }
