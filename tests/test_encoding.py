from pathlib import Path

import pytest

from synthgen.cli import main
from synthgen.fsutil import decode_text, read_script
from synthgen.schema import parse_ddl_file
from synthgen.workspace import Workspace

SSMS = Path(__file__).parent.parent / "examples" / "ssms_style" / "schema.sql"
TEXT = SSMS.read_text(encoding="utf-8")


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be", "utf-8-sig", "utf-8"])
def test_scripts_in_common_encodings_read_identically(tmp_path, encoding):
    path = tmp_path / "s.sql"
    data = TEXT.replace("\n", "\r\n").encode(encoding)
    if encoding in {"utf-16-le", "utf-16-be"}:  # SSMS writes a byte-order mark
        data = (b"\xff\xfe" if encoding == "utf-16-le" else b"\xfe\xff") + data
    path.write_bytes(data)
    assert read_script(path) == TEXT


def test_the_parser_reads_an_ssms_utf16_script(tmp_path):
    path = tmp_path / "s.sql"
    path.write_bytes(TEXT.encode("utf-16"))
    assert list(parse_ddl_file(path).tables) == ["Accounts", "Entries"]


def test_old_windows_scripts_fall_back_to_cp1252_without_failing():
    assert decode_text("-- caf\xe9".encode("cp1252")) == "-- caf\xe9"
    assert decode_text(b"\x81\x8d\x8f") != ""  # undefined cp1252 bytes still decode


def test_line_endings_are_normalized(tmp_path):
    path = tmp_path / "s.sql"
    path.write_bytes(b"a\r\nb\rc\nd")
    assert read_script(path) == "a\nb\nc\nd"


def test_the_workspace_stores_ddl_as_utf8(tmp_path):
    source = tmp_path / "in.sql"
    source.write_bytes(TEXT.encode("utf-16"))
    project = Workspace(tmp_path / "w", create=True).create_project("Acct", source)
    stored = project.ddl_path.read_bytes()
    assert stored.decode("utf-8") == TEXT and not stored.startswith(b"\xff\xfe")


def test_cli_commands_accept_a_utf16_script(tmp_path, capsys):
    path = tmp_path / "s.sql"
    path.write_bytes(TEXT.encode("utf-16"))
    assert main(["check-schema", str(path)]) == 0
    assert "2 table(s)" in capsys.readouterr().out
    assert main(["init", "--ddl", str(path)]) == 0
    assert main(["validate", str(tmp_path / "config.yaml")]) == 0
