"""Sample files for binary (VARBINARY) columns.

A binary column can hold the bytes of a small *fictional* sample file (a PDF, a Word document, a
spreadsheet...). The tool ships a set of built-in samples; a shared library folder next to the
projects (``<workspace>/samples``) and a project's own ``samples`` folder can add more. Every
sample is listed in a ``manifest.json`` with its SHA-256, so a changed file is refused.

Samples are data, so they must be fictional. The built-in ones are generated from invented text
(see ``scripts/build_samples.py``); files added to a library are checked when they are added
(size, type, content, and the leak check on any text that can be read from them).
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_SAMPLE_BYTES = 5 * 1024 * 1024
MAX_PROJECT_FILES = 50                 # sample files one project may hold
MAX_PROJECT_BYTES = 50 * 1024 * 1024
MANIFEST = "manifest.json"
BUILTIN_DIR = Path(__file__).parent / "builtin"
ALLOWED_TYPES = ("pdf", "docx", "xlsx", "txt", "csv", "rtf", "eml", "png", "jpg", "gif", "bmp")
_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
_TAG = re.compile(r"^[a-z][a-z0-9-]{0,23}$")
MAX_TAGS = 8
# where a sample lives is also a tag, so a column can say tags: [project]
SOURCE_TAGS = {"built-in": "built-in", "workspace": "shared", "project": "project"}


class SampleError(ValueError):
    """A sample file or library is invalid."""


@dataclass(frozen=True)
class Sample:
    name: str
    type: str
    data: bytes
    source: str            # "built-in", "workspace" or "project"
    tags: tuple[str, ...] = ()

    @property
    def size(self) -> int:
        return len(self.data)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()

    @property
    def all_tags(self) -> frozenset[str]:
        """The tags set on the sample plus the one that says where it lives."""
        return frozenset(self.tags) | {SOURCE_TAGS.get(self.source, self.source)}


class SampleLibrary:
    def __init__(self, samples: dict[str, Sample]):
        self.samples = samples

    def types(self) -> list[str]:
        return sorted({s.type for s in self.samples.values()})

    def tags(self) -> list[str]:
        """Every tag any sample has, including the where-it-lives tags."""
        return sorted({t for s in self.samples.values() for t in s.all_tags})

    def of_type(self, kind: str) -> list[Sample]:
        return sorted((s for s in self.samples.values() if s.type == kind), key=lambda s: s.name)

    def get(self, name: str) -> Sample | None:
        return self.samples.get(name)

    def listing(self) -> list[dict[str, Any]]:
        ordered = sorted(self.samples.values(), key=lambda s: (s.type, s.name))
        return [{"name": s.name, "type": s.type, "bytes": s.size, "source": s.source,
                 "tags": list(s.tags), "sha256": s.sha256[:12]} for s in ordered]


# --- what a file really is ------------------------------------------------------------------


def _is_text(data: bytes) -> bool:
    if b"\x00" in data[:4096]:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _zip_has(data: bytes, member: str) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return member in archive.namelist()
    except zipfile.BadZipFile:
        return False


def content_problem(kind: str, data: bytes) -> str | None:
    """Why ``data`` is not really a file of this type, or None. A light check, not a parser."""
    if kind not in ALLOWED_TYPES:
        return f"type {kind!r} is not supported (use one of: {', '.join(ALLOWED_TYPES)})"
    if not data:
        return "the file is empty"
    checks = {
        "pdf": lambda: data.startswith(b"%PDF-") and b"%%EOF" in data[-2048:],
        "docx": lambda: data.startswith(b"PK\x03\x04") and _zip_has(data, "word/document.xml"),
        "xlsx": lambda: data.startswith(b"PK\x03\x04") and _zip_has(data, "xl/workbook.xml"),
        "png": lambda: data.startswith(b"\x89PNG\r\n\x1a\n"),
        "jpg": lambda: data.startswith(b"\xff\xd8\xff"),
        "gif": lambda: data.startswith((b"GIF87a", b"GIF89a")),
        "bmp": lambda: data.startswith(b"BM"),
        "rtf": lambda: data.startswith(b"{\\rtf"),
        "txt": lambda: _is_text(data),
        "csv": lambda: _is_text(data),
        "eml": lambda: _is_text(data) and b"From:" in data[:2048],
    }
    return None if checks[kind]() else f"the content is not a valid {kind} file"


def sniff_type(data: bytes) -> str | None:
    """The type of a binary value, from its first bytes (None if it is not a known sample type)."""
    for kind in ("pdf", "png", "jpg", "gif", "rtf", "bmp"):
        if content_problem(kind, data) is None:
            return kind
    if data.startswith(b"PK\x03\x04"):
        for kind in ("docx", "xlsx"):
            if content_problem(kind, data) is None:
                return kind
    return None


def describe_bytes(data: bytes) -> str:
    """A short text for a binary value in a preview or flat file: ``<pdf, 48,213 bytes>``."""
    plain = _is_text(data) and not any(b < 32 and b not in (9, 10, 13) for b in data[:4096])
    kind = sniff_type(data) or ("text" if plain else "binary")
    return f"<{kind}, {len(data):,} bytes>"


def readable_text(kind: str, data: bytes) -> str:
    """Whatever text can be read from a file, for the leak check (best effort, never a parser)."""
    if kind in {"txt", "csv", "rtf", "eml"}:
        return data.decode("utf-8", errors="replace")
    if kind in {"docx", "xlsx"}:
        parts = []
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for member in archive.namelist():
                    if member.endswith(".xml"):
                        xml = archive.read(member).decode("utf-8", errors="replace")
                        parts.append(re.sub(r"<[^>]+>", " ", xml))
        except zipfile.BadZipFile:
            pass
        return "\n".join(parts)
    if kind == "pdf":
        return "\n".join(re.findall(r"\(([^()]*)\)", data.decode("latin-1", errors="replace")))
    return ""             # images carry no text this tool can check; a person must look at them


# --- loading --------------------------------------------------------------------------------


def clean_tags(value: Any) -> tuple[str, ...]:
    """Validated tags: a list of 0 to 8 short lower-case words; duplicates are dropped."""
    if value in (None, ""):
        return ()
    if not isinstance(value, (list, tuple)):
        raise SampleError("tags must be a list of words")
    out: list[str] = []
    for tag in value:
        if not isinstance(tag, str) or not _TAG.match(tag):
            raise SampleError(f"tag {tag!r} is not allowed: use lower-case letters, digits and "
                              "'-', starting with a letter, at most 24 characters")
        if tag in SOURCE_TAGS.values():
            raise SampleError(f"tag {tag!r} is set automatically from where the file lives")
        if tag not in out:
            out.append(tag)
    if len(out) > MAX_TAGS:
        raise SampleError(f"a sample can have at most {MAX_TAGS} tags")
    return tuple(out)


def _read_dir(folder: Path, source: str) -> dict[str, Sample]:
    manifest_path = folder / MANIFEST
    if not manifest_path.is_file():
        return {}
    try:
        entries = json.loads(manifest_path.read_text(encoding="utf-8"))["samples"]
    except (OSError, ValueError, KeyError, TypeError):
        raise SampleError(f"{manifest_path} is not a valid sample manifest") from None
    out: dict[str, Sample] = {}
    for entry in entries:
        name, kind, file = entry.get("name"), entry.get("type"), entry.get("file")
        if not (isinstance(name, str) and _NAME.match(name) and isinstance(file, str)):
            raise SampleError(f"{manifest_path}: an entry has an invalid name or file")
        path = (folder / file).resolve()
        if not path.is_relative_to(folder.resolve()) or not path.is_file():
            raise SampleError(f"sample {name!r}: file {file!r} is missing from {folder}")
        data = path.read_bytes()
        if len(data) > MAX_SAMPLE_BYTES:
            limit_mb = MAX_SAMPLE_BYTES // 1024 // 1024
            raise SampleError(f"sample {name!r} is larger than {limit_mb} MB")
        if hashlib.sha256(data).hexdigest() != entry.get("sha256"):
            raise SampleError(f"sample {name!r} was changed after it was added "
                              "(its recorded SHA-256 no longer matches)")
        problem = content_problem(kind, data)
        if problem:
            raise SampleError(f"sample {name!r}: {problem}")
        try:
            tags = clean_tags(entry.get("tags"))
        except SampleError as exc:
            raise SampleError(f"sample {name!r}: {exc}") from None
        out[name] = Sample(name, kind, data, source, tags)
    return out


def library_dirs(config_dir: Path | None) -> list[tuple[Path, str]]:
    """Where samples are looked for, in order: built in, the workspace library, the project."""
    found: list[tuple[Path, str]] = [(BUILTIN_DIR, "built-in")]
    if config_dir is not None:
        found.append((config_dir.parent / "samples", "workspace"))
        found.append((config_dir / "samples", "project"))
    return found


def load_library(config_dir: Path | None = None) -> SampleLibrary:
    """Built-in samples plus any in ``<workspace>/samples`` and ``<project>/samples``.

    ``config_dir`` is the folder holding the config (a project folder in a workspace).
    """
    samples: dict[str, Sample] = {}
    for folder, source in library_dirs(config_dir):
        for name, sample in _read_dir(folder, source).items():
            if name in samples:
                raise SampleError(f"sample name {name!r} is used twice "
                                  f"({samples[name].source} and {source}); rename one")
            samples[name] = sample
    return SampleLibrary(samples)


def select(library: SampleLibrary, names: Any = None, types: Any = None,
           tags: Any = None) -> list[Sample]:
    """The samples a column may use: named samples, else those of the chosen types, else all;
    then only those carrying at least one of ``tags``. Raises SampleError when a name, type or tag
    is unknown or nothing is left."""
    if names:
        missing = [n for n in names if library.get(n) is None]
        if missing:
            kinds = [n for n in missing if n in library.types()]
            hint = (f" ({', '.join(kinds)} are file types: put them under `types`, not "
                    "`samples`)" if kinds else "")
            raise SampleError(f"unknown sample(s): {', '.join(missing)}{hint}. "
                              f"Available: {', '.join(sorted(library.samples))}")
        candidates = [library.get(n) for n in names]
        if types:
            candidates = [s for s in candidates if s.type in types]
    elif types:
        unknown = [t for t in types if t not in library.types()]
        if unknown:
            raise SampleError(f"no sample of type {', '.join(unknown)}. Available types: "
                              f"{', '.join(library.types())}")
        candidates = [s for t in types for s in library.of_type(t)]
    else:
        candidates = list(library.samples.values())
    if tags:
        unknown_tags = [t for t in tags if t not in library.tags()]
        if unknown_tags:
            raise SampleError(f"no sample has the tag {', '.join(unknown_tags)}. Tags in use: "
                              f"{', '.join(library.tags())}")
        candidates = [s for s in candidates if s.all_tags & set(tags)]
    if not candidates:
        raise SampleError("no sample matches `types`, `samples` and `tags` together")
    return candidates


def valid_name(name: str) -> bool:
    return bool(_NAME.match(name))
