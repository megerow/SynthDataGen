"""Workspaces, projects, and per-user drafts.

A *workspace* is a folder (local or on a shared drive) that holds one folder per *project*
(one scenario: its DDL, configs, packs, and drafts). It lives **outside** this repository: real
DDL describes a real system, so a project is refused inside the tool's own source tree and a
warning is given inside any other git repository.

Drafts are how analysts change a config without touching the shipped one. Each user has their own
folder (so two analysts never collide on a shared drive), files are written atomically, and a
draft is never applied automatically: it is exported as a review bundle (patch plus files) for the
owner, who adopts it deliberately.
"""

from __future__ import annotations

import datetime as dt
import difflib
import getpass
import hashlib
import json
import os
import re
import shutil
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from synthgen import __version__
from synthgen.config import check_config
from synthgen.docs.ids import SOURCE_ID, default_source_id
from synthgen.fsutil import atomic_write_text, read_script

WORKSPACE_ENV = "SYNTHGEN_WORKSPACE"
MANIFEST = "project.yaml"
TRASH = ".trash"
MAX_DESCRIPTION = 500   # deleted projects wait here until someone empties it by hand
MAX_DDL_BYTES = 5 * 1024 * 1024
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_. -]{0,63}$")
BASE_SUFFIX = ".base-sha256"          # sidecar: hash of the shared config a draft began from
ADOPTION_LOG = "adoptions.log"             # append-only, one JSON line per adoption
_USER_UNSAFE = re.compile(r"[^A-Za-z0-9_.-]+")


class WorkspaceError(RuntimeError):
    """A workspace, project, or draft operation was refused."""


def default_workspace() -> Path:
    return Path(os.environ.get(WORKSPACE_ENV) or Path.home() / "SynthDataGen-workspace")


def current_user() -> str:
    try:
        return _USER_UNSAFE.sub("_", getpass.getuser()) or "user"
    except Exception:  # noqa: BLE001  (no login name in some containers)
        return "user"


def _utc() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def location_problems(path: Path) -> tuple[list[str], list[str]]:
    """(errors, warnings) for where a workspace would live."""
    errors: list[str] = []
    warnings: list[str] = []
    here = path.resolve()
    for parent in [here, *here.parents]:
        if (parent / "src" / "synthgen" / "__init__.py").is_file():
            errors.append(f"{path} is inside the SynthDataGen source tree; projects describe "
                          "real systems and must live elsewhere")
            break
    for parent in [here, *here.parents]:
        if (parent / ".git").exists():
            warnings.append(f"{path} is inside a git repository ({parent}); do not commit real "
                            "project files unless that repository is cleared to hold them")
            break
    return errors, warnings


