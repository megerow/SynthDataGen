"""The example-query routes: list, get, check, add, change, delete. Refusals write nothing, a stale
version is a conflict, removed pairs are kept aside, and the log holds no question or SQL."""

import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthgen.ui.app import create_app
from synthgen.workspace import Workspace

LEGAL = Path(__file__).parent.parent / "examples" / "legal_schema"
TOKEN = "test-token-123"
HOST = "http://127.0.0.1:8765"
BASE = "/api/projects/Legal/queries"
QUESTION = "How many clients does each status have?"
SQL = "SELECT status, COUNT(*) AS clients FROM clients GROUP BY status"


@pytest.fixture()
def ws(tmp_path):
    return tmp_path / "workspace"


@pytest.fixture()
def client(ws):
    app = create_app(ws, port=8765, token=TOKEN, user="alice")
    with TestClient(app, base_url=HOST, headers={"X-Synthgen-Token": TOKEN}) as c:
        reply = c.post("/api/projects", data={"name": "Legal", "description": "d"},
                       files={"ddl": ("schema.sql", io.BytesIO((LEGAL / "schema.sql").read_bytes()),
                                      "text/plain")})
        assert reply.status_code == 200, reply.text
        yield c


def folder(ws) -> Path:
    return Workspace(ws).project("Legal").path / "queries"


def log_text(ws) -> str:
    path = Workspace(ws).project("Legal").path / "queries-audit.log"
    return path.read_text(encoding="utf-8") if path.exists() else ""


def new(client, name="clients_by_status", **over):
    body = {"name": name, "question": QUESTION, "sql": SQL, "dialect": "tsql",
            "note": "Every status is shown.", "confirm_fictional": True, **over}
    return client.post(BASE, json=body)


def test_add_list_get_change_and_delete(client, ws):
    assert client.get(BASE).json()["pairs"] == []
    reply = new(client)
    assert reply.status_code == 200, reply.text
    assert reply.json()["tables"] == ["clients"]
    assert (folder(ws) / "clients_by_status.sql").read_text(encoding="utf-8") == (
        f"-- question: {QUESTION}\n-- dialect: tsql\n-- note: Every status is shown.\n{SQL}\n")
    [row] = client.get(BASE).json()["pairs"]
    assert row["name"] == "clients_by_status" and row["problem"] is None
    pair = client.get(f"{BASE}/clients_by_status").json()
    assert (pair["question"], pair["sql"], pair["note"]) == (QUESTION, SQL,
                                                             "Every status is shown.")
    changed = client.put(f"{BASE}/clients_by_status", json={
        "question": QUESTION, "sql": SQL + " ORDER BY status", "dialect": "tsql",
        "base_sha256": pair["sha256"], "confirm_fictional": True})
    assert changed.status_code == 200, changed.text
    assert client.get(f"{BASE}/clients_by_status").json()["note"] == ""
    assert client.delete(f"{BASE}/clients_by_status").json() == {"removed": "clients_by_status"}
    assert client.get(BASE).json()["pairs"] == []
    kept = sorted(p.name for p in (folder(ws) / ".removed").iterdir())
    assert len(kept) == 2 and all(k.startswith("clients_by_status.sql.") for k in kept)
    records = [json.loads(line) for line in log_text(ws).splitlines()]
    assert [r["action"] for r in records] == ["added", "replaced", "removed"]
    assert all(r["by"] == "alice" for r in records)


def test_the_log_never_holds_the_question_or_the_sql(client, ws):
    new(client)
    text = log_text(ws)
    assert text and QUESTION not in text and "SELECT" not in text and "GROUP BY" not in text
    assert "Every status is shown" not in text


def test_check_does_not_save(client, ws):
    good = client.post(f"{BASE}/check", json={"question": QUESTION, "sql": SQL}).json()
    assert good == {"ok": True, "problem": None, "tables": ["clients"]}
    bad = client.post(f"{BASE}/check", json={"question": QUESTION,
                                             "sql": "SELECT * FROM nowhere"}).json()
    assert bad["ok"] is False and "nowhere" in bad["problem"]
    assert not folder(ws).exists() and not log_text(ws)


