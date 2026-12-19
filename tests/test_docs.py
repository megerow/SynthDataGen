"""Docs must not point at files that do not exist, and must keep the data-handling rules."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
DOCS = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_relative_links_resolve(doc):
    for target in LINK.findall(doc.read_text(encoding="utf-8")):
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        assert (doc.parent / target).exists(), f"{doc.name} links to missing {target}"


def test_the_data_handling_rules_are_stated_where_people_start():
    for doc in (ROOT / "README.md", ROOT / "docs" / "user-guide.md"):
        text = doc.read_text(encoding="utf-8").lower()
        assert "never" in text and "real client" in text, doc.name
        assert "example.com" in text and "leak check" in text, doc.name
