"""The version in the top bar is the image's version when the app runs in an image."""

from fastapi.testclient import TestClient

from synthgen import __version__
from synthgen.audit import ENV_IMAGE_VERSION
from synthgen.ui.app import create_app


def session(tmp_path):
    """Return the /api/session reply of a local app."""
    app = create_app(tmp_path / "w", port=8765, user="carol")
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        return c.get("/api/session").json()


def test_the_image_version_is_returned_when_set(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_IMAGE_VERSION, "1.3.0")
    reply = session(tmp_path)
    assert reply["image_version"] == "1.3.0"
    assert reply["version"] == __version__            # the package version is still there


def test_there_is_no_image_version_outside_an_image(tmp_path, monkeypatch):
    monkeypatch.delenv(ENV_IMAGE_VERSION, raising=False)
    assert session(tmp_path)["image_version"] is None
    monkeypatch.setenv(ENV_IMAGE_VERSION, "")
    assert session(tmp_path)["image_version"] is None
