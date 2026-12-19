"""Keyword search over the guide's sections. No services, no downloads, no AI: a plain ranking
(BM25 style) so results are the same every time and easy to test."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

from synthgen.assist.corpus import Section, load_sections

_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset("""
a an and are as at be but by can do does for from how i if in into is it its me my of on or so that
the their then there these this to up use using want what when where which who why will with you
your should would could not no yes get make set add another other
""".split())
K1, B = 1.4, 0.75
TITLE_WEIGHT = 4        # a word in the title counts this many times
PATH_WEIGHT = 0.4       # words of the headings above a section count a little
EXPANSION_WEIGHT = 0.6  # a synonym counts less than a word the person typed
EXPANSION_TOTAL = 0.5   # all synonyms of one typed word together count less than that word

# Words people use that the guide does not. Each maps to the guide's own words. Kept short and
# readable on purpose: this is the one place search "knows" the vocabulary.
SYNONYMS: dict[str, tuple[str, ...]] = {
    "move": ("export", "import"), "transfer": ("export", "import"), "share": ("export", "import"),
    "backup": ("export",), "copy": ("export", "import"), "send": ("export",),
    "random": ("seed",), "reproducible": ("seed",), "repeatable": ("seed",),
    "rows": ("volume",), "row": ("volume",), "count": ("volume",), "size": ("preset", "volume"),
    "boolean": ("choice",), "dropdown": ("choice",), "options": ("choice",), "list": ("choice",),
    "delete": ("empty",), "truncate": ("empty",), "wipe": ("empty",), "clear": ("empty",),
    "blank": ("null", "edge"), "missing": ("null", "edge"), "awkward": ("edge",), "long": ("edge",),
    "docker": ("container", "image"), "container": ("docker", "image"),
    "excel": ("xlsx", "workbook"), "spreadsheet": ("xlsx", "workbook"),
    "claude": ("anthropic", "pool"), "ai": ("pool", "claude"), "llm": ("pool",),
    "login": ("sign", "sql_authentication"), "password": ("sql_authentication", "sql_login"),
    "owner": ("approver", "safety"), "permission": ("approver", "safety"), "allowed": ("safety",),
    "relationship": ("foreign", "declared_fks"), "link": ("foreign", "declared_fks"),
    "parent": ("foreign", "declared_fks"), "child": ("foreign", "declared_fks"),
}


def _stem(word: str) -> str:
    """A light stem so ``approve``, ``approved`` and ``approver`` meet (not a linguistic one)."""
    for suffix in ("ers", "er", "ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)]
            break
    if word.endswith("e") and len(word) > 3:
        word = word[:-1]
    return word


def tokens(text: str) -> list[str]:
    """Lower-case words, with snake_case and dotted names also split (``skip_tables`` gives
    ``skip_tables``, ``skip`` and ``table``)."""
    out: list[str] = []
    for raw in re.findall(r"[A-Za-z0-9_.]+", text.lower()):
        parts = [p for p in re.split(r"[_.]", raw) if p]
        pieces = [raw.strip("_.")] if "_" in raw or "." in raw else []
        for word in [*pieces, *parts]:
            if _WORD.fullmatch(word) or "_" in word or "." in word:
                stem = _stem(word)
                if stem not in _STOP and word not in _STOP and len(stem) > 1:
                    out.append(stem)
    return out


@dataclass(frozen=True)
class Hit:
    section: Section
    score: float
    snippet: str
    terms: tuple[str, ...]


class Index:
    def __init__(self, sections: tuple[Section, ...]):
        self.sections = sections
        self._tf: list[Counter] = []
        for s in sections:
            counts: Counter = Counter(tokens(s.plain))
            for word in tokens(s.title):
                counts[word] += TITLE_WEIGHT
            for step in s.path:
                for word in tokens(step):
                    counts[word] += PATH_WEIGHT
            self._tf.append(counts)
        self._len = [sum(c.values()) or 1 for c in self._tf]
        self._avg = sum(self._len) / max(len(self._len), 1)
        df: Counter = Counter()
        for counts in self._tf:
            df.update(counts.keys())
        n = len(sections)
        self._idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}

    def search(self, query: str, limit: int = 5) -> list[Hit]:
        words = list(dict.fromkeys(tokens(query)))
        if not words:
            return []
        weights = {w: 1.0 for w in words}
        for raw in re.findall(r"[a-z]+", query.lower()):
            extras = [w for extra in SYNONYMS.get(raw, ()) for w in tokens(extra)]
            share = min(EXPANSION_WEIGHT, EXPANSION_TOTAL / len(extras)) if extras else 0.0
            for w in extras:
                weights.setdefault(w, share)
        scored: list[tuple[float, int]] = []
        for i, counts in enumerate(self._tf):
            score = 0.0
            for w, weight in weights.items():
                tf = counts.get(w, 0)
                if tf:
                    norm = tf * (K1 + 1) / (tf + K1 * (1 - B + B * self._len[i] / self._avg))
                    score += weight * self._idf.get(w, 0.0) * norm
            if score > 0:
                scored.append((score, i))
        scored.sort(key=lambda t: (-t[0], t[1]))
        return [Hit(self.sections[i], round(s, 3), _snippet(self.sections[i].plain, words),
                    tuple(words)) for s, i in scored[:limit]]


def _snippet(text: str, words: list[str], width: int = 240) -> str:
    """A short piece of ``text`` around the query words: the window holding the most different
    ones, the earliest when several tie (so it shows why the section matched, not its start)."""
    flat = re.sub(r"\s+", " ", text).strip()
    if not flat:
        return ""
    lowered = flat.lower()
    found: dict[str, list[int]] = {}
    for w in words:
        needle = w.replace("_", " ") if "_" not in w else w
        spots = [m.start() for m in re.finditer(re.escape(needle), lowered)]
        if not spots and needle != w:
            spots = [m.start() for m in re.finditer(re.escape(w), lowered)]
        if spots:
            found[w] = spots[:200]
    best, best_count = -1, 0
    for spots in found.values():
        for at in spots:
            start = max(0, at - 60)
            count = sum(1 for others in found.values()
                        if any(start <= o < start + width for o in others))
            if count > best_count or (count == best_count and (best == -1 or at < best)):
                best, best_count = at, count
    start = max(0, (best if best != -1 else 0) - 60)
    piece = flat[start:start + width].strip()
    return ("…" if start else "") + piece + ("…" if start + width < len(flat) else "")


@lru_cache(maxsize=1)
def default_index() -> Index:
    return Index(load_sections())


def search(query: str, limit: int = 5) -> list[Hit]:
    return default_index().search(query, limit)
