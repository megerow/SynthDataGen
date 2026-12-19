"""scripts/dump_binary_columns.py: loaded binary values become openable files (fake server)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from synthgen.samples import load_library

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "dump_binary_columns.py"


@pytest.fixture()
def dump():
    spec = importlib.util.spec_from_file_location("dump_binary_columns", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeCursor:
    def __init__(self, columns, rows):
        self.columns, self.rows, self.last = columns, rows, ""

    def execute(self, sql, *params):
        self.last = sql

    def fetchall(self):
        return self.columns if "INFORMATION_SCHEMA" in self.last else self.rows


class FakeConn:
    def __init__(self, columns, rows):
        self.cur = FakeCursor(columns, rows)

    def cursor(self):
        return self.cur

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _pdf() -> bytes:
    return load_library(None).of_type("pdf")[0].data


def test_a_name_without_extension_gets_the_type_its_bytes_show(dump):
    data = _pdf()
    assert dump._file_name(1, "ProcessedBinary", "Acme Holdings", data) == \
        "1_ProcessedBinary_Acme Holdings.pdf"
    assert dump._file_name(2, "OriginalBinary", "scan.pdf", data) == "2_OriginalBinary_scan.pdf"
    # the wrong extension is replaced rather than kept
    assert dump._file_name(3, "OriginalBinary", "scan.docx", data) == "3_OriginalBinary_scan.pdf"
    assert dump._file_name(4, "OriginalBinary", None, b"\x00\x01") == "4_OriginalBinary"


def test_unsafe_characters_in_a_name_never_make_a_path(dump):
    assert "/" not in dump._file_name(1, "X", "../../evil:name?.pdf", _pdf())


def test_dump_writes_files_and_skips_null(dump, monkeypatch, tmp_path, capsys):
    data = _pdf()
    conn = FakeConn([("OriginalName", "nvarchar"), ("OriginalBinary", "varbinary"),
                     ("Ignore", "bit")], [("a.pdf", data), ("b", None), ("Corvan", data)])
    monkeypatch.setattr(dump, "open_connection", lambda *a, **k: conn)
    monkeypatch.setattr(dump, "load_safety", lambda: None)
    monkeypatch.setattr(dump, "make_credential", lambda *a, **k: None)
    out = tmp_path / "out"
    assert dump.main(["--sqlserver", "example.test", "--database", "d", "--table", "Attachment",
                      "--out", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == [
        "1_OriginalBinary_a.pdf", "3_OriginalBinary_Corvan.pdf"]
    assert "NULL" in capsys.readouterr().out


def test_bad_names_are_refused(dump):
    with pytest.raises(SystemExit):
        dump.main(["--sqlserver", "example.test", "--database", "d",
                   "--table", "x]; DROP TABLE y;--"])
