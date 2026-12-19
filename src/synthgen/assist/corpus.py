"""The user guide, split into sections the assistant and the search can use.

The guide is bundled in the package (``guide.md``, a copy of ``docs/guide/USER-GUIDE.md`` that a
test keeps identical) so an installed app can answer questions without the repository. Each
section knows where it sits in the guide and which screen of the app it describes, so a result can
offer an "Open" button.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

GUIDE_PATH = Path(__file__).with_name("guide.md")

_HEADING = re.compile(r"^(#{2,5})\s+(.+?)\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_SLUG = re.compile(r"[^a-z0-9]+")

# Where a section's screen is. A route is a project tab (optionally a Settings section) or a page
# that is not inside a project. Children inherit their parent's route unless listed here.
Route = dict[str, str]

_TITLE_ROUTES: dict[str, Route] = {
    "Projects": {"page": "projects"},
    "Overview": {"tab": "overview"},
    "Settings": {"tab": "settings"},
    "Rules tab": {"tab": "rules"},
    "Text pools": {"tab": "pools"},
    "Samples": {"tab": "samples"},
    "Preview": {"tab": "preview"},
    "Run": {"tab": "run"},
    "History": {"tab": "history"},
    "My changes": {"tab": "drafts"},
    "Review changes (approvers)": {"page": "review"},
    "Safety page": {"page": "safety"},
    "Export and import a project": {"tab": "overview"},
    "Help": {"page": "help"},
    # the config reference, by the Settings section that edits each part
    "`schema`": {"tab": "settings", "section": "relationships"},
    "`load`": {"tab": "settings", "section": "loading"},
    "`tables`": {"tab": "settings", "section": "columns"},
    "Generators": {"tab": "settings", "section": "columns"},
    "Defaults for columns you do not mention": {"tab": "settings", "section": "columns"},
    "`distributions`": {"tab": "settings", "section": "distributions"},
    "Rules": {"tab": "rules"},
    "`edge_cases`": {"tab": "settings", "section": "general"},
    "`presets`": {"tab": "settings", "section": "presets"},
    "Top-level settings": {"tab": "settings", "section": "general"},
}


@dataclass(frozen=True)
class Section:
    id: str
    title: str
    level: int
    path: tuple[str, ...]           # titles above this one, outermost first
    text: str                       # the body, as written (markdown)
    route: Route | None = None
    plain: str = field(default="", compare=False)   # the body without images and link targets

    @property
    def crumb(self) -> str:
        return " › ".join([*self.path, self.title])


def _slug(title: str) -> str:
    return _SLUG.sub("-", title.lower()).strip("-") or "section"


def _plain(text: str) -> str:
    text = _IMAGE.sub("", text)
    text = _LINK.sub(r"\1", text)
    text = re.sub(r"[`*_]{1,3}", "", text)
    text = re.sub(r"^\s*\|?[\s:|-]+\|?\s*$", "", text, flags=re.M)     # table separator rows
    text = text.replace("|", " ")
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", text)).strip()


def _route(title: str, path: tuple[str, ...]) -> Route | None:
    for name in (title, *reversed(path)):
        if name in _TITLE_ROUTES:
            return dict(_TITLE_ROUTES[name])
    return None


def split_sections(markdown: str) -> list[Section]:
    """Split the guide on its ``##``-``#####`` headings (``#`` lines in code blocks are not)."""
    heads: list[tuple[int, str, int]] = []          # level, title, index of the first body line
    lines = markdown.splitlines()
    in_fence = False
    for i, line in enumerate(lines):
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        found = None if in_fence else _HEADING.match(line)
        if found:
            heads.append((len(found.group(1)), found.group(2), i + 1))
    sections: list[Section] = []
    stack: list[tuple[int, str]] = []
    used: set[str] = set()
    for n, (level, title, start) in enumerate(heads):
        end = heads[n + 1][2] - 1 if n + 1 < len(heads) else len(lines)
        body = "\n".join(lines[start:end]).strip()
        while stack and stack[-1][0] >= level:
            stack.pop()
        path = tuple(t for _, t in stack)
        stack.append((level, title))
        if title.lower() == "contents":
            continue
        base = _slug(title)
        sid = base if base not in used else _slug(" ".join([*path[-1:], title]))
        while sid in used:
            sid += "-x"
        used.add(sid)
        sections.append(Section(sid, title, level, path, body, _route(title, path), _plain(body)))
    return sections


@lru_cache(maxsize=1)
def load_sections() -> tuple[Section, ...]:
    return tuple(split_sections(GUIDE_PATH.read_text(encoding="utf-8")))


def section_by_id(section_id: str) -> Section | None:
    return next((s for s in load_sections() if s.id == section_id), None)
