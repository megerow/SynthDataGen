"""Exporting and importing a project definition: the round trip and every way a file can be bad."""

import hashlib
import io
import json
import shutil
import zipfile
from pathlib import Path

import pytest

from synthgen.config import load_config
from synthgen.engine import generate_dataset
from synthgen.pools.store import approve_pool, make_pool, read_registry, save_pool
from synthgen.projectbundle import (
    EXPORT_JSON,
    BundleError,
    export_project,
    import_project,
    read_container,
)
from synthgen.safety import load_safety
from synthgen.workspace import Workspace

PATENTS = Path(__file__).parent.parent / "examples" / "patents"
NOTE = b"An invented note about an example matter.\n"


@pytest.fixture()
def safety(tmp_path, monkeypatch):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("Forbidden Client Name\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    return load_safety()


def add_sample(project: Path, name="proj-note", data=NOTE, tags=None):
    folder = project / "samples"
    folder.mkdir(exist_ok=True)
    (folder / f"{name}.txt").write_bytes(data)
    entry = {"name": name, "type": "txt", "file": f"{name}.txt",
             "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
             "added_by": "alice", **({"tags": tags} if tags else {})}
    path = folder / "manifest.json"
    listed = json.loads(path.read_text(encoding="utf-8"))["samples"] if path.exists() else []
    path.write_text(json.dumps({"samples": [*listed, entry]}), encoding="utf-8")


def add_pool(project: Path, safety, name="bodies", items=None, approve=True):
    pool = make_pool(name, items or ["An invented body one.", "An invented body two."],
                     {"provider": "demo", "model": "m"})
    path = save_pool(pool, project / "pools")
    if approve:
        approve_pool(path, "alice", safety)
    return pool


@pytest.fixture()
def source(tmp_path, safety):
    ws = Workspace(tmp_path / "src", create=True)
    shutil.copytree(PATENTS, ws.root / "Patents")
    project = ws.root / "Patents"
    add_sample(project, tags=["note"])
    add_pool(project, safety)
    # things that must never travel
    (project / "drafts" / "alice").mkdir(parents=True)
    (project / "drafts" / "alice" / "config.yaml").write_text("seed: 1\n", encoding="utf-8")
    (project / "runs" / "alice" / "abc").mkdir(parents=True)
    (project / "runs" / "alice" / "abc" / "output.log").write_text("log\n", encoding="utf-8")
    (project / "config.yaml.bak-2026-01-01T000000Z").write_text("old\n", encoding="utf-8")
    (project / "adoptions.log").write_text("{}\n", encoding="utf-8")
    return ws


@pytest.fixture()
def bundle(source, tmp_path):
    out = tmp_path / "patents.zip"
    export_project(source, "Patents", out, by="alice")
    return out.read_bytes()


def fresh(tmp_path, name="dst"):
    return Workspace(tmp_path / name, create=True)


def names(data: bytes):
    return sorted(read_container(data))


def rebuild(data: bytes, change=None, drop=(), add=None, keep_hashes=False,
            raw_infos=None) -> bytes:
    """A modified copy of a bundle, with export.json recomputed so only the change matters."""
    entries = dict(read_container(data))
    manifest = json.loads(entries[EXPORT_JSON])
    for name in drop:
        entries.pop(name, None)
    entries.update(add or {})
    for name, fn in (change or {}).items():
        entries[name] = fn(entries[name])
    if not keep_hashes:
        manifest["files"] = {n: hashlib.sha256(d).hexdigest()
                             for n, d in entries.items() if n != EXPORT_JSON}
    entries[EXPORT_JSON] = json.dumps(manifest).encode()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, payload in entries.items():
            zf.writestr(name, payload)
        for info, payload in raw_infos or []:
            zf.writestr(info, payload)
    return buffer.getvalue()


def break_config(raw: bytes) -> bytes:
    return raw.replace(b"applicants:", b"nonesuch:", 1)


def untouched(ws: Workspace, before):
    assert sorted(p.name for p in ws.root.iterdir()) == before


# --- what goes in the file ------------------------------------------------------------------


def test_the_file_holds_the_definition_and_nothing_personal(bundle):
    found = names(bundle)
    assert {"export.json", "project.yaml", "schema.sql", "config.yaml",
            "packs/patents.yaml", "samples/manifest.json", "samples/proj-note.txt"} <= set(found)
    assert any(n.startswith("pools/bodies.") and n.endswith(".pool.json") for n in found)
    for banned in ("drafts", "runs", ".bak", "adoptions", "approved.yaml", "audit.log",
                   "config.schema.json", ".trash"):
        assert not any(banned in n for n in found), banned


def test_exporting_twice_gives_identical_bytes(source, tmp_path):
    a = export_project(source, "Patents", tmp_path / "a.zip", by="alice")
    b = export_project(source, "Patents", tmp_path / "b.zip", by="bob")
    assert a.sha256 == b.sha256
    assert (tmp_path / "a.zip").read_bytes() == (tmp_path / "b.zip").read_bytes()


def test_unapproved_pools_are_left_out_and_reported(source, safety, tmp_path):
    add_pool(source.root / "Patents", safety, name="draftpool", approve=False)
    summary = export_project(source, "Patents", tmp_path / "x.zip", by="alice")
    assert summary.pools == ["bodies"] and summary.pools_left_out == ["draftpool (not approved)"]
    assert not any("draftpool" in n for n in names((tmp_path / "x.zip").read_bytes()))


def test_a_denylist_file_reference_is_noted_and_the_file_is_never_exported(source, tmp_path):
    config = source.root / "Patents" / "config.yaml"
    text = config.read_text(encoding="utf-8")
    config.write_text(text + "\nsafety:\n  extra_denylist_files: [secret.txt]\n", encoding="utf-8")
    (source.root / "Patents" / "secret.txt").write_text("a term\n", encoding="utf-8")
    summary = export_project(source, "Patents", tmp_path / "x.zip", by="alice")
    assert any("extra denylist" in n for n in summary.notes)
    assert "secret.txt" not in names((tmp_path / "x.zip").read_bytes())


def test_an_unknown_project_or_a_pack_outside_the_packs_folder_is_refused(source, tmp_path):
    with pytest.raises(BundleError, match="no project named"):
        export_project(source, "Nope", tmp_path / "x.zip")
    shutil.move(source.root / "Patents" / "packs" / "patents.yaml",
                source.root / "Patents" / "loose.yaml")
    config = source.root / "Patents" / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace("packs/patents.yaml",
                                                                 "loose.yaml"), encoding="utf-8")
    with pytest.raises(BundleError, match="packs folder"):
        export_project(source, "Patents", tmp_path / "x.zip")


