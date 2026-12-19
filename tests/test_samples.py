"""The sample-file library: built-in samples, content checks, tamper detection."""

import hashlib
import importlib.util
import io
import json
import zipfile
from pathlib import Path

import pytest

from synthgen.safety import load_safety
from synthgen.samples import (
    ALLOWED_TYPES,
    BUILTIN_DIR,
    MAX_SAMPLE_BYTES,
    SampleError,
    content_problem,
    describe_bytes,
    load_library,
    readable_text,
    sniff_type,
)

REPO = Path(__file__).parent.parent


def write_library(folder, entries):
    folder.mkdir(parents=True, exist_ok=True)
    listed = []
    for name, kind, data, *tags in entries:
        (folder / f"{name}.{kind}").write_bytes(data)
        listed.append({"name": name, "type": kind, "file": f"{name}.{kind}",
                       "sha256": hashlib.sha256(data).hexdigest(),
                       **({"tags": tags[0]} if tags else {})})
    (folder / "manifest.json").write_text(json.dumps({"samples": listed}), encoding="utf-8")


# --- the built-in samples -------------------------------------------------------------


def test_the_builtin_samples_load_and_cover_the_expected_types():
    library = load_library(None)
    assert {"pdf", "docx", "xlsx", "txt", "csv", "rtf", "eml", "png", "bmp"} <= set(library.types())
    assert all(s.source == "built-in" and 0 < s.size <= 10_000 for s in library.samples.values())
    assert library.get("pdf-memo").type == "pdf" and library.get("nope") is None


def test_every_builtin_sample_is_really_its_type_and_sniffs_back_to_it():
    for sample in load_library(None).samples.values():
        assert content_problem(sample.type, sample.data) is None, sample.name
        assert sniff_type(sample.data) in {sample.type, None} and \
            (sniff_type(sample.data) == sample.type or sample.type in {"txt", "csv", "eml"})