@pytest.mark.parametrize("over, words", [
    ({"confirm_fictional": False}, "fictional"),
    ({"sql": "DELETE FROM clients"}, "read-only"),
    ({"sql": "SELECT * FROM nowhere"}, "does not have"),
    ({"question": ""}, "no question"),
    ({"dialect": "oracle"}, "dialect"),
    ({"name": "../escape"}, "name"),
    ({"sql": "-- question: other\nSELECT 1"}, "comment line"),
    ({"extra": {"author": "x"}}, "extra fields"),
    ({"note": "Ask jane.roe@realfirm.com"}, "blocked-terms"),
])
def test_refusals_write_nothing(client, ws, over, words):
    reply = new(client, **over)
    assert reply.status_code == 400 and words in reply.json()["error"], reply.text
    assert "jane" not in reply.text
    assert not folder(ws).exists() or not list(folder(ws).glob("*.sql"))
    assert not log_text(ws)


def test_a_taken_name_and_a_stale_version_are_conflicts(client, ws):
    new(client)
    assert new(client).status_code == 409
    old = client.get(f"{BASE}/clients_by_status").json()["sha256"]
    (folder(ws) / "clients_by_status.sql").write_text(
        f"-- question: {QUESTION} (edited)\n{SQL}\n", encoding="utf-8")   # someone else
    stale = client.put(f"{BASE}/clients_by_status", json={
        "question": QUESTION, "sql": SQL, "base_sha256": old, "confirm_fictional": True})
    assert stale.status_code == 409 and "Nothing was saved" in stale.json()["error"]
    assert "(edited)" in (folder(ws) / "clients_by_status.sql").read_text(encoding="utf-8")
    assert client.delete(f"{BASE}/clients_by_status?base_sha256={old}").status_code == 409
    assert (folder(ws) / "clients_by_status.sql").exists()


def test_missing_pairs_are_not_found(client):
    assert client.get(f"{BASE}/nope").status_code == 404
    assert client.delete(f"{BASE}/nope").status_code == 404
    assert client.put(f"{BASE}/nope", json={"question": "Q?", "sql": SQL, "base_sha256": "x",
                                            "confirm_fictional": True}).status_code == 404


def test_a_pair_saved_outside_the_app_is_listed_with_its_problem(client, ws):
    folder(ws).mkdir()
    (folder(ws) / "broken.sql").write_text("-- question: Q?\nSELECT * FROM nowhere\n",
                                           encoding="utf-8")
    (folder(ws) / "leaky.sql").write_text("-- question: Ask jane.roe@realfirm.com\nSELECT 1\n",
                                          encoding="utf-8")
    rows = {r["name"]: r for r in client.get(BASE).json()["pairs"]}
    assert "does not have" in rows["broken"]["problem"] and rows["broken"]["question"] is None
    assert "blocked-terms" in rows["leaky"]["problem"]
    assert client.get(f"{BASE}/broken").json()["problem"]
    hidden = client.get(f"{BASE}/leaky")
    assert hidden.status_code == 400 and "jane" not in hidden.text


def test_the_legal_examples_are_listed_and_kept_on_edit(client, ws):
    folder(ws).mkdir()
    for path in (LEGAL / "queries").glob("*.sql"):
        (folder(ws) / path.name).write_bytes(path.read_bytes())
    rows = client.get(BASE).json()["pairs"]
    assert len(rows) == 3 and all(r["problem"] is None for r in rows)
    name = "open_matters_by_practice_group"
    before = (folder(ws) / f"{name}.sql").read_bytes()
    pair = client.get(f"{BASE}/{name}").json()
    body = {k: pair[k] for k in ("question", "sql", "dialect", "note", "extra")}
    reply = client.put(f"{BASE}/{name}", json={**body, "base_sha256": pair["sha256"],
                                               "confirm_fictional": True})
    assert reply.status_code == 200 and (folder(ws) / f"{name}.sql").read_bytes() == before


def test_the_routes_need_the_session_token(ws):
    app = create_app(ws, port=8765, token=TOKEN, user="alice")
    with TestClient(app, base_url=HOST) as anonymous:
        assert anonymous.post(BASE, json={"name": "x"}).status_code in (401, 403)