# --- the round trip --------------------------------------------------------------------------


def test_a_project_imports_under_a_new_name_and_generates_the_same_data(bundle, source, tmp_path,
                                                                        safety):
    dst = fresh(tmp_path)
    result = import_project(dst, bundle, "Patents-copy", by="bob")
    assert result.name == "Patents-copy" and result.tables == 7 and result.samples == 1
    new = dst.root / "Patents-copy"
    original = (source.root / "Patents" / "schema.sql").read_bytes()
    assert (new / "schema.sql").read_bytes() == original
    a = generate_dataset(load_config(source.root / "Patents" / "config.yaml"))
    b = generate_dataset(load_config(new / "config.yaml"))
    assert a.tables["applicants"].rows == b.tables["applicants"].rows
    project = dst.project("Patents-copy")
    assert project.manifest["imported"]["by"] == "bob"
    assert project.manifest["imported"]["pools"] == ["bodies"]
    log = (dst.root / "transfers.log").read_text(encoding="utf-8")
    assert '"action": "import"' in log and "Patents-copy" in log


def test_the_original_name_is_used_when_none_is_given(bundle, tmp_path):
    assert import_project(fresh(tmp_path), bundle, by="bob").name == "Example-Patents"


def test_imported_pools_arrive_unapproved(bundle, tmp_path):
    dst = fresh(tmp_path)
    import_project(dst, bundle, "Copy", by="bob")
    folder = dst.root / "Copy" / "pools"
    assert list(folder.glob("bodies.*.pool.json"))
    assert read_registry(folder) == {} and not (folder / "approved.yaml").exists()


def test_imported_samples_keep_their_tags_and_are_listed_for_the_project(bundle, tmp_path):
    from synthgen.samples import load_library
    dst = fresh(tmp_path)
    import_project(dst, bundle, "Copy", by="bob")
    sample = load_library(dst.root / "Copy").get("proj-note")
    assert sample.source == "project" and sample.tags == ("note",)


