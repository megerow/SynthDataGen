"""Export a project's definition to one zip, and import such a zip as a new project.

The file holds the *definition* only: the DDL, the shared configs, the pack files they use, the
project's own sample files, and its approved text pools with their seeds. Never drafts, run output,
backups, the adoption log, or denylist files.

An imported file is untrusted input. Nothing is extracted blindly: every entry is checked against an
allow-list of names and size limits, every file's SHA-256 against ``export.json``, and every text
(config, description, packs, pool items, seeds, sample text) against the locked leak check before
anything is written to the workspace. Pools arrive **unapproved**: an approval record in a file
proves nothing, and approval belongs to the environment (its denylist and its approvers).

Layout of the zip (anything else is refused):

    export.json                       format version, tool version, per-file SHA-256
    project.yaml  schema.sql  <config>.yaml
    packs/<file>.yaml
    lists/<file>.txt
    queries/<name>.sql                example question-and-SQL pairs
    samples/manifest.json  samples/<file>
    pools/<name>.pool.yaml  pools/<name>.<id>.pool.json  pools/seeds/<name>.txt
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import re
import shutil
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from synthgen import __version__
from synthgen.fsutil import atomic_write_text
from synthgen.safety import SafetySettings, load_safety
from synthgen.samples import (
    ALLOWED_TYPES,
    MAX_PROJECT_BYTES,
    MAX_PROJECT_FILES,
    MAX_SAMPLE_BYTES,
    SampleError,
    clean_tags,
    content_problem,
    load_library,
    readable_text,
)
from synthgen.samples import (
    MANIFEST as SAMPLE_MANIFEST,
)
from synthgen.workspace import MAX_DDL_BYTES, Workspace, WorkspaceError

FORMAT_VERSION = 1
EXPORT_JSON = "export.json"
TRANSFER_LOG = "transfers.log"
REMINDER = "Fictional data only. Never add real client, matter or personnel data to a project."

MAX_ENTRIES = 300
MAX_TOTAL_BYTES = 50 * 1024 * 1024
MAX_ENTRY_BYTES = max(MAX_SAMPLE_BYTES, MAX_DDL_BYTES)
BIG_ENTRY = 1024 * 1024          # entries above this are also checked for an absurd ratio
MAX_RATIO = 100
MAX_UPLOAD_BYTES = MAX_TOTAL_BYTES + 1024 * 1024
ZIP_TIME = (2026, 1, 1, 0, 0, 0)

_ROOT_FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\.ya?ml$")
_PACK = re.compile(r"^packs/[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\.ya?ml$")
_LIST = re.compile(r"^lists/[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\.txt$")
_QUERY = re.compile(r"^queries/[A-Za-z0-9][A-Za-z0-9_-]{0,59}\.sql$")
_SAMPLE_FILE = re.compile(r"^samples/[A-Za-z0-9][A-Za-z0-9_.-]{0,100}$")
_POOL_SPEC = re.compile(r"^pools/[A-Za-z][A-Za-z0-9_-]{0,63}\.pool\.yaml$")
_POOL_FILE = re.compile(r"^pools/[A-Za-z][A-Za-z0-9_-]{0,63}\.[0-9a-f]{12}\.pool\.json$")
_SEED = re.compile(r"^pools/seeds/[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\.txt$")
_RESERVED_ROOT = {EXPORT_JSON, "project.yaml", "schema.sql"}


class BundleError(ValueError):
    """An export or import was refused. ``problems`` lists everything found; nothing was changed."""

    def __init__(self, problems: list[str] | str, *, name_taken: bool = False,
                 source_id_taken: bool = False):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        self.name_taken = name_taken
        self.source_id_taken = source_id_taken
        super().__init__("; ".join(self.problems))


@dataclass
class ExportSummary:
    path: Path
    files: list[tuple[str, int]] = field(default_factory=list)
    pools: list[str] = field(default_factory=list)
    pools_left_out: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    sha256: str = ""
    bytes: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"files": [{"path": p, "bytes": n} for p, n in self.files], "pools": self.pools,
                "pools_left_out": self.pools_left_out, "notes": self.notes,
                "sha256": self.sha256, "bytes": self.bytes, "reminder": REMINDER}


@dataclass
class ImportResult:
    name: str
    path: Path
    warnings: list[str] = field(default_factory=list)
    pools_needing_approval: list[str] = field(default_factory=list)
    samples: int = 0
    tables: int = 0
    lists: int = 0
    queries: int = 0
    source_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "warnings": self.warnings,
                "pools_needing_approval": self.pools_needing_approval,
                "samples": self.samples, "tables": self.tables, "lists": self.lists,
                "queries": self.queries, "source_id": self.source_id}


def _utc() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _log(workspace: Workspace, record: dict[str, Any]) -> None:
    with (workspace.root / TRANSFER_LOG).open("a", encoding="utf-8", newline="\n") as log:
        log.write(json.dumps(record) + "\n")


# ---------------------------------------------------------------------------------------------
# export
# ---------------------------------------------------------------------------------------------


def _write_zip(entries: dict[str, bytes], out: Path) -> bytes:
    """A deterministic zip: sorted names, fixed timestamps, no extra attributes."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, entries[name])
    data = buffer.getvalue()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    return data


