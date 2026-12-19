"""Serving the app under a path prefix (behind a proxy that removes the prefix)."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthgen.ui.app import create_app
from synthgen.ui.security import validate_base_path

STATIC = Path(__file__).parent.parent / "src" / "synthgen" / "ui" / "static"


def page(tmp_path, base_path=""):
    """Return the index page served by an app with this base path."""
    client = TestClient(create_app(tmp_path / "w", port=8765, base_path=base_path),
                        base_url="http://127.0.0.1:8765")
    return client.get("/").text


@pytest.mark.parametrize("value", ["", None, "  ", "/apps/synthgen", "/a", "/a.b/c_d~e-f"])
def test_valid_base_paths(value):
    assert validate_base_path(value) == (value or "").strip()


@pytest.mark.parametrize("value", ["apps", "/apps/", "//x", "/a//b", "/..", "/a/../b", "/.", "/a b",
                                   '/a"b', "/a<b>", "/a?b", "/a#b", "/a\\b", "/a%2fb", "http://x/y"])
def test_invalid_base_paths_are_refused(value):
    with pytest.raises(ValueError):
        validate_base_path(value)


def test_with_no_base_path_the_page_links_are_as_before(tmp_path):
    html = page(tmp_path)
    assert 'href="/static/bootstrap.min.css"' in html
    assert 'href="/static/app.css"' in html
    assert 'src="/static/app.js"' in html
    assert 'name="synthgen-base" content=""' in html
    assert "__BASE__" not in html


def test_a_base_path_goes_into_the_static_links_and_the_meta_tag(tmp_path):
    html = page(tmp_path, "/apps/synthgen")
    assert 'href="/apps/synthgen/static/bootstrap.min.css"' in html
    assert 'href="/apps/synthgen/static/app.css"' in html
    assert 'src="/apps/synthgen/static/app.js"' in html
    assert 'name="synthgen-base" content="/apps/synthgen"' in html
    assert "__BASE__" not in html


def test_the_app_refuses_a_bad_base_path(tmp_path):
    with pytest.raises(ValueError):
        create_app(tmp_path / "w", port=8765, base_path='/x"><script>')


def test_the_server_routes_do_not_move(tmp_path):
    """The proxy removes the prefix, so the app still answers at / , /static and /api."""
    client = TestClient(create_app(tmp_path / "w", port=8765, base_path="/apps/synthgen"),
                        base_url="http://127.0.0.1:8765")
    assert client.get("/static/app.css").status_code == 200
    assert client.get("/apps/synthgen/static/app.css").status_code == 404


# A root-absolute URL in the front end would break behind a prefix. Every URL for the server goes
# through url() in util.js; this fails the build if a new one is written by hand.
ROOT_ABSOLUTE = re.compile(r"""(?:fetch\(|href\s*[:=]\s*|src\s*[:=]\s*)\s*(?:[`'"])/(?!/)""")
PATH_LITERAL = re.compile(r"""[`'"]/(?:api|static)\b""")


def test_the_front_end_has_no_hand_built_root_absolute_urls():
    offenders = []
    for path in sorted(STATIC.glob("*.js")):
        if path.name == "bootstrap.min.js":
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("//", 1)[0]
            if ROOT_ABSOLUTE.search(code):
                offenders.append(f"{path.name}:{number}: {line.strip()}")
    assert not offenders, "root-absolute URL; build it with url():\n" + "\n".join(offenders)


def test_api_paths_only_reach_the_server_through_url_helpers():
    """'/api/...' literals are allowed only as arguments to api(), download(), url() or a base."""
    allowed = re.compile(r"""(api\(|download\(|url\(|const base\s*=|const url\s*=)""")
    offenders = []
    for path in sorted(STATIC.glob("*.js")):
        lines = path.read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(lines, 1):
            code = line.split("//", 1)[0]
            if PATH_LITERAL.search(code) and not allowed.search(code):
                offenders.append(f"{path.name}:{number}: {line.strip()}")
    assert not offenders, "\n".join(offenders)