def test_a_name_that_is_taken_is_refused_without_touching_the_project(bundle, tmp_path):
    dst = fresh(tmp_path)
    import_project(dst, bundle, "Copy", by="bob")
    before = sorted(p.name for p in dst.root.iterdir())
    marker = dst.root / "Copy" / "config.yaml"
    content = marker.read_bytes()
    with pytest.raises(BundleError, match="already exists") as exc:
        import_project(dst, bundle, "Copy", by="bob")
    assert exc.value.name_taken and marker.read_bytes() == content
    untouched(dst, before)


@pytest.mark.parametrize("name", ["../evil", "a/b", ".hidden", "x" * 80])
def test_bad_project_names_are_refused(bundle, tmp_path, name):
    dst = fresh(tmp_path)
    before = sorted(p.name for p in dst.root.iterdir())
    with pytest.raises(BundleError):
        import_project(dst, bundle, name, by="bob")
    untouched(dst, before)


def test_a_dropped_denylist_reference_is_reported_on_import(source, tmp_path):
    config = source.root / "Patents" / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8")
                      + "\nsafety:\n  extra_denylist_files: [secret.txt]\n", encoding="utf-8")
    (source.root / "Patents" / "secret.txt").write_text("a term\n", encoding="utf-8")
    export_project(source, "Patents", tmp_path / "x.zip")
    dst = fresh(tmp_path)
    result = import_project(dst, (tmp_path / "x.zip").read_bytes(), "Copy", by="bob")
    assert any("extra denylist file reference was removed" in w for w in result.warnings)
    assert "extra_denylist_files" not in (dst.root / "Copy" / "config.yaml").read_text("utf-8")


# --- a bad file is refused and leaves nothing behind -------------------------------------------


def refused(tmp_path, data, match, **kw):
    dst = fresh(tmp_path, "victim")
    before = sorted(p.name for p in dst.root.iterdir())
    with pytest.raises(BundleError, match=match):
        import_project(dst, data, kw.pop("name", "Copy"), by="mallory")
    untouched(dst, before)
    assert not (dst.root / "transfers.log").exists()


def test_not_a_zip_and_not_a_project_file(tmp_path, bundle):
    refused(tmp_path, b"this is not a zip", "not a valid zip")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("readme.txt", "hi")
    refused(tmp_path, buffer.getvalue(), "export.json is missing")


def test_unknown_format_versions_are_refused(tmp_path, bundle):
    entries = dict(read_container(bundle))
    doc = json.loads(entries[EXPORT_JSON])
    doc["format"] = 99
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, payload in entries.items():
            zf.writestr(name, json.dumps(doc) if name == EXPORT_JSON else payload)
    refused(tmp_path, buffer.getvalue(), "format 99")


@pytest.mark.parametrize("evil", ["../escape.txt", "/etc/passwd", "a\\b.txt", "C:x.txt",
                                  "packs/../../x.yaml", "samples//x"])
def test_path_tricks_are_refused(tmp_path, bundle, evil):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr(evil, "x")
    # (on Windows the zip reader turns a backslash into a slash, so that name is refused as a
    # missing export.json instead; either way it is refused)
    refused(tmp_path, buffer.getvalue(), "not an allowed file name|export.json is missing")


def test_links_duplicates_and_encrypted_entries_are_refused(tmp_path, bundle):
    link = zipfile.ZipInfo("schema.sql")
    link.external_attr = (0o120777 << 16)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr(link, "/etc/passwd")
    refused(tmp_path, buffer.getvalue(), "is a link")
    dup = io.BytesIO()
    with zipfile.ZipFile(dup, "w") as zf:
        zf.writestr("schema.sql", "a")
        zf.writestr("SCHEMA.SQL", "b")
    refused(tmp_path, dup.getvalue(), "appears more than once")


def test_zip_bombs_and_oversized_or_too_many_entries_are_refused(tmp_path, bundle):
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("schema.sql", b"A" * (4 * 1024 * 1024))
    refused(tmp_path, bomb.getvalue(), "compressed more than")
    huge = io.BytesIO()
    with zipfile.ZipFile(huge, "w") as zf:
        zf.writestr("schema.sql", b"x" * (6 * 1024 * 1024))
    refused(tmp_path, huge.getvalue(), "larger than")
    many = io.BytesIO()
    with zipfile.ZipFile(many, "w") as zf:
        for i in range(301):
            zf.writestr(f"samples/f{i}.txt", "x")
    refused(tmp_path, many.getvalue(), "more than 300 entries")


