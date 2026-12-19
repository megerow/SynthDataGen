"""Hosted mode: a shared copy behind a sign-in platform that names the user in a header."""

import io
import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthgen.ui.app import create_app
from synthgen.ui.security import HostedSettings, normalise_identity

EXAMPLES = Path(__file__).parent.parent / "examples"
PATENTS_DDL = EXAMPLES / "patents" / "schema.sql"
PUBLIC = "synthgen.example.test"
BASE = f"https://{PUBLIC}"
HEADER = "X-MS-CLIENT-PRINCIPAL-NAME"


@pytest.fixture()
def app(tmp_path):
    return create_app(tmp_path / "workspace", port=8765, hosted=HostedSettings(PUBLIC))


class Person:
    """A signed-in browser: identity header added by 'the platform', token read from the page."""

    def __init__(self, app, address):
        self.client = TestClient(app, base_url=BASE, headers={HEADER: address})
        page = self.client.get("/").text
        self.token = re.search(r'name="synthgen-token" content="([^"]+)"', page).group(1)
        self.client.headers["X-Synthgen-Token"] = self.token

    def __getattr__(self, name):
        return getattr(self.client, name)


@pytest.fixture()
def alice(app):
    return Person(app, "Alice.Smith@example.com")


@pytest.fixture()
def bob(app):
    return Person(app, "bob@example.com")


def upload(person, name="Patents"):
    return person.post("/api/projects", data={"name": name, "description": "demo"},
                       files={"ddl": ("schema.sql", io.BytesIO(PATENTS_DDL.read_bytes()),
                                      "text/plain")})


def wait(person, run_id, timeout=180):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = person.get(f"/api/runs/{run_id}").json()
        if body["status"] not in {"running", "cancelling"}:
            return body
        time.sleep(0.3)
    raise AssertionError("run did not finish")


# --- who is asking --------------------------------


@pytest.mark.parametrize("raw, rule, name", [
    ("Alice.Smith@example.com", "local-part", "alice.smith"),
    ("alice.smith@example.com", "full", "alice.smith_example.com"),
    ("  bob@example.com ", "local-part", "bob"),
    ("jo_example.com#EXT#@tenant.onmicrosoft.com", "local-part", "jo_example.com"),
    ("../../etc@example.com", "local-part", "_.._etc"),
    ("..@example.com", "local-part", ""),
    ("@example.com", "local-part", ""),
    ("", "local-part", ""),
    (None, "local-part", ""),
])
def test_the_user_name_comes_from_the_identity_and_is_safe_as_a_folder_name(raw, rule, name):
    assert normalise_identity(raw, rule) == name


def test_a_hosted_app_names_the_signed_in_user_on_every_request(app):
    alice = Person(app, "Alice.Smith@example.com")
    assert alice.get("/api/session").json()["user"] == "alice.smith"
    assert Person(app, "bob@example.com").get("/api/session").json()["user"] == "bob"


def test_a_request_with_no_identity_is_refused(app):
    anonymous = TestClient(app, base_url=BASE)
    assert anonymous.get("/api/session").status_code == 401
    assert anonymous.get("/").status_code == 401
    assert anonymous.get("/api/session", headers={HEADER: " "}).status_code == 401


def test_the_app_only_answers_to_its_own_public_host(app):
    wrong = TestClient(app, base_url="https://evil.example.test", headers={HEADER: "a@example.com"})
    assert wrong.get("/api/session").status_code == 403


def test_the_identity_header_is_configurable(tmp_path):
    app = create_app(tmp_path / "w", hosted=HostedSettings(PUBLIC, user_header="x-forwarded-user"))
    c = TestClient(app, base_url=BASE)
    assert c.get("/api/session", headers={HEADER: "a@example.com"}).status_code == 401
    forwarded = c.get("/api/session", headers={"X-Forwarded-User": "a@example.com"})
    assert forwarded.json()["user"] == "a"


