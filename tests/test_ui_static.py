"""Checks on the front-end files that do not need a browser: they parse, every import resolves, and
nothing breaks the page's strict content-security policy or builds markup from data."""

import hashlib
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthgen.ui.app import STATIC, create_app

MERMAID = "mermaid.min.js"        # vendored third-party file: not ours to parse or lint
FILES = sorted(f for f in STATIC.glob("*.js") if f.name != MERMAID)
EXPORT = re.compile(r"export\s+(?:async\s+)?(?:function|const|let|class)\s+(\w+)")
IMPORT = re.compile(r"import\s*\{([^}]*)\}\s*from\s*'\./(\w+)\.js'")


def test_there_are_front_end_files():
    assert {f.name for f in FILES} >= {"app.js", "util.js", "project.js", "rules.js", "preview.js"}


def test_every_module_parses():
    esprima = pytest.importorskip("esprima")
    for path in FILES:
        esprima.parseModule(path.read_text(encoding="utf-8"))


def test_every_import_names_something_the_module_exports():
    exports = {f.stem: set(EXPORT.findall(f.read_text(encoding="utf-8"))) for f in FILES}
    for path in FILES:
        for names, module in IMPORT.findall(path.read_text(encoding="utf-8")):
            assert module in exports, f"{path.name} imports missing module {module}"
            for name in (n.strip() for n in names.split(",") if n.strip()):
                assert name in exports[module], f"{path.name}: {module}.js has no export {name}"


# The one exception to "nothing is kept in the browser": the assistant keeps its conversation in
# localStorage (the owner agreed). See the test at the end of this file.
STORAGE_ALLOWED = {"assist.js"}


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_no_markup_from_data_and_nothing_the_csp_forbids(path):
    text = path.read_text(encoding="utf-8")
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(",
                      "new Function", "setAttribute('style'", "setAttribute(\"style\"",
                      "javascript:", "sessionStorage"):
        assert forbidden not in text, f"{path.name} uses {forbidden}"
    if path.name not in STORAGE_ALLOWED:
        assert "localStorage" not in text, f"{path.name} uses localStorage"
    assert not re.search(r"\bstyle\s*:", text), f"{path.name} sets an inline style"


def test_the_page_is_self_contained(tmp_path):
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert "<style" not in html and not re.search(r"<script(?![^>]*src=)", html)
    assert re.findall(r'(?:src|href)="(http[^"]*)"', html) == []   # nothing from the internet
    app = create_app(tmp_path, token="t")
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        page = client.get("/")
        assert page.status_code == 200 and 'content="t"' in page.text
        for path in FILES:
            served = client.get(f"/static/{path.name}")
            assert served.status_code == 200 and "javascript" in served.headers["content-type"]
        assert client.get("/static/app.css").status_code == 200


BOOTSTRAP_SHA256 = "9caac977a0af0c2229abd397eee3345899c4020da2a1a0b711c1cc543fe3719d"


def test_css_has_no_remote_resources():
    css = Path(STATIC / "app.css").read_text(encoding="utf-8")
    assert "http" not in css and "@import" not in css


def test_vendored_bootstrap_is_the_checked_release_and_loads_nothing_remote():
    path = STATIC / "bootstrap.min.css"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == BOOTSTRAP_SHA256
    text = path.read_text(encoding="utf-8")
    assert "v5.3.9" in text[:200]
    assert "@import" not in text
    remote = [u for u in re.findall(r"url\(([^)]*)\)", text)
              if not u.strip("'\"").startswith("data:")]
    assert remote == []     # only inline data: images, never a file from elsewhere
    licence = (STATIC / "bootstrap.LICENSE.txt").read_text(encoding="utf-8")
    assert licence.startswith("The MIT License")
    assert "bootstrap.min.css" in (STATIC / "index.html").read_text(encoding="utf-8")


MERMAID_SHA256 = "bf855332d909c8a5ec994c173e012110dea009ff1fc5d562cd736a76d4971bc5"


def test_vendored_mermaid_is_the_checked_release_with_its_licence():
    """Fails if the pinned file is missing or changed: upgrading Mermaid means re-running the
    browser check (scripts/check_erd_render.py) and then updating this hash on purpose."""
    path = STATIC / MERMAID
    assert path.is_file(), "the diagram library is missing from ui/static"
    data = path.read_bytes()
    assert hashlib.sha256(data).hexdigest() == MERMAID_SHA256
    assert b"13.0.0" in data
    assert b"eval(" not in data and b"new Function" not in data
    licence = (STATIC / "mermaid.LICENSE.txt").read_text(encoding="utf-8")
    assert licence.startswith("The MIT License")
    assert MERMAID in (STATIC / "erd-view.html").read_text(encoding="utf-8")


def test_the_diagram_library_is_part_of_the_package():
    """The package-data pattern is not recursive, so the file must sit directly in static."""
    import tomllib

    root = Path(__file__).resolve().parent.parent
    patterns = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))[
        "tool"]["setuptools"]["package-data"]["synthgen"]
    assert "ui/static/*" in patterns
    assert (STATIC / MERMAID).parent == (root / "src" / "synthgen" / "ui" / "static")


def test_the_assistant_uses_local_storage_only_for_its_own_conversation():
    text = (STATIC / "assist.js").read_text(encoding="utf-8")
    calls = re.findall(r"localStorage\.(\w+)\(", text)
    assert calls, "the assistant is expected to keep its conversation"
    assert set(calls) <= {"getItem", "setItem", "removeItem"}      # never clear() or key()
    own_key = re.findall(r"localStorage\.\w+\(storeKey\(\)", text)
    assert len(own_key) == len(calls)                              # always its own key
    assert "STORE_PREFIX = 'synthgen.assist." in text
    assert text.count("try {") >= 2 and "catch" in text            # storage may be blocked