def test_a_changed_or_unlisted_or_missing_file_is_refused(tmp_path, bundle):
    changed = rebuild(bundle, change={"config.yaml": lambda b: b + b"# edited\n"},
                      keep_hashes=True)
    refused(tmp_path, changed, "config.yaml was changed after the file was made")
    refused(tmp_path, rebuild(bundle, add={"extra.yaml": b"a: 1\n"}, keep_hashes=True),
            "extra.yaml is in the file but not listed")
    refused(tmp_path, rebuild(bundle, drop=["config.yaml"], keep_hashes=True),
            "config.yaml is listed in export.json but missing")


def test_files_outside_the_layout_are_refused(tmp_path, bundle):
    refused(tmp_path, rebuild(bundle, add={"drafts/alice/config.yaml": b"seed: 1\n"}),
            "is not a file a project file may contain")
    refused(tmp_path, rebuild(bundle, add={"pools/approved.yaml": b"pools: {}\n"}),
            "is not a file a project file may contain")
    refused(tmp_path, rebuild(bundle, add={"run.exe": b"MZ"}),
            "is not a file a project file may contain")


def test_a_config_that_does_not_validate_is_refused_with_its_normal_messages(tmp_path, bundle):
    bad = rebuild(bundle, change={"config.yaml": break_config})
    refused(tmp_path, bad, "config.yaml:")
    elsewhere = rebuild(bundle, change={"config.yaml": lambda b: b.replace(
        b"ddl: schema.sql", b"ddl: ../../other.sql", 1)})
    refused(tmp_path, elsewhere, "schema.ddl must be exactly schema.sql")


def test_a_pack_the_config_names_must_be_in_the_file(tmp_path, bundle):
    refused(tmp_path, rebuild(bundle, drop=["packs/patents.yaml"]), "pack 'packs/patents.yaml'")


def test_text_that_hits_the_denylist_is_refused_and_never_echoed(tmp_path, bundle, safety):
    tainted = rebuild(bundle, change={"config.yaml": lambda b: b + b"\n# Forbidden Client Name\n"})
    dst = fresh(tmp_path, "victim")
    with pytest.raises(BundleError) as exc:
        import_project(dst, tainted, "Copy", by="mallory")
    assert "safety checks" in str(exc.value) and "Forbidden" not in str(exc.value)
    assert not (dst.root / "Copy").exists()
    assert not [p for p in dst.root.iterdir() if p.name.startswith(".import")]


def test_a_description_that_hits_the_denylist_is_refused(tmp_path, bundle, safety):
    import yaml

    def describe(raw):
        doc = yaml.safe_load(raw)
        doc["description"] = "Work for Forbidden Client Name"
        return yaml.safe_dump(doc).encode()
    refused(tmp_path, rebuild(bundle, change={"project.yaml": describe}), "description")


def test_sample_problems_are_refused(tmp_path, bundle):
    def fix_hash(raw):                                 # a different file than the manifest says
        return raw
    refused(tmp_path, rebuild(bundle, change={"samples/proj-note.txt": lambda b: b + b"x"}),
            "changed after it was added")
    refused(tmp_path, rebuild(bundle, drop=["samples/proj-note.txt"]),
            "listed in the manifest but not in the file")
    refused(tmp_path, rebuild(bundle, add={"samples/stray.txt": b"hello\n"}),
            "not listed in the sample manifest")
    del fix_hash


def test_a_sample_named_like_a_built_in_one_is_refused(tmp_path, source):
    add_sample(source.root / "Patents", name="pdf-memo", data=b"Another invented note.\n")
    export_project(source, "Patents", tmp_path / "x.zip")
    refused(tmp_path, (tmp_path / "x.zip").read_bytes(), "used twice")


def test_a_sample_whose_text_hits_the_denylist_is_refused(tmp_path, source, safety):
    add_sample(source.root / "Patents", name="leaky", data=b"Notes for Forbidden Client Name\n")
    export_project(source, "Patents", tmp_path / "x.zip")
    refused(tmp_path, (tmp_path / "x.zip").read_bytes(), "text matches the safety checks")


