"""Small file helpers shared by the workspace and pool code."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def atomic_write_text(path: Path, text: str) -> None:
    """Write via a temporary file and rename, so readers on a shared drive never see half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def decode_text(data: bytes) -> str:
    """Decode a script saved as UTF-8, UTF-8 with BOM, or UTF-16 (SSMS's default for scripts).

    Falls back to Windows-1252, which accepts any byte, so an old script never fails to open."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def read_script(path: Path) -> str:
    """Read a DDL/SQL script, whatever encoding it was saved in. Line endings are normalized."""
    return decode_text(Path(path).read_bytes()).replace("\r\n", "\n").replace("\r", "\n")
