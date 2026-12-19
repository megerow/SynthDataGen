"""Project lists: plain-text files of values that a ``choice`` column draws from.

A config says ``values_file: lists/job_titles.txt``. The file lives in the project's ``lists``
folder (next to ``packs``). It is read once when the config loads, every value goes through the
leak check, and the generator then sees the values as if they had been written in the config.

File format (UTF-8): one value per line, surrounding spaces trimmed. Blank lines and lines that
start with ``#`` are ignored. A line ends with a weight when the text after its last tab or last
comma is a positive number ("Associate, 30"); otherwise the whole line is the value, so
"Vice President, Sales" stays whole. A line with no weight counts as 1.

A list is data and must be fictional, like every other project file. Its contents are never sent
to the AI assistant.
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from synthgen.safety import SafetySettings

LIST_DIR = "lists"
NAME_PATTERN = re.compile(r"lists/[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\.txt")
FILE_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\.txt")  # use fullmatch
MAX_BYTES = 256 * 1024
MAX_VALUES = 5000
MAX_VALUE_CHARS = 200
MAX_PROJECT_LISTS = 50


class ListError(ValueError):
    """A list file is missing, unsafe, malformed, or fails the safety checks."""


@dataclass(frozen=True)
class ParsedList:
    name: str                              # as written in the config: lists/<file>.txt
    values: tuple[str, ...]
    weights: tuple[float, ...] | None      # None when no line has a weight
    sha256: str

    def choice_values(self) -> list[str] | dict[str, float]:
        """What ``choice`` takes: a list for equal odds, or a value-to-weight map."""
        if self.weights is None:
            return list(self.values)
        return dict(zip(self.values, self.weights, strict=True))

    def describe(self) -> dict[str, Any]:
        """For the run manifest: which list, how many values and its checksum, never the values."""
        return {"file": self.name, "values": len(self.values), "sha256": self.sha256}


def configured_values(gen: dict[str, Any], loaded: dict[str, ParsedList]):
    """A `choice` setting's values: written inline, or read from its project list."""
    if "values_file" in gen:
        return loaded[gen["values_file"]].choice_values()
    return gen["values"]


def is_valid_path(name: object) -> bool:
    """True for ``lists/<name>.txt`` with a plain file name (no folders, no ``..``)."""
    return isinstance(name, str) and NAME_PATTERN.fullmatch(name) is not None


def resolve(base: Path, name: str) -> Path:
    """The file for a ``values_file`` setting, which must sit inside ``<base>/lists``."""
    if not is_valid_path(name):
        raise ListError(
            f"values_file {name!r} must look like lists/<name>.txt (letters, digits, _ . - only)")
    folder = base / LIST_DIR
    path = folder / name.split("/", 1)[1]
    if folder.is_symlink() or path.is_symlink():
        raise ListError(f"{name}: links are not allowed in the lists folder")
    try:
        inside = path.resolve().is_relative_to(folder.resolve())
    except OSError as exc:
        raise ListError(f"{name}: cannot be read ({exc.strerror or exc})") from None
    if not inside:
        raise ListError(f"{name}: the file must be inside the project's lists folder")
    return path


def _split_weight(line: str) -> tuple[str, str | None]:
    """(value, weight text or None): a trailing number after the last tab or comma is a weight."""
    cut = max(line.rfind("\t"), line.rfind(","))
    if cut < 0:
        return line, None
    tail = line[cut + 1:].strip()
    try:
        float(tail)
    except ValueError:
        return line, None
    return line[:cut].strip(), tail


def parse(text: str, name: str) -> tuple[list[tuple[int, str]], list[float] | None]:
    """Parse list text into ((line number, value) pairs, weights or None)."""
    entries: list[tuple[int, str]] = []
    weights: list[float] = []
    any_weight = False
    seen: dict[str, int] = {}
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        value, weight_text = _split_weight(line)
        weight = 1.0
        if weight_text is not None:
            weight = float(weight_text)
            if not math.isfinite(weight) or weight <= 0:
                raise ListError(f"{name} line {number}: the weight must be a positive number; "
                                f"got {weight_text!r}")
            any_weight = True
        if not value:
            raise ListError(f"{name} line {number}: there is a weight but no value")
        if len(value) > MAX_VALUE_CHARS:
            raise ListError(f"{name} line {number}: a value can be at most {MAX_VALUE_CHARS} "
                            f"characters; this one has {len(value)}")
        if any(ord(c) < 32 for c in value):
            raise ListError(f"{name} line {number}: control characters are not allowed")
        key = value.casefold()
        if key in seen:
            raise ListError(f"{name} line {number}: {value!r} repeats line {seen[key]}")
        seen[key] = number
        entries.append((number, value))
        weights.append(weight)
        if len(entries) > MAX_VALUES:
            raise ListError(f"{name}: a list can hold at most {MAX_VALUES:,} values")
    if not entries:
        raise ListError(f"{name}: the list has no values")
    return entries, (weights if any_weight else None)


def check_text(text: str, name: str, safety: SafetySettings) -> ParsedList:
    """Parse and leak-check list text. Raises ListError naming the line on any problem."""
    entries, weights = parse(text, name)
    for number, value in entries:
        hits = safety.find(value)
        if hits:
            refs = ", ".join(sorted(h.ref for h in hits))
            raise ListError(f"{name} line {number}: the value matches the safety checks ({refs}); "
                            "lists must contain only invented values")
    return ParsedList(
        name=name, values=tuple(v for _, v in entries),
        weights=tuple(weights) if weights is not None else None,
        sha256=hashlib.sha256(text.encode("utf-8")).hexdigest())


def decode(data: bytes, name: str) -> str:
    """List bytes as text: size limit, UTF-8 (a BOM is accepted), no NUL bytes."""
    if len(data) > MAX_BYTES:
        raise ListError(f"{name}: a list file can be at most {MAX_BYTES // 1024} KB")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ListError(f"{name}: the file must be UTF-8 text") from None
    if "\x00" in text:
        raise ListError(f"{name}: the file must be plain text")
    return text


def load(base: Path, name: str, safety: SafetySettings) -> ParsedList:
    """Read, parse and leak-check ``<base>/<name>``. Raises ListError."""
    path = resolve(base, name)
    if not path.is_file():
        raise ListError(f"list file not found: {name}")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ListError(f"{name}: cannot be read ({exc.strerror or exc})") from None
    parsed = check_text(decode(data, name), name, safety)
    # The checksum covers the exact bytes on disk (line endings, BOM), as pack checksums do.
    return ParsedList(parsed.name, parsed.values, parsed.weights, hashlib.sha256(data).hexdigest())