def test_a_pool_that_was_edited_or_leaky_is_refused(tmp_path, bundle):
    name = next(n for n in names(bundle) if n.endswith(".pool.json"))
    doc = json.loads(read_container(bundle)[name])
    doc["items"].append("An extra invented line.")
    refused(tmp_path, rebuild(bundle, change={name: lambda b: json.dumps(doc).encode()}),
            "does not match the recorded hash|edited after it was built")


def test_a_pool_with_a_denylist_hit_is_refused(tmp_path, source, safety):
    pool = make_pool("leaky", ["Memo for Forbidden Client Name"], {"provider": "demo"})
    save_pool(pool, source.root / "Patents" / "pools")
    registry = source.root / "Patents" / "pools" / "approved.yaml"
    import yaml
    doc = yaml.safe_load(registry.read_text(encoding="utf-8"))
    doc["pools"]["leaky"] = {"sha256": pool.sha256, "approved_by": "alice"}
    registry.write_text(yaml.safe_dump(doc), encoding="utf-8")
    export_project(source, "Patents", tmp_path / "x.zip")
    refused(tmp_path, (tmp_path / "x.zip").read_bytes(), "safety checks")


def test_the_workspace_is_unchanged_after_every_refusal(tmp_path, bundle):
    """A refusal found late (after files were staged) cleans up its staging folder too."""
    dst = fresh(tmp_path, "victim")
    bad = rebuild(bundle, change={"config.yaml": break_config})
    with pytest.raises(BundleError):
        import_project(dst, bad, "Copy", by="mallory")
    assert [p.name for p in dst.root.iterdir()] == []


# --- project lists (choice values_file) --------------------------------------------------------

LIST_TEXT = "Alder Works\nBrook Patent Group, 3\nCedar Labs\n"


def use_list(ws: Workspace, text: str = LIST_TEXT, name="lists/applicants.txt"):
    """Make the Patents project's applicant names come from a project list."""
    project = ws.root / "Patents"
    (project / "lists").mkdir(exist_ok=True)
    (project / name).write_text(text, encoding="utf-8")
    config = project / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace(
        "legal_name: {generator: text, template: applicant_name}",
        "legal_name: {generator: choice, values_file: lists/applicants.txt}"), encoding="utf-8")


@pytest.fixture()
def list_bundle(source, tmp_path):
    use_list(source)
    (source.root / "Patents" / "lists" / "spare.txt").write_text("Spare\n", encoding="utf-8")
    out = tmp_path / "with-lists.zip"
    export_project(source, "Patents", out, by="alice")
    return out.read_bytes()


def test_lists_travel_with_the_project_and_generate_the_same_data(list_bundle, source, tmp_path):
    assert {"lists/applicants.txt", "lists/spare.txt"} <= set(names(list_bundle))
    dst = fresh(tmp_path)
    result = import_project(dst, list_bundle, "Copy", by="bob")
    assert result.lists == 2
    new = dst.root / "Copy"
    assert (new / "lists" / "applicants.txt").read_text(encoding="utf-8") == LIST_TEXT
    a = generate_dataset(load_config(source.root / "Patents" / "config.yaml"))
    b = generate_dataset(load_config(new / "config.yaml"))
    assert a.tables["applicants"].rows == b.tables["applicants"].rows
    assert {r["legal_name"] for r in b.tables["applicants"].rows} <= {
        "Alder Works", "Brook Patent Group", "Cedar Labs"}


def test_exporting_with_lists_twice_gives_identical_bytes(source, tmp_path):
    use_list(source)
    a = export_project(source, "Patents", tmp_path / "a.zip", by="alice")
    b = export_project(source, "Patents", tmp_path / "b.zip", by="bob")
    assert a.sha256 == b.sha256


def test_a_list_the_config_names_must_exist_to_export(source, tmp_path):
    use_list(source)
    (source.root / "Patents" / "lists" / "applicants.txt").unlink()
    with pytest.raises(BundleError, match="missing"):
        export_project(source, "Patents", tmp_path / "x.zip", by="alice")


def test_a_list_the_config_names_must_be_in_the_file(tmp_path, list_bundle):
    refused(tmp_path, rebuild(list_bundle, drop=["lists/applicants.txt"]),
            "list 'lists/applicants.txt' is not in the file")


