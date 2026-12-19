"""Group approvers: members of a locked approver group count as approvers (hosted only)."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthgen.cli import main
from synthgen.safety import SafetyError, is_approver, load_safety
from synthgen.ui.app import create_app
from synthgen.ui.security import MAX_GROUP_LENGTH, MAX_GROUPS, HostedSettings, parse_groups

PUBLIC = "synthgen.example.test"
BASE = f"https://{PUBLIC}"
USER = "x-remote-user"
GROUPS = "x-remote-groups"
APPROVERS = r"WSGRDOM\Example Approvers"


def write_safety(tmp_path, monkeypatch, body):
    """Write a safety.yaml with this body, point the app at it, and return the loaded settings."""
    base = tmp_path / "safety"
    base.mkdir(exist_ok=True)
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(body, encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    return load_safety()


def hosted_app(tmp_path, groups_header=GROUPS):
    """Return a hosted app that reads the user and (optionally) the groups from headers."""
    return create_app(tmp_path / "w", port=8765, hosted=HostedSettings(
        PUBLIC, user_header=USER, groups_header=groups_header))


def session(app, user, groups=None):
    """Return the /api/session reply for this user, sending the groups header when given."""
    headers = {USER: user}
    if groups is not None:
        headers[GROUPS] = groups
    with TestClient(app, base_url=BASE) as c:
        return c.get("/api/session", headers=headers).json()


# --- the setting and the decision --------------------------------------------------------


def test_approver_groups_default_to_none_and_are_validated(tmp_path, monkeypatch):
    assert write_safety(tmp_path, monkeypatch, "approvers: []\n").approver_groups == ()
    ok = write_safety(tmp_path, monkeypatch, f"approver_groups: ['{APPROVERS}']\n")
    assert ok.approver_groups == (APPROVERS,)
    with pytest.raises(SafetyError, match="list of group names"):
        write_safety(tmp_path, monkeypatch, "approver_groups: admins\n")
    with pytest.raises(SafetyError, match="list of group names"):
        write_safety(tmp_path, monkeypatch, "approver_groups: ['']\n")
    with pytest.raises(SafetyError, match="wildcard"):
        write_safety(tmp_path, monkeypatch, "approver_groups: ['WSGRDOM\\\\synth*']\n")


def test_a_user_or_a_group_makes_an_approver(tmp_path, monkeypatch):
    s = write_safety(tmp_path, monkeypatch,
                     f"approvers: [boss]\napprover_groups: ['{APPROVERS}']\n")
    mine = (APPROVERS.lower(),)
    assert is_approver("boss", s)                       # by name, no groups
    assert is_approver("alice", s, mine)                # by group
    assert is_approver("ALICE", s, ("other", APPROVERS.upper()))   # case-insensitive
    assert not is_approver("alice", s)                  # no groups
    assert not is_approver("alice", s, ("wsgrdom\\other",))
    assert not is_approver("alice", s, ("wsgrdom\\example approvers extra",))   # exact only
    assert not is_approver("", s, mine)                 # no user, no approval
    no_groups = write_safety(tmp_path, monkeypatch, "approvers: [boss]\n")
    assert not is_approver("alice", no_groups, mine)


# --- reading the header ------------------------------------------------------------------


def test_the_groups_header_is_parsed_safely():
    assert parse_groups(None) == () and parse_groups("") == ()
    assert parse_groups(" A\\One , b\\two,,A\\ONE ") == ("a\\one", "b\\two")
    many = ",".join(f"g{i}" for i in range(MAX_GROUPS + 20))
    assert len(parse_groups(many)) == MAX_GROUPS
    assert parse_groups("x" * (MAX_GROUP_LENGTH + 1) + ",ok") == ("ok",)
    assert parse_groups("x" * MAX_GROUP_LENGTH) == ("x" * MAX_GROUP_LENGTH,)


# --- through the app ---------------------------------------------------------------------


def test_a_member_of_an_approver_group_is_an_approver_when_hosted(tmp_path, monkeypatch):
    write_safety(tmp_path, monkeypatch,
                 f"approvers: [boss]\napprover_groups: ['{APPROVERS}']\n")
    app = hosted_app(tmp_path)
    member = session(app, "alice@example.com", f"WSGRDOM\\Other, {APPROVERS}")
    assert member["can_approve"] is True and member["approver_groups"] == [APPROVERS]
    assert session(app, "alice@example.com", r"WSGRDOM\Other")["can_approve"] is False
    assert session(app, "alice@example.com")["can_approve"] is False       # no header
    assert session(app, "boss@example.com")["can_approve"] is True          # named, no groups


def test_groups_apply_to_the_review_and_sample_screens_too(tmp_path, monkeypatch):
    write_safety(tmp_path, monkeypatch, f"approver_groups: ['{APPROVERS}']\n")
    app = hosted_app(tmp_path)
    with TestClient(app, base_url=BASE) as c:
        page = c.get("/", headers={USER: "alice@example.com", GROUPS: APPROVERS}).text
        token = re.search(r'name="synthgen-token" content="([^"]+)"', page).group(1)
        for groups, expected in ((APPROVERS, True), ("WSGRDOM\\Other", False)):
            headers = {USER: "alice@example.com", GROUPS: groups, "X-Synthgen-Token": token}
            assert c.get("/api/review", headers=headers).json()["can_approve"] is expected
            assert c.get("/api/samples", headers=headers).json()["can_manage"] is expected


def test_without_a_groups_header_option_the_header_is_ignored(tmp_path, monkeypatch):
    write_safety(tmp_path, monkeypatch, f"approver_groups: ['{APPROVERS}']\n")
    app = hosted_app(tmp_path, groups_header=None)
    assert session(app, "alice@example.com", APPROVERS)["can_approve"] is False


def test_a_groups_header_is_ignored_when_not_hosted(tmp_path, monkeypatch):
    write_safety(tmp_path, monkeypatch, f"approver_groups: ['{APPROVERS}']\n")
    app = create_app(tmp_path / "w", port=8765, user="carol")
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        reply = c.get("/api/session", headers={GROUPS: APPROVERS, USER: "carol"}).json()
    assert reply["can_approve"] is False


def test_groups_are_not_part_of_the_session_token(tmp_path, monkeypatch):
    write_safety(tmp_path, monkeypatch, f"approver_groups: ['{APPROVERS}']\n")
    app = hosted_app(tmp_path)
    tokens = []
    with TestClient(app, base_url=BASE) as c:
        for groups in (APPROVERS, "WSGRDOM\\Other", None):
            headers = {USER: "alice@example.com"} | ({GROUPS: groups} if groups else {})
            page = c.get("/", headers=headers).text
            tokens.append(re.search(r'name="synthgen-token" content="([^"]+)"', page).group(1))
    assert len(set(tokens)) == 1


def test_leaving_the_group_takes_effect_on_the_next_request(tmp_path, monkeypatch):
    write_safety(tmp_path, monkeypatch, f"approver_groups: ['{APPROVERS}']\n")
    app = hosted_app(tmp_path)
    assert session(app, "alice@example.com", APPROVERS)["can_approve"] is True
    assert session(app, "alice@example.com", "")["can_approve"] is False


# --- the command line --------------------------------------------------------------------


def test_the_groups_header_option_needs_hosted_mode(capsys):
    assert main(["ui", "--groups-header", "X-Remote-Groups", "--no-browser"]) == 1
    assert "--groups-header only works with --hosted" in capsys.readouterr().err


# --- groups never reach the assistant or the disk -----------------------------------------


def test_the_assistant_and_the_settings_editor_never_see_groups():
    root = Path(__file__).parent.parent / "src" / "synthgen"
    for path in [*(root / "assist").glob("*.py"), root / "ui" / "assist.py",
                 root / "ui" / "configedit.py"]:
        text = path.read_text(encoding="utf-8")
        assert "REQUEST_GROUPS" not in text and "approver_groups" not in text, path.name
        assert "service.groups" not in text and "is_approver" not in text, path.name


def test_groups_are_only_read_from_the_request_in_one_module():
    root = Path(__file__).parent.parent / "src" / "synthgen"
    users = sorted(p.name for p in root.rglob("*.py")
                   if "REQUEST_GROUPS" in p.read_text(encoding="utf-8"))
    assert users == ["security.py", "service.py"]
