"""The signed-in person's preferred name: shown in the top bar, display only (hosted only)."""

import logging
import re
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from synthgen.cli import main
from synthgen.ui.app import create_app
from synthgen.ui.security import (
    MAX_DISPLAY_NAME,
    REQUEST_DISPLAY_NAME,
    REQUEST_USER,
    HostedSettings,
    parse_display_name,
)

PUBLIC = "synthgen.example.test"
BASE = f"https://{PUBLIC}"
USER = "x-remote-user"
GROUPS = "x-remote-groups"
NAME = "x-remote-display-name"
PERSON = "Zelda Quuxington"            # fictional


def hosted_app(tmp_path, display_name_header=NAME):
    """Return a hosted app that reads the user and (optionally) the display name from headers."""
    return create_app(tmp_path / "w", port=8765, hosted=HostedSettings(
        PUBLIC, user_header=USER, groups_header=GROUPS, display_name_header=display_name_header))


def session(app, user="alice", name=None, base=BASE):
    """Return the /api/session reply for this user, sending the display name header when given."""
    headers = {USER: user}
    if name is not None:
        headers[NAME] = name
    with TestClient(app, base_url=base) as c:
        return c.get("/api/session", headers=headers).json()


# --- reading the header ------------------------------------------------------------------


def test_the_display_name_is_cleaned_and_decoded():
    assert parse_display_name(None) is None and parse_display_name("") is None
    assert parse_display_name(quote(PERSON)) == PERSON
    assert parse_display_name(quote("  Zelda   \t Quuxington ")) == PERSON   # spaces collapse
    assert parse_display_name(quote("José Müller-Ångström")) == "José Müller-Ångström"
    assert parse_display_name(quote("Zel\x00da\x07 Quuxington")) == PERSON   # controls dropped
    assert parse_display_name(quote("Zelda\r\nQuuxington")) == PERSON   # a line break is a space
    assert parse_display_name("%ff%fe") is None                                       # not UTF-8
    assert parse_display_name(quote("   ")) is None   # empty after cleaning
    assert len(parse_display_name(quote("x" * (MAX_DISPLAY_NAME + 50)))) == MAX_DISPLAY_NAME


def test_markup_in_a_name_is_kept_as_text_not_interpreted():
    # The page sets it with textContent; the server only has to hand it back unchanged.
    assert parse_display_name(quote("<b>Zelda</b>")) == "<b>Zelda</b>"


# --- the option ---------------------------------------------------------------------------


def test_the_header_name_is_validated():
    assert HostedSettings(PUBLIC).display_name_header is None                    # default off
    assert HostedSettings(PUBLIC, display_name_header=NAME).display_name_header == NAME
    for bad in ("bad header", "x:y", "", "-x"):
        with pytest.raises(ValueError, match="header name"):
            HostedSettings(PUBLIC, display_name_header=bad)
    with pytest.raises(ValueError, match="differ"):
        HostedSettings(PUBLIC, user_header=USER, display_name_header=USER.upper())
    with pytest.raises(ValueError, match="differ"):
        HostedSettings(PUBLIC, groups_header=GROUPS, display_name_header=GROUPS)


def test_the_option_needs_hosted_mode(capsys):
    assert main(["ui", "--display-name-header", "X-Remote-Display-Name", "--no-browser"]) == 1
    assert "--display-name-header only works with --hosted" in capsys.readouterr().err


# --- through the app ----------------------------------------------------------------------


def test_the_name_is_returned_with_the_session_and_the_account_is_unchanged(tmp_path):
    reply = session(hosted_app(tmp_path), "alice@example.com", quote(PERSON))
    assert reply["display_name"] == PERSON
    assert reply["user"] == "alice"                      # identity is still the account name


def test_a_missing_or_bad_header_means_no_name(tmp_path):
    app = hosted_app(tmp_path)
    assert session(app, "alice")["display_name"] is None
    assert session(app, "alice", "%ff")["display_name"] is None


def test_without_the_option_the_header_is_ignored(tmp_path):
    app = hosted_app(tmp_path, display_name_header=None)
    assert session(app, "alice", quote(PERSON))["display_name"] is None


def test_the_header_is_ignored_when_not_hosted(tmp_path):
    app = create_app(tmp_path / "w", port=8765, user="carol")
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        reply = c.get("/api/session", headers={NAME: quote(PERSON), USER: "carol"}).json()
    assert reply["display_name"] is None and reply["user"] == "carol"


def test_the_name_follows_each_request(tmp_path):
    app = hosted_app(tmp_path)
    assert session(app, "alice", quote(PERSON))["display_name"] == PERSON
    assert session(app, "alice")["display_name"] is None            # not remembered


# --- display only: never stored, logged, tokenised, or sent to the assistant ---------------


def test_the_name_is_not_part_of_the_session_token(tmp_path):
    app = hosted_app(tmp_path)
    tokens = []
    with TestClient(app, base_url=BASE) as c:
        for name in (quote(PERSON), quote("Someone Else"), None):
            headers = {USER: "alice"} | ({NAME: name} if name else {})
            page = c.get("/", headers=headers).text
            tokens.append(re.search(r'name="synthgen-token" content="([^"]+)"', page).group(1))
            assert PERSON not in page                               # not baked into the page
    assert len(set(tokens)) == 1


def test_the_name_reaches_no_log_and_no_file(tmp_path, caplog):
    app = hosted_app(tmp_path)
    with caplog.at_level(logging.DEBUG):
        with TestClient(app, base_url=BASE) as c:
            headers = {USER: "alice", NAME: quote(PERSON)}
            c.get("/", headers=headers)
            c.get("/api/session", headers=headers)
            c.get("/api/projects", headers=headers)
    assert PERSON not in caplog.text
    for path in (tmp_path / "w").rglob("*"):
        if path.is_file():
            assert PERSON.encode() not in path.read_bytes(), path


def test_identity_and_folders_ignore_the_display_name(tmp_path):
    service = hosted_app(tmp_path).state.service
    user_marker = REQUEST_USER.set("alice")
    name_marker = REQUEST_DISPLAY_NAME.set(PERSON)
    try:
        assert service.display_name == PERSON
        assert service.user == "alice"                         # who the request acts as
        folder = service.workspace.root / "Patents" / "drafts" / service.user
        assert "zelda" not in str(folder).lower()
    finally:
        REQUEST_DISPLAY_NAME.reset(name_marker)
        REQUEST_USER.reset(user_marker)


def test_the_assistant_and_the_settings_editor_never_see_the_name():
    root = Path(__file__).parent.parent / "src" / "synthgen"
    for path in [*(root / "assist").glob("*.py"), root / "ui" / "assist.py",
                 root / "ui" / "configedit.py"]:
        text = path.read_text(encoding="utf-8")
        assert "REQUEST_DISPLAY_NAME" not in text and "display_name" not in text, path.name


def test_the_name_is_only_read_from_the_request_in_two_modules():
    root = Path(__file__).parent.parent / "src" / "synthgen"
    users = sorted(p.name for p in root.rglob("*.py")
                   if "REQUEST_DISPLAY_NAME" in p.read_text(encoding="utf-8"))
    assert users == ["security.py", "service.py"]
