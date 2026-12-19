"""The diagram viewer page has its own narrow headers; every other response keeps the app's."""

from fastapi.testclient import TestClient

from synthgen.ui.app import create_app
from synthgen.ui.security import CSP, VIEWER_CSP

HOST = "http://127.0.0.1:8765"
NARROW = ("default-src 'self'; script-src 'self'; style-src 'self'; "
          "style-src-attr 'unsafe-inline'; img-src 'self' data:; "
          "frame-ancestors 'self'; base-uri 'none'; form-action 'none'")


def make(tmp_path, **kwargs):
    """A test client for a new app, with extra options passed to create_app."""
    return TestClient(create_app(tmp_path / "workspace", port=8765, token="t", user="alice",
                                 **kwargs), base_url=HOST)


def test_the_viewer_gets_exactly_the_narrow_policy_and_may_be_framed_by_this_server(tmp_path):
    with make(tmp_path) as client:
        reply = client.get("/erd-view")
    assert reply.status_code == 200
    assert reply.headers["content-security-policy"] == NARROW == VIEWER_CSP
    assert reply.headers["x-frame-options"] == "SAMEORIGIN"
    assert reply.headers["x-content-type-options"] == "nosniff"
    assert reply.headers["cache-control"] == "no-store"
    # one policy and one framing header, not two that would combine to the stricter
    assert len(reply.headers.get_list("content-security-policy")) == 1
    assert len(reply.headers.get_list("x-frame-options")) == 1


def test_the_relaxation_is_only_for_style_attributes(tmp_path):
    parts = {p.split()[0]: p.split()[1:] for p in VIEWER_CSP.split("; ")}
    assert parts["script-src"] == ["'self'"]
    assert parts["style-src"] == ["'self'"]
    assert parts["style-src-attr"] == ["'unsafe-inline'"]
    assert "'unsafe-inline'" not in " ".join(
        v for k, vals in parts.items() if k != "style-src-attr" for v in vals)
    assert "unsafe-eval" not in VIEWER_CSP


def test_every_other_response_keeps_todays_policy_and_deny(tmp_path):
    with make(tmp_path) as client:
        for path in ("/", "/api/session", "/static/app.js", "/static/erd-view.html",
                     "/erd-viewer", "/api/nothing"):
            reply = client.get(path)
            assert reply.headers["content-security-policy"] == CSP, path
            assert reply.headers["x-frame-options"] == "DENY", path


def test_only_a_get_of_the_viewer_path_is_relaxed(tmp_path):
    with make(tmp_path) as client:
        reply = client.post("/erd-view", headers={"X-Synthgen-Token": "t"})
    assert reply.headers["content-security-policy"] == CSP
    assert reply.headers["x-frame-options"] == "DENY"


def test_the_viewer_page_uses_classic_scripts_from_this_server_only(tmp_path):
    with make(tmp_path) as client:
        html = client.get("/erd-view").text
    assert "<script src=\"/static/mermaid.min.js\"></script>" in html
    assert "<script src=\"/static/erd-view.js\"></script>" in html
    assert 'type="module"' not in html
    assert "http://" not in html and "https://" not in html
    assert "__BASE__" not in html


def test_the_viewer_links_follow_the_base_path(tmp_path):
    with make(tmp_path, base_path="/apps/synthgen") as client:
        html = client.get("/erd-view").text
    assert 'src="/apps/synthgen/static/erd-view.js"' in html


def test_the_viewer_needs_the_host_check_like_every_page(tmp_path):
    with make(tmp_path) as client:
        reply = client.get("/erd-view", headers={"Host": "evil.example.com"})
    assert reply.status_code == 403


def test_the_viewer_script_handles_pan_zoom_fit_and_escape_without_the_server(tmp_path):
    with make(tmp_path) as client:
        script = client.get("/static/erd-view.js").text
    for needle in ("pointerdown", "pointermove", "'wheel'", "passive: false", "ctrlKey",
                   "erd-fit", "erd-scale-changed", "erd-escape", "MIN_SCALE = 0.1",
                   "MAX_SCALE = 4"):
        assert needle in script, needle
    assert "fetch(" not in script and "XMLHttpRequest" not in script


def test_the_page_has_a_zoom_slider_fit_and_full_screen_and_no_fixed_zoom_list(tmp_path):
    with make(tmp_path) as client:
        script = client.get("/static/erd.js").text
        css = client.get("/static/app.css").text
    assert "type: 'range'" in script and "ZOOM_MIN = 10" in script and "ZOOM_MAX = 400" in script
    assert "requestFullscreen" in script and "erd-fit" in script and "aria-pressed" in script
    assert "SCALES" not in script
    assert ".erd-stage.is-full" in css
