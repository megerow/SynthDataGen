"""The browser check script's own logic (it needs no browser here)."""

import importlib.util
import struct
import zlib
from pathlib import Path

import pytest

from synthgen.erd import make_erd
from synthgen.schema import parse_ddl
from synthgen.schema.declared import apply_declared_fks

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_erd_render.py"


@pytest.fixture(scope="module")
def check():
    """The browser check script, loaded as a module."""
    spec = importlib.util.spec_from_file_location("check_erd_render", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_sample_project_really_has_the_number_of_links_the_check_expects(check):
    schema = parse_ddl(check.DDL)
    assert [p for p in apply_declared_fks(schema, check.DECLARED) if p.severity == "error"] == []
    assert make_erd(schema).links == check.EXPECTED_LINES


def test_a_clean_report_passes(check):
    report = {"lines": "3", "painted": "3", "text": "4 tables, 3 links"}
    assert check.check_report(report) == []


@pytest.mark.parametrize("report, words", [
    ({"error": "the browser did not start"}, "did not start"),
    ({"text": "The diagram viewer did not start."}, "did not start"),
    ({"text": "The diagram could not be drawn: x"}, "could not be drawn"),
    ({"text": "still loading"}, "never reported"),
    ({"lines": "3", "painted": "0", "text": ""}, "0 of 3"),
    ({"lines": "2", "painted": "2", "text": ""}, "expected 3"),
])
def test_each_failure_is_named(check, report, words):
    problems = check.check_report(report)
    assert problems and words in problems[0]


def png(width, height, extra=4000):
    """Bytes of a PNG of the given size with a body that makes it look non-empty."""
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", b"x" * extra)
            + chunk(b"IEND", b""))


def write_exports(folder, svg_size="800", png_data=None, mmd="erDiagram\n"):
    """Write the three files the download buttons would save, with the given faults."""
    (folder / "Sample-erd.mmd").write_text(mmd, encoding="utf-8")
    (folder / "Sample-erd.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_size}" height="600"/>',
        encoding="utf-8")
    (folder / "Sample-erd.png").write_bytes(png_data or png(1600, 1200))


def test_good_downloads_pass(check, tmp_path):
    write_exports(tmp_path)
    assert check.check_downloads(tmp_path) == []


def test_a_missing_download_is_reported(check, tmp_path):
    assert len(check.check_downloads(tmp_path)) == 3


@pytest.mark.parametrize("kwargs, words", [
    ({"mmd": "graph TD"}, "erDiagram"),
    ({"svg_size": "100%"}, "pixel size"),
    ({"png_data": png(40, 30)}, "thumbnail"),
    ({"png_data": b"not a png"}, "not a PNG"),
])
def test_a_bad_download_is_named(check, tmp_path, kwargs, words):
    write_exports(tmp_path, **kwargs)
    problems = check.check_downloads(tmp_path)
    assert problems and any(words in p for p in problems)