def test_builtin_samples_are_rebuilt_byte_for_byte_by_the_script(tmp_path, monkeypatch):
    script = REPO / "scripts" / "build_samples.py"
    spec = importlib.util.spec_from_file_location("build_samples", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    committed = {e["name"]: e["sha256"] for e in
                 json.loads((BUILTIN_DIR / "manifest.json").read_text("utf-8"))["samples"]}
    rebuilt = {name: hashlib.sha256(data).hexdigest() for name, _, data in module.samples()}
    assert rebuilt == committed


def test_builtin_text_is_fictional_and_passes_the_leak_check():
    safety = load_safety()
    for sample in load_library(None).samples.values():
        text = readable_text(sample.type, sample.data)
        assert not safety.find(text), f"{sample.name} matches the safety checks"


# --- content checks and descriptions --------------------------------------------------


@pytest.mark.parametrize(("kind", "data"), [
    ("pdf", b"not a pdf"), ("pdf", b"%PDF-1.4 no end"), ("docx", b"PK\x03\x04junk"),
    ("xlsx", b"hello"), ("png", b"\x89PNG"), ("txt", b"\x00\x01binary\x00"),
    ("eml", b"just text"), ("rtf", b"plain"), ("pdf", b""),
])
def test_content_that_is_not_really_the_type_is_refused(kind, data):
    assert content_problem(kind, data)


def test_an_unknown_type_is_refused():
    assert "not supported" in content_problem("exe", b"MZ...")
    assert "exe" not in ALLOWED_TYPES


def test_a_zip_is_not_accepted_as_a_word_document_without_its_main_part():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("readme.txt", "x")
    assert content_problem("docx", buffer.getvalue())
    assert content_problem("xlsx", buffer.getvalue())


def test_describe_bytes_names_the_type_and_size():
    sample = load_library(None).get("pdf-memo")
    assert describe_bytes(sample.data) == f"<pdf, {sample.size:,} bytes>"
    assert describe_bytes(b"\x01\x02\x03") == "<binary, 3 bytes>"
    assert describe_bytes(b"An invented note.\n") == "<text, 18 bytes>"


# --- adding libraries and tamper detection --------------------------------------------


def test_a_workspace_library_adds_samples_next_to_the_builtin_ones(tmp_path):
    workspace = tmp_path / "ws"
    write_library(workspace / "samples", [("my-note", "txt", b"An invented note.\n")])
    project = workspace / "Billing"
    project.mkdir()
    library = load_library(project)
    assert library.get("my-note").source == "workspace" and library.get("pdf-memo")


def test_a_project_library_is_found_too(tmp_path):
    project = tmp_path / "ws" / "Billing"
    write_library(project / "samples", [("proj-note", "txt", b"Another invented note.\n")])
    assert load_library(project).get("proj-note").source == "project"


def test_a_changed_file_is_refused(tmp_path):
    project = tmp_path / "ws" / "P"
    write_library(project / "samples", [("note", "txt", b"original\n")])
    (project / "samples" / "note.txt").write_bytes(b"edited after it was added\n")
    with pytest.raises(SampleError, match="changed after it was added"):
        load_library(project)


def test_a_name_used_twice_and_an_oversize_file_are_refused(tmp_path):
    project = tmp_path / "ws" / "P"
    write_library(project / "samples", [("pdf-memo", "txt", b"clash\n")])
    with pytest.raises(SampleError, match="used twice"):
        load_library(project)
    big = tmp_path / "ws2" / "P"
    write_library(big / "samples", [("huge", "txt", b"a" * (MAX_SAMPLE_BYTES + 1))])
    with pytest.raises(SampleError, match="larger than"):
        load_library(big)


def test_a_manifest_naming_a_file_outside_the_folder_is_refused(tmp_path):
    project = tmp_path / "ws" / "P"
    folder = project / "samples"
    folder.mkdir(parents=True)
    (tmp_path / "outside.txt").write_text("x", encoding="utf-8")
    (folder / "manifest.json").write_text(json.dumps({"samples": [
        {"name": "sneaky", "type": "txt", "file": "../../../outside.txt", "sha256": "0"}]}),
        encoding="utf-8")
    with pytest.raises(SampleError, match="missing"):
        load_library(project)


# --- tags ---------------------------------------------------------------------------------


def test_builtin_samples_carry_tags_and_their_source_is_a_tag_too():
    library = load_library(None)
    memo = library.get("pdf-memo")
    assert "memo" in memo.tags and memo.all_tags >= {"memo", "built-in"}
    assert {"memo", "notice", "built-in"} <= set(library.tags())


def test_project_and_shared_sources_become_tags(tmp_path):
    workspace = tmp_path / "ws"
    write_library(workspace / "samples", [("shared-note", "txt", b"Invented one.\n", ["note"])])
    project = workspace / "Billing"
    write_library(project / "samples", [("proj-note", "txt", b"Invented two.\n")])
    library = load_library(project)
    assert library.get("shared-note").all_tags == {"note", "shared"}
    assert library.get("proj-note").all_tags == {"project"}


@pytest.mark.parametrize("tags", [["Memo"], ["9lives"], ["a" * 25], ["project"],
                                  [f"t{i}" for i in range(9)], "memo", [1]])
def test_bad_tags_in_a_manifest_are_refused(tmp_path, tags):
    project = tmp_path / "ws" / "Billing"
    write_library(project / "samples", [("proj-note", "txt", b"Invented.\n", tags)])
    with pytest.raises(SampleError):
        load_library(project)


def test_select_narrows_by_tag_and_reports_unknown_tags_and_empty_results(tmp_path):
    from synthgen.samples import select
    library = load_library(None)
    assert {s.type for s in select(library, tags=["memo"])} == {"pdf", "docx", "txt", "rtf"}
    assert {s.type for s in select(library, types=["pdf", "xlsx"], tags=["memo"])} == {"pdf"}
    with pytest.raises(SampleError, match="no sample has the tag nope"):
        select(library, tags=["nope"])
    with pytest.raises(SampleError, match="together"):
        select(library, types=["png"], tags=["memo"])
    with pytest.raises(SampleError, match="no sample has the tag project"):
        select(library, tags=["project"])      # no project samples here
