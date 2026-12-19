"""Approving (adopting) drafts in the web app: who may, what is checked, what is recorded."""

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthgen.ui.app import create_app

EXAMPLES = Path(__file__).parent.parent / "examples"
TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"


def make_client(tmp_path, user, approvers, monkeypatch):
    base = tmp_path / "safety"
    base.mkdir(exist_ok=True)
    (base / "denylist.txt").write_text("", encoding="utf-8")
    names = ", ".join(approvers)
    (base / "safety.yaml").write_text(f"approvers: [{names}]\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    app = create_app(tmp_path / "workspace", port=8765, token=TOKEN, user=user)
    client = TestClient(app, base_url=HOST)
    client.headers.update({"X-Synthgen-Token": TOKEN})
    return client


@pytest.fixture()
def analyst(tmp_path, monkeypatch):
    with make_client(tmp_path, "alice", ["boss"], monkeypatch) as c:
        data = (EXAMPLES / "patents" / "schema.sql").read_bytes()
        assert c.post("/api/projects", data={"name": "Patents", "description": ""},
                      files={"ddl": ("schema.sql", io.BytesIO(data), "text/plain")}
                      ).status_code == 200
        yield c


@pytest.fixture()
def boss(analyst, tmp_path, monkeypatch):
    """The same workspace, opened by the approver."""
    root = analyst.app.state.service.workspace.root
    app = create_app(root, port=8765, token=TOKEN, user="boss")
    with TestClient(app, base_url=HOST) as c:
        c.headers.update({"X-Synthgen-Token": TOKEN})
        yield c


def make_draft(analyst, volume=7):
    """alice changes the row count of one table in her private draft."""
    cfg = analyst.get("/api/projects/Patents/config/config.yaml").json()
    table = next(iter(cfg["data"]["volumes"]))
    resp = analyst.post("/api/projects/Patents/config/config.yaml/edit", json={"ops": [
        {"op": "set", "path": ["volumes", table], "value": volume}]})
    assert resp.status_code == 200
    return table


def adopt(client, confirm="Patents", anyway=False, user="alice"):
    return client.post(f"/api/review/Patents/{user}/config.yaml/adopt",
                       json={"confirm": confirm, "adopt_anyway": anyway})


# --- who is an approver ---------------------------------------------------------------


def test_the_session_says_who_may_approve(analyst, boss):
    me = analyst.get("/api/session").json()
    assert me["can_approve"] is False and me["approvers"] == ["boss"]
    assert boss.get("/api/session").json()["can_approve"] is True


def test_with_no_approvers_nobody_can_approve_in_the_app(tmp_path, monkeypatch):
    with make_client(tmp_path, "boss", [], monkeypatch) as c:
        assert c.get("/api/session").json()["can_approve"] is False


# --- the queue ------------------------------------------------------------------------


def test_an_approver_sees_everyones_drafts_and_an_analyst_only_their_own(analyst, boss):
    make_draft(analyst)
    mine = analyst.get("/api/review").json()
    assert mine["can_approve"] is False and [e["user"] for e in mine["queue"]] == ["alice"]
    theirs = boss.get("/api/review").json()
    assert theirs["can_approve"] is True and theirs["queue"][0]["user"] == "alice"
    assert theirs["queue"][0]["project"] == "Patents" and theirs["queue"][0]["changed"] is True
    assert theirs["queue"][0]["base"] == "same" and theirs["queue"][0]["mine"] is False


# --- the server refuses non-approvers -------------------------------------------------


def test_a_non_approver_cannot_read_a_review_or_adopt_even_their_own_draft(analyst):
    make_draft(analyst)
    detail = analyst.get("/api/review/Patents/alice/config.yaml")
    assert detail.status_code == 403 and "named approver" in detail.json()["error"]
    resp = adopt(analyst)
    assert resp.status_code == 403
    shared = analyst.app.state.service.workspace.project("Patents").config_path()
    assert "volumes" in shared.read_text(encoding="utf-8")
    assert analyst.get("/api/projects/Patents/config/config.yaml").json()["has_draft"] is True


def test_review_routes_need_the_session_token(analyst, boss):
    make_draft(analyst)
    bare = TestClient(boss.app, base_url=HOST)
    assert bare.post("/api/review/Patents/alice/config.yaml/adopt",
                     json={"confirm": "Patents"}).status_code == 403


# --- reading a draft ------------------------------------------------------------------


def test_the_detail_shows_the_difference_and_whether_it_generates_cleanly(analyst, boss):
    table = make_draft(analyst, volume=6)
    detail = boss.get("/api/review/Patents/alice/config.yaml").json()
    assert f"{table}" in detail["diff"] and detail["diff"].count("\n+") >= 1
    assert detail["problems"] == [] and detail["base"] == "same"
    assert detail["check"]["checked"] is True and detail["check"]["passed"] is True


def test_a_draft_that_does_not_validate_is_shown_but_not_adoptable(analyst, boss):
    make_draft(analyst, volume="many")           # a draft is saved even with problems
    detail = boss.get("/api/review/Patents/alice/config.yaml").json()
    assert detail["problems"] and detail["check"]["checked"] is False
    refused = adopt(boss)
    assert refused.status_code == 400 and "problems" in refused.json()["error"]


# --- adopting -------------------------------------------------------------------------


def test_an_approver_adopts_a_draft_with_a_backup_a_log_line_and_no_draft_left(analyst, boss):
    table = make_draft(analyst, volume=9)
    resp = adopt(boss)
    assert resp.status_code == 200 and resp.json()["adopted"] is True
    project = boss.app.state.service.workspace.project("Patents")
    assert f"{table}: 9" in project.config_path().read_text(encoding="utf-8")
    assert list(project.path.glob("config.yaml.bak-*"))
    entry = project.adoptions()[0]
    assert entry["adopted_by"] == "boss" and entry["draft_of"] == "alice"
    assert not project.has_draft("alice", "config.yaml")
    assert boss.get("/api/review").json()["queue"] == []


def test_adopting_needs_the_project_name_typed(analyst, boss):
    make_draft(analyst)
    wrong = adopt(boss, confirm="patents")
    assert wrong.status_code == 400 and "exact name" in wrong.json()["error"]
    assert boss.get("/api/review").json()["queue"]            # still waiting


def test_a_draft_over_a_changed_shared_config_needs_adopt_anyway(analyst, boss):
    make_draft(analyst, volume=8)
    project = boss.app.state.service.workspace.project("Patents")
    shared = project.config_path()
    shared.write_text(shared.read_text(encoding="utf-8") + "\n# adopted by someone else\n",
                      encoding="utf-8")
    assert boss.get("/api/review").json()["queue"][0]["base"] == "changed"
    held = adopt(boss)
    assert held.status_code == 409 and "undo someone else" in held.json()["error"]
    assert adopt(boss, anyway=True).status_code == 200
    assert project.adoptions()[0]["base"] == "changed"


def test_an_unknown_draft_is_a_404(boss):
    assert boss.get("/api/review/Patents/nobody/config.yaml").status_code == 404
    assert adopt(boss, user="bad%20name").status_code == 404


def test_the_approver_list_is_validated_and_matches_names_exactly(tmp_path, monkeypatch):
    from synthgen.safety import SafetyError, is_approver, load_safety

    def settings(text):
        base = tmp_path / "s"
        base.mkdir(exist_ok=True)
        (base / "denylist.txt").write_text("", encoding="utf-8")
        (base / "safety.yaml").write_text(text, encoding="utf-8")
        monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
        return load_safety()

    ok = settings("approvers: [Boss, carol]\n")
    assert is_approver("boss", ok) and is_approver("CAROL", ok) and not is_approver("bos", ok)
    assert not is_approver("", ok) and not is_approver("alice", settings("approvers: []\n"))
    with pytest.raises(SafetyError, match="list of user names"):
        settings("approvers: boss\n")
    with pytest.raises(SafetyError, match="wildcard"):
        settings("approvers: ['b*']\n")