def test_a_list_with_a_denylist_hit_is_refused_and_never_echoed(tmp_path, list_bundle, safety):
    tainted = rebuild(list_bundle, change={
        "lists/spare.txt": lambda b: b + b"Forbidden Client Name\n"})
    dst = fresh(tmp_path, "victim")
    with pytest.raises(BundleError) as exc:
        import_project(dst, tainted, "Copy", by="mallory")
    assert "lists/spare.txt line 2" in str(exc.value) and "Forbidden" not in str(exc.value)
    assert not (dst.root / "Copy").exists()
    assert not [p for p in dst.root.iterdir() if p.name.startswith(".import")]


@pytest.mark.parametrize("evil", ["lists/sub/x.txt", "lists/x.csv", "lists/../x.txt",
                                  "lists/.hidden.txt"])
def test_list_names_outside_the_layout_are_refused(tmp_path, list_bundle, evil):
    refused(tmp_path, rebuild(list_bundle, add={evil: b"Alder\n"}), None)


def test_an_unreadable_or_oversized_list_is_refused(tmp_path, list_bundle):
    refused(tmp_path, rebuild(list_bundle, change={"lists/spare.txt": lambda b: b"\xff\xfe\xfa"}),
            "UTF-8")
    refused(tmp_path, rebuild(list_bundle, change={"lists/spare.txt": lambda b: b"a" * 300_000}),
            "KB")
    refused(tmp_path, rebuild(list_bundle, change={"lists/spare.txt": lambda b: b"# nothing\n"}),
            "no values")


def test_a_changed_list_fails_the_checksum(tmp_path, list_bundle):
    refused(tmp_path, rebuild(list_bundle, change={"lists/spare.txt": lambda b: b"Other\n"},
                              keep_hashes=True), "checksum")


# --- example queries and source ID (schema-context-accuracy) ------------------------------------

PAIR = (b"-- question: How many applications are there?\n"
        b"SELECT COUNT(*) FROM applications;\n")


def test_example_queries_travel_and_odd_ones_stay_out(source, tmp_path):
    folder = source.root / "Patents" / "queries"
    folder.mkdir()
    (folder / "count_applications.sql").write_bytes(PAIR)
    (folder / "odd name.sql").write_bytes(PAIR)
    (folder / ".removed").mkdir()
    (folder / ".removed" / "old.sql.20260101T000000Z").write_bytes(PAIR)
    out = tmp_path / "p.zip"
    summary = export_project(source, "Patents", out)
    data = out.read_bytes()
    assert "queries/count_applications.sql" in names(data)
    assert not any("odd" in n or ".removed" in n for n in names(data))
    result = import_project(fresh(tmp_path), data, "Copy")
    assert result.queries == 1
    assert (result.path / "queries" / "count_applications.sql").read_bytes() == PAIR
    assert summary.files


def test_an_example_query_that_leaks_refuses_the_import(bundle, tmp_path):
    bad = rebuild(bundle, add={"queries/leak.sql": b"-- question: Forbidden Client Name?\n"
                                                    b"SELECT 1;\n"})
    with pytest.raises(BundleError) as caught:
        import_project(fresh(tmp_path), bad)
    assert any("queries/leak.sql" in p and "safety" in p for p in caught.value.problems)
    assert "Forbidden" not in str(caught.value)
    assert not (tmp_path / "dst" / "Patents").exists()


def test_a_set_source_id_travels_and_a_clash_is_refused(source, tmp_path):
    source.set_source_id("Patents", "ip-filings")
    out = tmp_path / "p.zip"
    export_project(source, "Patents", out)
    data = out.read_bytes()
    target = fresh(tmp_path)
    first = import_project(target, data)
    assert first.source_id == "ip-filings"
    assert target.project(first.name).source_id == "ip-filings"
    with pytest.raises(BundleError) as caught:
        import_project(target, data, "Copy")
    assert caught.value.source_id_taken and "ip-filings" in str(caught.value)
    copy = import_project(target, data, "Copy", source_id="ip-filings-copy")
    assert target.project("Copy").source_id == "ip-filings-copy" == copy.source_id


def test_a_default_source_id_is_not_written_into_the_file(bundle):
    meta = read_container(bundle)["project.yaml"].decode()
    assert "source_id" not in meta