@dataclass(frozen=True)
class Project:
    name: str
    path: Path
    manifest: dict[str, Any]

    @property
    def ddl_path(self) -> Path:
        return self.path / self.manifest["ddl"]

    @property
    def source_id(self) -> str:
        """What documentation exports name as their source: set in ``project.yaml``, or made
        from the project name."""
        value = self.manifest.get("source_id")
        if isinstance(value, str) and SOURCE_ID.match(value):
            return value
        return default_source_id(self.name)

    @property
    def source_id_is_set(self) -> bool:
        return isinstance(self.manifest.get("source_id"), str)

    @property
    def configs(self) -> list[str]:
        return list(self.manifest.get("configs", ["config.yaml"]))

    def config_path(self, name: str | None = None) -> Path:
        name = name or self.configs[0]
        if name not in self.configs:
            raise WorkspaceError(f"{name!r} is not a config of project {self.name!r}")
        return self.path / name

    # --- drafts -------------------------------------------------------------------------------

    def drafts_dir(self, user: str) -> Path:
        return self.path / "drafts" / (_USER_UNSAFE.sub("_", user) or "user")

    def draft_path(self, user: str, config_name: str) -> Path:
        self.config_path(config_name)  # must be a real config of the project
        return self.drafts_dir(user) / config_name

    def has_draft(self, user: str, config_name: str) -> bool:
        return self.draft_path(user, config_name).is_file()

    def read_config_text(self, user: str, config_name: str) -> str:
        """The user's draft if there is one, otherwise the shipped config."""
        draft = self.draft_path(user, config_name)
        source = draft if draft.is_file() else self.config_path(config_name)
        return source.read_text(encoding="utf-8")

    def save_draft(self, user: str, config_name: str, text: str) -> list[str]:
        """Save a draft (atomically). Returns validation problems; a draft with problems is
        still saved so work is not lost, but it can be reviewed and fixed."""
        path = self.draft_path(user, config_name)
        if not path.is_file():
            # Remember which shared version this draft started from, so a reviewer can tell
            # whether the shared config changed in the meantime.
            atomic_write_text(self._base_path(user, config_name),
                              self._shared_hash(config_name) + "\n")
        atomic_write_text(path, text)
        return self.validate_text(text, config_name)

    def _base_path(self, user: str, config_name: str) -> Path:
        return self.drafts_dir(user) / f"{config_name}{BASE_SUFFIX}"

    def _shared_hash(self, config_name: str) -> str:
        return hashlib.sha256(self.config_path(config_name).read_bytes()).hexdigest()

    def base_status(self, user: str, config_name: str) -> str:
        """``same``, ``changed`` (the shared config was adopted over since the draft began) or
        ``unknown`` (a draft that began before this was recorded)."""
        try:
            recorded = self._base_path(user, config_name).read_text(encoding="utf-8").strip()
        except OSError:
            return "unknown"
        return "same" if recorded == self._shared_hash(config_name) else "changed"

    def validate_text(self, text: str, config_name: str | None = None) -> list[str]:
        """Errors in config text, checked where it would live so relative paths resolve."""
        # A name of its own for every call: the page asks for the settings and the hints at the same
        # moment, and two checks of the same text must not share (and delete) one file.
        scratch = self.path / f".check-{os.getpid()}-{uuid.uuid4().hex[:12]}.yaml"
        try:
            scratch.write_text(text, encoding="utf-8", newline="\n")
            _, issues = check_config(scratch)
            return [str(i).replace(str(scratch), config_name or "draft") for i in issues
                    if i.severity == "error"]
        finally:
            scratch.unlink(missing_ok=True)

    def discard_draft(self, user: str, config_name: str) -> bool:
        path = self.draft_path(user, config_name)
        self._base_path(user, config_name).unlink(missing_ok=True)
        if path.is_file():
            path.unlink()
            return True
        return False

    def list_drafts(self, user: str) -> list[str]:
        folder = self.drafts_dir(user)
        return sorted(c for c in self.configs if (folder / c).is_file())

    def diff_draft(self, user: str, config_name: str) -> str:
        shipped = self.config_path(config_name).read_text(encoding="utf-8")
        draft = self.draft_path(user, config_name).read_text(encoding="utf-8")
        return "".join(difflib.unified_diff(shipped.splitlines(keepends=True),
                                            draft.splitlines(keepends=True),
                                            f"a/{config_name}", f"b/{config_name}"))

    def export_bundle(self, user: str, out: Path) -> Path:
        """A zip for the reviewer: patch, draft files, validation results, how to apply them."""
        names = self.list_drafts(user)
        if not names:
            raise WorkspaceError(f"{user} has no drafts in project {self.name!r}")
        patches: list[str] = []
        entries: list[dict[str, Any]] = []
        for name in names:
            text = self.draft_path(user, name).read_text(encoding="utf-8")
            problems = self.validate_text(text, name)
            patch = self.diff_draft(user, name)
            if patch:
                patches.append(patch)
            entries.append({
                "config": name,
                "shipped_sha256": hashlib.sha256(
                    self.config_path(name).read_bytes()).hexdigest(),
                "draft_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "changed": bool(patch), "validation_errors": problems,
            })
        manifest = {"project": self.name, "author": user, "exported_utc": _utc(),
                    "tool_version": __version__, "drafts": entries}
        review = [f"# Review: {self.name}", "",
                  f"Author: {user}   Exported: {manifest['exported_utc']}", "",
                  "| Config | Changed | Problems |", "|---|---|---|"]
        review += [f"| {e['config']} | {'yes' if e['changed'] else 'no'} | "
                   f"{len(e['validation_errors']) or 'none'} |" for e in entries]
        review += ["", "## How to apply", "",
                   "1. Read `changes.patch`. Check only invented values and cleared aggregates "
                   "were used.", "2. Run `synthgen validate --preset ...` on the draft files.",
                   f"3. Adopt with `synthgen workspace adopt {self.name} <config> --user {user}` "
                   "(the original is backed up first)."]
        out.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("REVIEW.md", "\n".join(review) + "\n")
            bundle.writestr("changes.patch", "\n".join(patches))
            bundle.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
            for name in names:
                bundle.write(self.draft_path(user, name), f"drafts/{name}")
        return out

    def adoptions(self, limit: int = 20) -> list[dict[str, Any]]:
        """Who adopted what and when (newest first), from the project's adoption log."""
        log = self.path / ADOPTION_LOG
        if not log.is_file():
            return []
        entries: list[dict[str, Any]] = []
        for line in log.read_text(encoding="utf-8").splitlines():
            try:
                entries.append(json.loads(line))
            except ValueError:
                continue
        return list(reversed(entries))[:limit]

    def adopt_draft(self, user: str, config_name: str, *, by: str | None = None) -> Path:
        """Replace the shipped config with a draft (the owner's deliberate step). The previous
        version is kept next to it, and the adoption is logged (who, whose draft, when).
        Refuses a draft that does not validate."""
        text = self.draft_path(user, config_name).read_text(encoding="utf-8")
        problems = self.validate_text(text, config_name)
        if problems:
            raise WorkspaceError("the draft has problems and was not adopted: " + problems[0])
        target = self.config_path(config_name)
        backup = target.with_name(f"{target.name}.bak-{_utc().replace(':', '')}")
        base = self.base_status(user, config_name)
        shutil.copy2(target, backup)
        atomic_write_text(target, text)
        self.discard_draft(user, config_name)
        entry = {"utc": _utc(), "config": config_name, "adopted_by": by or current_user(),
                 "draft_of": user, "backup": backup.name, "base": base,
                 "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}
        with (self.path / ADOPTION_LOG).open("a", encoding="utf-8", newline="\n") as log:
            log.write(json.dumps(entry) + "\n")
        return backup


class Workspace:
    def __init__(self, root: Path | None = None, *, create: bool = False):
        self.root = Path(root) if root else default_workspace()
        errors, self.warnings = location_problems(self.root)
        if errors:
            raise WorkspaceError(errors[0])
        if create:
            self.root.mkdir(parents=True, exist_ok=True)

    def footprint(self, name: str) -> dict[str, dict[str, int]]:
        """What else a project holds, by user: their drafts and runs. Shown before a delete."""
        project = self.project(name)
        users: dict[str, dict[str, int]] = {}
        for kind in ("drafts", "runs"):
            folder = project.path / kind
            if not folder.is_dir():
                continue
            for user_dir in sorted(p for p in folder.iterdir() if p.is_dir()):
                count = sum(1 for p in user_dir.iterdir() if not p.name.endswith(BASE_SUFFIX))
                if count:
                    users.setdefault(user_dir.name, {"drafts": 0, "runs": 0})[kind] = count
        return users

    def set_description(self, name: str, description: str) -> Project:
        """Change a project's description (shared notes about it; not part of any config)."""
        description = description.strip()
        if len(description) > MAX_DESCRIPTION:
            raise WorkspaceError(f"the description is limited to {MAX_DESCRIPTION} characters")
        project = self.project(name)
        manifest = dict(project.manifest)
        manifest["description"] = description
        atomic_write_text(project.path / MANIFEST, yaml.safe_dump(manifest, sort_keys=False))
        return self.project(name)

    def set_source_id(self, name: str, source_id: str) -> Project:
        """Set the ID that documentation exports name as their source. It must fit the format and
        not be another project's ID in this workspace."""
        source_id = source_id.strip()
        if not SOURCE_ID.match(source_id):
            raise WorkspaceError("a source ID is 3 to 63 characters: lower-case letters, digits "
                                 "and '-', starting with a letter")
        project = self.project(name)
        for other in self.list_projects():
            if other.name != project.name and other.source_id == source_id:
                raise WorkspaceError(f"project {other.name!r} already uses the source ID "
                                     f"{source_id!r}")
        manifest = dict(project.manifest)
        manifest["source_id"] = source_id
        atomic_write_text(project.path / MANIFEST, yaml.safe_dump(manifest, sort_keys=False))
        return self.project(name)

    def delete_project(self, name: str, by: str) -> Path:
        """Move a project (with every user's drafts and runs) into ``.trash`` and return where.

        Nothing is erased: to undo, move the folder back to the workspace under its old name.
        """
        project = self.project(name)
        stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%d-%H%M%S")
        trash = self.root / TRASH
        trash.mkdir(exist_ok=True)
        target = trash / f"{project.name}-{stamp}"
        try:
            shutil.move(str(project.path), str(target))
        except OSError as exc:
            raise WorkspaceError(f"could not move {project.name} to the trash: {exc}") from None
        note = (f"Project {project.name} was deleted by {by} on {_utc()}.\n"
                f"To restore it, move this folder back to {self.root} and rename it "
                f"{project.name}.\n")
        (target / "DELETED.txt").write_text(note, encoding="utf-8")
        return target

    def seed_from(self, source: Path) -> list[str]:
        """Copy projects shipped with an install (e.g. in the Docker image) into this workspace.

        Only projects that are not already here are copied, so an analyst's drafts, runs, and any
        edits the owner has adopted are never overwritten. Returns the names copied.
        """
        copied: list[str] = []
        if not source.is_dir():
            return copied
        for folder in sorted(source.iterdir()):
            if not (folder / MANIFEST).is_file():
                continue
            try:
                manifest = yaml.safe_load((folder / MANIFEST).read_text(encoding="utf-8")) or {}
                name = str(manifest.get("name") or folder.name)
                self._check_name(name)
            except (OSError, yaml.YAMLError, WorkspaceError):
                continue   # a shipped project that cannot be read is skipped, not fatal
            if not (self.root / name).exists():
                shutil.copytree(folder, self.root / name)
                copied.append(name)
        return copied

    def list_projects(self) -> list[Project]:
        if not self.root.is_dir():
            return []
        found = []
        for folder in sorted(self.root.iterdir()):
            if (folder / MANIFEST).is_file():
                found.append(self._load(folder))
        return found

    def _load(self, folder: Path) -> Project:
        try:
            manifest = yaml.safe_load((folder / MANIFEST).read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as exc:
            raise WorkspaceError(f"{folder.name}: cannot read {MANIFEST}: {exc}") from None
        if "ddl" not in manifest:
            raise WorkspaceError(f"{folder.name}: {MANIFEST} must name its `ddl` file")
        return Project(manifest.get("name", folder.name), folder, manifest)

    def project(self, name: str) -> Project:
        self._check_name(name)
        folder = self.root / name
        if not (folder / MANIFEST).is_file():
            raise WorkspaceError(f"no project named {name!r} in {self.root}")
        return self._load(folder)

    @staticmethod
    def _check_name(name: str) -> None:
        if not _NAME.match(name) or ".." in name:
            raise WorkspaceError(
                "a project name uses letters, digits, spaces, '-', '_' and '.', "
                "starts with a letter or digit, and is at most 64 characters")

    def create_blank_project(self, name: str, *, description: str = "",
                             seed: int = 20260101) -> Project:
        """Create a project with no DDL tables: a placeholder DDL file and a starter config whose
        tables are all added in the settings."""
        from synthgen.config.schema_build import render
        from synthgen.scaffold.init import BLANK_DDL, SCHEMA_FILE, blank_config_text

        self._check_name(name)
        folder = self.root / name
        if folder.exists():
            raise WorkspaceError(f"project {name!r} already exists")
        folder.mkdir(parents=True)
        try:
            atomic_write_text(folder / "schema.sql", BLANK_DDL)
            atomic_write_text(folder / "config.yaml", blank_config_text(seed))
            atomic_write_text(folder / SCHEMA_FILE, render())
            manifest = {"name": name, "description": description, "ddl": "schema.sql",
                        "configs": ["config.yaml"], "created_utc": _utc(),
                        "created_with": __version__}
            atomic_write_text(folder / MANIFEST, yaml.safe_dump(manifest, sort_keys=False))
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return self._load(folder)

    def create_project(self, name: str, ddl_file: Path, *, description: str = "",
                       seed: int = 20260101) -> Project:
        """Create a project from a DDL file: copy it in and scaffold a starter config."""
        from synthgen.scaffold.init import write_starter_config

        self._check_name(name)
        folder = self.root / name
        if folder.exists():
            raise WorkspaceError(f"project {name!r} already exists")
        if not ddl_file.is_file():
            raise WorkspaceError(f"DDL file {ddl_file} not found")
        if ddl_file.stat().st_size > MAX_DDL_BYTES:
            raise WorkspaceError("the DDL file is larger than 5 MB; split it or remove data "
                                 "statements")
        folder.mkdir(parents=True)
        try:
            atomic_write_text(folder / "schema.sql", read_script(ddl_file))  # stored as UTF-8
            write_starter_config(folder / "schema.sql", folder / "config.yaml", seed=seed)
            manifest = {"name": name, "description": description, "ddl": "schema.sql",
                        "configs": ["config.yaml"], "created_utc": _utc(),
                        "created_with": __version__}
            atomic_write_text(folder / MANIFEST, yaml.safe_dump(manifest, sort_keys=False))
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)  # never leave a half-made project behind
            raise
        return self._load(folder)