def test_hosted_settings_are_checked():
    with pytest.raises(ValueError):
        HostedSettings("")
    with pytest.raises(ValueError):
        HostedSettings("https://x.example.test/")
    with pytest.raises(ValueError):
        HostedSettings(PUBLIC, user_rule="nonsense")


# --- the browser protections still hold over https --------------------------------


def test_saves_need_the_signed_in_users_own_token_and_this_sites_https_origin(app, alice, bob):
    assert upload(alice).status_code == 200
    with_alices = {"X-Synthgen-Token": alice.token}
    # bob presenting alice's page token is refused; his own works
    assert bob.post("/api/projects/Patents/config/config.yaml/edit", json={"ops": []},
                    headers=with_alices).status_code == 403
    assert alice.token != bob.token
    assert alice.post("/api/projects/Patents/config/config.yaml/edit", json={"ops": []},
                      headers={"Origin": BASE}).status_code == 200
    assert alice.post("/api/projects/Patents/config/config.yaml/edit", json={"ops": []},
                      headers={"Origin": "https://evil.example.test"}).status_code == 403
    assert alice.post("/api/projects/Patents/config/config.yaml/edit", json={"ops": []},
                      headers={"Origin": f"http://{PUBLIC}"}).status_code == 403


def test_a_token_from_another_run_of_the_server_does_not_work(tmp_path, alice):
    other = create_app(tmp_path / "w2", hosted=HostedSettings(PUBLIC))
    stale = TestClient(other, base_url=BASE, headers={HEADER: "Alice.Smith@example.com",
                                                      "X-Synthgen-Token": alice.token})
    assert stale.post("/api/projects", data={"name": "X"}).status_code == 403


# --- people do not see each other's work --------------------------------


def test_two_people_keep_separate_drafts_but_share_projects(alice, bob):
    assert upload(alice).status_code == 200
    assert [p["name"] for p in bob.get("/api/projects").json()] == ["Patents"]   # any project
    alice.post("/api/projects/Patents/config/config.yaml/edit",
               json={"ops": [{"op": "set", "path": ["seed"], "value": 111}]})
    assert alice.get("/api/projects/Patents/config/config.yaml").json()["data"]["seed"] == 111
    assert bob.get("/api/projects/Patents/config/config.yaml").json()["data"]["seed"] != 111


def test_a_run_belongs_to_the_person_who_started_it(alice, bob):
    upload(alice)
    started = alice.post("/api/runs", json={"project": "Patents", "action": "generate",
                                            "formats": ["csv"]})
    assert started.status_code == 200, started.text
    run_id = started.json()["id"]
    assert wait(alice, run_id)["status"] == "succeeded"

    for method, path in [("get", f"/api/runs/{run_id}"),
                         ("post", f"/api/runs/{run_id}/cancel"),
                         ("get", f"/api/runs/{run_id}/download"),
                         ("get", f"/api/runs/{run_id}/files/data/csv/applications.csv")]:
        assert getattr(bob, method)(path).status_code == 404, path
    assert alice.get(f"/api/runs/{run_id}/files/data/csv/applications.csv").status_code == 200
    assert [r["id"] for r in alice.get("/api/projects/Patents/runs").json()] == [run_id]
    assert bob.get("/api/projects/Patents/runs").json() == []
    assert (Path(alice.get("/api/session").json()["workspace"]) / "Patents" / "runs"
            / "alice.smith" / run_id).is_dir()


def test_only_a_named_approver_can_approve_and_the_name_is_the_hosted_one(
        tmp_path, monkeypatch, app):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text('approvers: ["alice.smith"]\n', encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    assert Person(app, "Alice.Smith@example.com").get("/api/session").json()["can_approve"] is True
    assert Person(app, "bob@example.com").get("/api/session").json()["can_approve"] is False


# --- local mode is untouched --------------------------------


def test_without_hosted_mode_the_header_means_nothing(tmp_path):
    app = create_app(tmp_path / "w", port=8765, user="carol")
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        reply = c.get("/api/session", headers={HEADER: "mallory@example.com"})
        assert reply.json()["user"] == "carol"