def _read_yaml(data: bytes, what: str) -> dict[str, Any]:
    try:
        doc = yaml.safe_load(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise BundleError(f"{what} is not valid YAML: {exc}") from None
    return doc if isinstance(doc, dict) else {}


def export_project(workspace: Workspace, name: str, out: Path, *, by: str = "") -> ExportSummary:
    """Write the project's definition to ``out`` (a zip). Returns what went in and what stayed
    out."""
    from synthgen.pools.store import PoolError, load_pool, read_registry

    try:
        project = workspace.project(name)
    except WorkspaceError as exc:
        raise BundleError(str(exc)) from None
    folder = project.path
    entries: dict[str, bytes] = {}
    summary = ExportSummary(Path(out))

    try:
        ddl = project.ddl_path.read_bytes()
    except OSError as exc:
        raise BundleError(f"cannot read the DDL file: {exc.strerror}") from None
    entries["schema.sql"] = ddl
    meta = {"name": project.name, "description": project.manifest.get("description", ""),
            "ddl": "schema.sql", "configs": list(project.configs)}
    if project.source_id_is_set:
        meta["source_id"] = project.source_id
    entries["project.yaml"] = yaml.safe_dump(meta, sort_keys=False,
                                             allow_unicode=True).encode("utf-8")

    packs: list[str] = []
    used_lists: set[str] = set()
    for config_name in project.configs:
        if not _ROOT_FILE.match(config_name) or config_name in _RESERVED_ROOT:
            raise BundleError(f"config file name {config_name!r} cannot be exported")
        try:
            raw = project.config_path(config_name).read_bytes()
        except (OSError, WorkspaceError) as exc:
            raise BundleError(f"cannot read config {config_name!r}: {exc}") from None
        entries[config_name] = raw
        doc = _read_yaml(raw, config_name)
        for pack in doc.get("packs") or []:
            packs.append(str(pack))
        used_lists |= _list_refs(doc)
        extras = (doc.get("safety") or {}).get("extra_denylist_files") or []
        if extras:
            summary.notes.append(
                f"{config_name} names {len(extras)} extra denylist file(s). Denylist files hold "
                "sensitive terms and are never exported; the importing side drops that reference "
                "(its own locked denylist still applies).")
    for pack in sorted(set(packs)):
        if not _PACK.match(pack):
            raise BundleError(f"pack file {pack!r} must be inside the project's packs folder "
                              "(packs/<name>.yaml) to be exported")
        path = (folder / pack).resolve()
        if not path.is_relative_to(folder.resolve()) or not path.is_file():
            raise BundleError(f"pack file {pack!r} is missing")
        entries[pack] = path.read_bytes()

    _export_lists(folder, used_lists, entries, summary)
    _export_queries(folder, entries, summary)
    _export_samples(folder, entries)

    registry = read_registry(folder / "pools") if (folder / "pools").is_dir() else {}
    for pool_path in sorted((folder / "pools").glob("*.pool.json")):
        try:
            pool = load_pool(pool_path)
        except PoolError:
            summary.pools_left_out.append(f"{pool_path.name} (damaged)")
            continue
        entry = registry.get(pool.name)
        if not (entry and entry.get("sha256") == pool.sha256):
            summary.pools_left_out.append(f"{pool.name} (not approved)")
            continue
        entries[f"pools/{pool_path.name}"] = pool_path.read_bytes()
        summary.pools.append(pool.name)
        spec = folder / "pools" / f"{pool.name}.pool.yaml"
        if spec.is_file():
            entries[f"pools/{spec.name}"] = spec.read_bytes()
            seed = _doc_value(spec.read_bytes(), "seed_file")
            if seed:
                seed_path = (spec.parent / seed).resolve()
                key = f"pools/{seed_path.relative_to((folder / 'pools').resolve()).as_posix()}" \
                    if seed_path.is_relative_to((folder / "pools").resolve()) else ""
                if _SEED.match(key) and seed_path.is_file():
                    entries[key] = seed_path.read_bytes()
                else:
                    summary.notes.append(f"the seed file of pool {pool.name} is outside "
                                         "pools/seeds and was not exported")
    summary.pools.sort()

    manifest = {"format": FORMAT_VERSION, "tool_version": __version__, "project": project.name,
                "description": project.manifest.get("description", ""), "reminder": REMINDER,
                "files": {path: _sha(data) for path, data in sorted(entries.items())}}
    entries[EXPORT_JSON] = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode()
    data = _write_zip(entries, Path(out))
    summary.files = [(p, len(d)) for p, d in sorted(entries.items())]
    summary.sha256, summary.bytes = _sha(data), len(data)
    _log(workspace, {"action": "export", "project": project.name, "by": by, "utc": _utc(),
                     "sha256": summary.sha256, "files": len(entries)})
    return summary


def _list_refs(doc: dict[str, Any]) -> set[str]:
    """The `values_file` paths a parsed config names."""
    found: set[str] = set()
    tables = doc.get("tables") if isinstance(doc.get("tables"), dict) else {}
    for table in tables.values():
        columns = table.get("columns") if isinstance(table, dict) else None
        for gen in (columns or {}).values():
            if isinstance(gen, dict) and isinstance(gen.get("values_file"), str):
                found.add(gen["values_file"])
    return found


def _export_lists(folder: Path, used: set[str], entries: dict[str, bytes],
                  summary: ExportSummary) -> None:
    """Add the project's lists. A list a config uses must be present and sound; others that
    cannot be exported (odd name, too large) are left out with a note."""
    from synthgen import lists

    for name in sorted(used):
        if not lists.is_valid_path(name):
            raise BundleError(f"list file {name!r} must be lists/<name>.txt to be exported")
    folder_lists = folder / lists.LIST_DIR
    if folder_lists.is_dir() and not folder_lists.is_symlink():
        for path in sorted(folder_lists.iterdir()):
            key = f"{lists.LIST_DIR}/{path.name}"
            if path.is_symlink() or not path.is_file():
                continue
            if not _LIST.match(key) or path.stat().st_size > lists.MAX_BYTES:
                if key in used:
                    raise BundleError(f"list file {key!r} cannot be exported (name or size)")
                summary.notes.append(f"{key} was not exported (unusable name or too large)")
                continue
            entries[key] = path.read_bytes()
    for name in sorted(used):
        if name not in entries:
            raise BundleError(f"list file {name!r} is missing")
    if sum(1 for n in entries if n.startswith("lists/")) > lists.MAX_PROJECT_LISTS:
        raise BundleError(f"a project can hold at most {lists.MAX_PROJECT_LISTS} lists")


def _export_queries(folder: Path, entries: dict[str, bytes], summary: ExportSummary) -> None:
    """Add the project's example question-and-SQL pairs. A file with an odd name or over the size
    limit, and any past the count limit, is left out with a note."""
    from synthgen.docs import examples

    for path in examples.files(folder):
        key = f"{examples.QUERY_DIR}/{path.name}"
        if not _QUERY.match(key) or path.stat().st_size > examples.MAX_FILE_BYTES:
            summary.notes.append(f"{key} was not exported (unusable name or too large)")
            continue
        if sum(1 for n in entries if n.startswith("queries/")) >= examples.MAX_EXAMPLES:
            summary.notes.append(f"{key} was not exported (a project holds at most "
                                 f"{examples.MAX_EXAMPLES} example queries)")
            continue
        entries[key] = path.read_bytes()


def _doc_value(raw: bytes, key: str) -> str:
    value = _read_yaml(raw, key).get(key)
    return value if isinstance(value, str) else ""


def _export_samples(folder: Path, entries: dict[str, bytes]) -> None:
    manifest_path = folder / "samples" / SAMPLE_MANIFEST
    if not manifest_path.is_file():
        return
    try:
        listed = json.loads(manifest_path.read_text(encoding="utf-8"))["samples"]
        files = [e["file"] for e in listed]
    except (OSError, ValueError, KeyError, TypeError):
        raise BundleError("the project's sample manifest is unreadable") from None
    entries[f"samples/{SAMPLE_MANIFEST}"] = manifest_path.read_bytes()
    for file in files:
        path = folder / "samples" / file
        if not _SAMPLE_FILE.match(f"samples/{file}") or not path.is_file():
            raise BundleError(f"sample file {file!r} is missing or has an unusable name")
        entries[f"samples/{file}"] = path.read_bytes()


# ---------------------------------------------------------------------------------------------
# import
# ---------------------------------------------------------------------------------------------


def _symlink(info: zipfile.ZipInfo) -> bool:
    return (info.external_attr >> 16) & 0o170000 == 0o120000


def _unsafe_name(name: str) -> bool:
    if not name or name.startswith("/") or "\\" in name or ":" in name or "\x00" in name:
        return True
    return any(part in {"", ".", ".."} for part in name.rstrip("/").split("/"))


def read_container(data: bytes) -> dict[str, bytes]:
    """Open the zip and return every entry's bytes, refusing anything oversized or unsafe.
    Never extracts to disk."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise BundleError(f"the file is larger than {MAX_UPLOAD_BYTES // 1024 // 1024} MB")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise BundleError("this is not a project file (it is not a valid zip)") from None
    with zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if len(infos) > MAX_ENTRIES:
            raise BundleError(f"the file holds more than {MAX_ENTRIES} entries")
        problems: list[str] = []
        seen: set[str] = set()
        total = 0
        for info in infos:
            name = info.filename
            if _unsafe_name(name):
                problems.append(f"{name!r} is not an allowed file name")
            elif _symlink(info):
                problems.append(f"{name} is a link, which is not allowed")
            elif name.casefold() in seen:
                problems.append(f"{name} appears more than once")
            elif info.flag_bits & 0x1:
                problems.append(f"{name} is encrypted")
            if info.file_size > MAX_ENTRY_BYTES:
                problems.append(f"{name} is larger than {MAX_ENTRY_BYTES // 1024 // 1024} MB")
            elif (info.file_size > BIG_ENTRY and info.compress_size
                  and info.file_size / info.compress_size > MAX_RATIO):
                problems.append(f"{name} is compressed more than {MAX_RATIO}:1 (refused)")
            seen.add(name.casefold())
            total += info.file_size
        if total > MAX_TOTAL_BYTES:
            problems.append(f"the contents are larger than {MAX_TOTAL_BYTES // 1024 // 1024} MB")
        if problems:
            raise BundleError(problems)
        out: dict[str, bytes] = {}
        for info in infos:
            with zf.open(info) as handle:
                blob = handle.read(info.file_size + 1)      # a lying header cannot get past this
            if len(blob) != info.file_size:
                raise BundleError(f"{info.filename} is not the size its header says")
            out[info.filename] = blob
        return out


DOCS_EXPORT = ("this is a documentation export for other tools (a .sdgdocs.zip), not a "
               "project; import the project file (a .zip from Export project) instead")


def _is_docs_export(entries: dict[str, bytes]) -> bool:
    """Whether the zip is a documentation export (see ``synthgen.docs.archive``)."""
    try:
        return json.loads(entries["manifest.json"].decode("utf-8")).get("kind") == \
            "synthgen-docs-export"
    except (KeyError, UnicodeDecodeError, ValueError, AttributeError):
        return False


def _check_integrity(entries: dict[str, bytes]) -> dict[str, Any]:
    raw = entries.get(EXPORT_JSON)
    if raw is None and _is_docs_export(entries):
        raise BundleError(DOCS_EXPORT)
    if raw is None:
        raise BundleError(f"this is not a project file ({EXPORT_JSON} is missing)")
    try:
        manifest = json.loads(raw.decode("utf-8"))
        files = manifest["files"]
        version = manifest["format"]
    except (UnicodeDecodeError, ValueError, KeyError, TypeError):
        raise BundleError(f"{EXPORT_JSON} is unreadable") from None
    if version != FORMAT_VERSION or not isinstance(files, dict):
        raise BundleError(f"this project file uses format {version!r}; this version of the tool "
                          f"reads format {FORMAT_VERSION}. Export it again from a matching "
                          "version.")
    others = {n for n in entries if n != EXPORT_JSON}
    problems = [f"{n} is in the file but not listed in {EXPORT_JSON}"
                for n in sorted(others - set(files))]
    problems += [f"{n} is listed in {EXPORT_JSON} but missing" for n in sorted(set(files) - others)]
    problems += [f"{n} was changed after the file was made (its checksum does not match)"
                 for n in sorted(others & set(files)) if _sha(entries[n]) != files[n]]
    if problems:
        raise BundleError(problems)
    return manifest


def _adds_tables(raw: bytes, name: str) -> bool:
    """Whether a config adds tables of its own in ``schema.added``."""
    try:
        added = ((_read_yaml(raw, name).get("schema") or {}).get("added") or {})
    except BundleError:
        return False
    return bool(isinstance(added, dict) and added.get("tables"))


def _check_names(entries: dict[str, bytes], configs: list[str]) -> None:
    allowed_root = _RESERVED_ROOT | set(configs)
    bad = []
    for name in sorted(entries):
        if name in allowed_root:
            continue
        if any(p.match(name) for p in (_PACK, _LIST, _QUERY, _SAMPLE_FILE, _POOL_SPEC, _POOL_FILE,
                                       _SEED)):
            continue
        bad.append(f"{name} is not a file a project file may contain")
    if bad:
        raise BundleError(bad)


def _drop_extra_denylist(text: str) -> tuple[str, bool]:
    """Remove ``safety.extra_denylist_files`` (comments and layout kept): (text, dropped)."""
    from synthgen.yamlutil import round_trip_yaml

    y = round_trip_yaml()
    root = y.load(text)
    safety = root.get("safety") if hasattr(root, "get") else None
    if not hasattr(safety, "keys") or "extra_denylist_files" not in safety:
        return text, False
    del safety["extra_denylist_files"]
    if not safety:
        del root["safety"]
    buffer = io.StringIO()
    y.dump(root, buffer)
    return buffer.getvalue(), True


def import_project(workspace: Workspace, data: bytes, new_name: str | None = None, *,
                   by: str = "", safety: SafetySettings | None = None,
                   source_id: str | None = None) -> ImportResult:
    """Create a new project from an exported file, or raise BundleError listing every problem.
    The workspace is left exactly as it was unless the whole import succeeds.

    ``source_id`` replaces the one in the file (for a copy imported beside its original). A source
    ID another project here already uses is refused (``source_id_taken``)."""
    from synthgen.config import check_config
    from synthgen.pools.spec import PoolSpecError, load_pool_spec
    from synthgen.pools.store import PoolError, load_pool
    from synthgen.schema import parse_ddl
    from synthgen.schema.report import condense_warnings

    safety = safety or load_safety()
    entries = read_container(data)
    manifest = _check_integrity(entries)
    if "project.yaml" not in entries or "schema.sql" not in entries:
        raise BundleError("project.yaml or schema.sql is missing")
    meta = _read_yaml(entries["project.yaml"], "project.yaml")
    configs = [str(c) for c in meta.get("configs") or []]
    if not configs or any(not _ROOT_FILE.match(c) or c in _RESERVED_ROOT for c in configs):
        raise BundleError("project.yaml lists no usable config files")
    _check_names(entries, configs)

    name = (new_name or str(meta.get("name") or manifest.get("project") or "")).strip()
    try:
        workspace._check_name(name)
    except WorkspaceError as exc:
        raise BundleError(str(exc)) from None
    if (workspace.root / name).exists():
        raise BundleError(f"a project named {name!r} already exists here; choose another name",
                          name_taken=True)

    from synthgen.docs.ids import SOURCE_ID, default_source_id

    wanted = (source_id or "").strip() or str(meta.get("source_id") or "").strip()
    if wanted and not SOURCE_ID.match(wanted):
        raise BundleError("the source ID must be 3 to 63 characters: lower-case letters, digits "
                          "and '-', starting with a letter")
    effective = wanted or default_source_id(name)
    for other in workspace.list_projects():
        if other.source_id == effective:
            raise BundleError(f"project {other.name!r} already uses the source ID {effective!r}; "
                              "give this project a different source ID", source_id_taken=True)

    problems: list[str] = []
    warnings: list[str] = []
    description = str(meta.get("description") or "")
    from synthgen.workspace import MAX_DESCRIPTION
    if len(description) > MAX_DESCRIPTION:
        problems.append(f"the description is longer than {MAX_DESCRIPTION} characters")

    # the DDL
    try:
        ddl_text = entries["schema.sql"].decode("utf-8-sig")
    except UnicodeDecodeError:
        raise BundleError("schema.sql is not UTF-8 text") from None
    schema = parse_ddl(ddl_text)
    if not schema.tables and not any(_adds_tables(entries[c], c) for c in configs):
        problems.append("schema.sql defines no tables, and the settings add none")
    warnings += [f"schema: {w}"
                 for w in condense_warnings([str(w) for w in schema.warnings])[:10]]

    # stage everything privately, then check it the way a normal project is checked
    stage = workspace.root / f".import-{uuid.uuid4().hex[:10]}"
    try:
        stage.mkdir(parents=True)
        atomic_write_text(stage / "schema.sql", ddl_text)
        for config in configs:
            text = entries[config].decode("utf-8-sig", errors="replace")
            doc = _read_yaml(entries[config], config)
            if (doc.get("schema") or {}).get("ddl") != "schema.sql":
                problems.append(f"{config}: schema.ddl must be exactly schema.sql")
            for pack in doc.get("packs") or []:
                if not _PACK.match(str(pack)) or str(pack) not in entries:
                    problems.append(f"{config}: pack {pack!r} is not in the file")
            for ref in sorted(_list_refs(doc)):
                if not _LIST.match(ref) or ref not in entries:
                    problems.append(f"{config}: list {ref!r} is not in the file")
            try:
                text, dropped = _drop_extra_denylist(text)
            except Exception:  # noqa: BLE001  (a config that will not parse is reported below)
                dropped = False
            if dropped:
                warnings.append(f"{config}: its extra denylist file reference was removed (those "
                                "files are never exported); re-add it if the project needs it")
            atomic_write_text(stage / config, text)
            entries[config] = text.encode("utf-8")
        for path in sorted(p for p in entries if p.startswith("packs/")):
            atomic_write_text(stage / path, entries[path].decode("utf-8-sig", errors="replace"))
        list_count = _stage_lists(stage, entries, safety, problems)
        query_count = _stage_queries(stage, entries, safety, problems)

        # configs must validate against the DDL, with the normal messages
        if not problems:
            for config in configs:
                loaded, issues = check_config(stage / config)
                for issue in issues:
                    if issue.severity != "error":
                        warnings.append(f"{config}: {issue}")
                    elif "is not approved" in str(issue):
                        # expected: pools arrive unapproved and are approved again here
                        warnings.append(f"{config}: {issue} (imported pools must be approved "
                                        "on the Text pools tab before this config validates)")
                    else:
                        problems.append(f"{config}: {issue}")

        sample_count = _stage_samples(stage, entries, problems)
        pools = _stage_pools(stage, entries, safety, problems, load_pool, load_pool_spec,
                             PoolError, PoolSpecError)

        # the leak check over every text in the file (never echoing a term)
        texts: list[tuple[str, str]] = [("description", description)]
        texts += [(c, entries[c].decode("utf-8", errors="replace")) for c in configs]
        texts += [(p, entries[p].decode("utf-8", errors="replace"))
                  for p in entries if p.startswith("packs/") or _SEED.match(p)]
        for where, text in texts:
            refs = sorted({hit.ref for hit in safety.find(text)})
            if refs:
                problems.append(f"{where}: matches the safety checks ({', '.join(refs)}). A "
                                "project must hold fictional data only")

        if problems:
            raise BundleError(problems)

        atomic_write_text(stage / "project.yaml", yaml.safe_dump({
            "name": name, "description": description, "ddl": "schema.sql", "configs": configs,
            **({"source_id": wanted} if wanted else {}),
            "created_utc": _utc(), "created_with": __version__,
            "imported": {"by": by, "utc": _utc(), "source_sha256": _sha(data),
                         "exported_with": manifest.get("tool_version"), "pools": pools},
        }, sort_keys=False, allow_unicode=True))
        if (workspace.root / name).exists():                 # created while we were checking
            raise BundleError(f"a project named {name!r} already exists here; choose another "
                              "name", name_taken=True)
        stage.rename(workspace.root / name)
    except BundleError:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    _log(workspace, {"action": "import", "project": name, "by": by, "utc": _utc(),
                     "sha256": _sha(data), "pools_needing_approval": pools})
    return ImportResult(name, workspace.root / name, warnings, pools, sample_count,
                        len(schema.tables), list_count, query_count, effective)


def _stage_lists(stage: Path, entries: dict[str, bytes], safety: SafetySettings,
                 problems: list[str]) -> int:
    """Check every list in an imported file (size, text, line format, leak check), then write it.

    Nothing is written to the workspace proper: these go to the private staging folder.
    """
    from synthgen import lists

    paths = sorted(p for p in entries if p.startswith("lists/"))
    if len(paths) > lists.MAX_PROJECT_LISTS:
        problems.append(f"a project can hold at most {lists.MAX_PROJECT_LISTS} lists")
        return 0
    for path in paths:
        try:
            lists.check_text(lists.decode(entries[path], path), path, safety)
        except lists.ListError as exc:
            problems.append(str(exc))
            continue
        target = stage / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(entries[path])
    return len(paths)


def _stage_queries(stage: Path, entries: dict[str, bytes], safety: SafetySettings,
                   problems: list[str]) -> int:
    """Check every example query in an imported file (size, UTF-8, leak check), then write it to
    the staging folder. A pair that does not fit the schema is kept: it is shown with its problem
    in the app and left out of documentation until it is fixed."""
    from synthgen.docs import examples

    paths = sorted(p for p in entries if p.startswith("queries/"))
    if len(paths) > examples.MAX_EXAMPLES:
        problems.append(f"a project holds at most {examples.MAX_EXAMPLES} example queries")
        return 0
    for path in paths:
        data = entries[path]
        if len(data) > examples.MAX_FILE_BYTES:
            problems.append(f"{path} is over {examples.MAX_FILE_BYTES // 1024} KB")
            continue
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            problems.append(f"{path} is not UTF-8 text")
            continue
        refs = sorted({hit.ref for hit in safety.find(text)})
        if refs:
            problems.append(f"{path}: matches the safety checks ({', '.join(refs)}). A project "
                            "must hold fictional data only")
            continue
        target = stage / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return len(paths)


def _stage_samples(stage: Path, entries: dict[str, bytes], problems: list[str]) -> int:
    paths = sorted(p for p in entries if p.startswith("samples/"))
    if not paths:
        return 0
    manifest_key = f"samples/{SAMPLE_MANIFEST}"
    if manifest_key not in entries:
        problems.append("the samples have no manifest")
        return 0
    try:
        listed = json.loads(entries[manifest_key].decode("utf-8"))["samples"]
        by_file = {e["file"]: e for e in listed}
        if not isinstance(listed, list):
            raise TypeError
    except (UnicodeDecodeError, ValueError, KeyError, TypeError):
        problems.append("the sample manifest is unreadable")
        return 0
    files = [p for p in paths if p != manifest_key]
    if len(files) > MAX_PROJECT_FILES:
        problems.append(f"a project can hold at most {MAX_PROJECT_FILES} sample files")
    if sum(len(entries[p]) for p in files) > MAX_PROJECT_BYTES:
        problems.append(f"a project can hold at most {MAX_PROJECT_BYTES // 1024 // 1024} MB "
                        "of sample files")
    for file in by_file:
        if f"samples/{file}" not in entries:
            problems.append(f"sample file {file!r} is listed in the manifest but not in the file")
    for path in files:
        if path[len("samples/"):] not in by_file:
            problems.append(f"{path} is not listed in the sample manifest")
    if problems:
        return 0
    folder = stage / "samples"
    folder.mkdir(parents=True)
    for path in paths:
        (stage / path).write_bytes(entries[path])
    safety = load_safety()
    try:
        library = load_library(stage)     # type, size, hash, tags, name clashes: as for uploads
    except SampleError as exc:
        problems.append(f"samples: {exc}")
        return 0
    count = 0
    for sample in library.samples.values():
        if sample.source != "project":
            continue
        count += 1
        if sample.type not in ALLOWED_TYPES or content_problem(sample.type, sample.data):
            problems.append(f"sample {sample.name!r} is not a valid {sample.type} file")
        refs = sorted({h.ref for h in safety.find(readable_text(sample.type, sample.data))})
        if refs:
            problems.append(f"sample {sample.name!r}: its text matches the safety checks "
                            f"({', '.join(refs)})")
        try:
            clean_tags(list(sample.tags))
        except SampleError as exc:
            problems.append(f"sample {sample.name!r}: {exc}")
    return count


def _stage_pools(stage: Path, entries: dict[str, bytes], safety: SafetySettings,
                 problems: list[str], load_pool: Any, load_pool_spec: Any,
                 pool_error: type, spec_error: type) -> list[str]:
    """Write the pools, with no approval record, and check each. Returns their names."""
    paths = sorted(p for p in entries if p.startswith("pools/"))
    if not paths:
        return []
    folder = stage / "pools"
    for path in paths:
        (stage / path).parent.mkdir(parents=True, exist_ok=True)
        (stage / path).write_bytes(entries[path])
    names: list[str] = []
    for path in paths:
        if not _POOL_FILE.match(path):
            continue
        try:
            pool = load_pool(stage / path)
        except pool_error as exc:
            problems.append(f"{path}: {exc}")
            continue
        if path != f"pools/{pool.filename}":
            problems.append(f"{path}: the file name does not match the pool's content")
        refs = sorted({hit.ref for item in pool.items for hit in safety.find(item)})
        if refs:
            problems.append(f"pool {pool.name!r}: items match the safety checks "
                            f"({', '.join(refs)})")
        names.append(pool.name)
    for path in paths:
        if _POOL_SPEC.match(path):
            try:
                load_pool_spec(stage / path, safety, root=folder)
            except spec_error as exc:
                problems.append(f"{path}: {exc}")
    return sorted(names)
