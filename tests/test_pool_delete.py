"""Deleting a text pool: store functions and the CLI (the web tests are in test_ui_pools)."""

import pytest

from synthgen.pools.store import (
    PoolError,
    approve_pool,
    delete_blockers,
    delete_pool,
    make_pool,
    pool_references,
    read_registry,
    save_pool,
)
from synthgen.safety import load_safety

PROV = {"provider": "ollama", "model": "llama3:8b"}


def built(tmp_path, name="notes", items=("one fictional note", "two fictional notes"),
          approve=True):
    pool = make_pool(name, list(items), PROV)
    path = save_pool(pool, tmp_path)
    if approve:
        approve_pool(path, "reviewer", load_safety(), "read it")
    return path


def config(pool="notes", mode="pool"):
    return (f"version: 1\ntables:\n  notes:\n    columns:\n"
            f"      body: {{generator: text, mode: {mode}, pool: {pool}}}\n")


def test_delete_approved_removes_file_and_entry(tmp_path):
    path = built(tmp_path)
    result = delete_pool(path)
    assert (result.name, result.approval_removed) == ("notes", True)
    assert not path.exists()
    assert read_registry(tmp_path) == {}


def test_delete_unapproved_leaves_registry_alone(tmp_path):
    other = built(tmp_path, name="other")
    path = built(tmp_path, approve=False)
    result = delete_pool(path)
    assert result.approval_removed is False
    assert not path.exists() and other.exists()
    assert set(read_registry(tmp_path)) == {"other"}


def test_delete_one_version_keeps_the_approved_other(tmp_path):
    approved = built(tmp_path, items=("one fictional note", "two fictional notes"))
    older = built(tmp_path, items=("a different fictional note",), approve=False)
    assert approved != older
    delete_pool(older)
    assert approved.exists()
    assert "notes" in read_registry(tmp_path)


def test_delete_damaged_pool(tmp_path):
    path = built(tmp_path)
    path.write_text("{ not json", encoding="utf-8")
    assert delete_pool(path).approval_removed is True
    assert not path.exists()


def test_delete_missing_or_misnamed_file(tmp_path):
    with pytest.raises(PoolError, match="does not exist"):
        delete_pool(tmp_path / "notes.0123456789ab.pool.json")
    stray = tmp_path / "readme.txt"
    stray.write_text("x")
    with pytest.raises(PoolError, match="not a pool file"):
        delete_pool(stray)
    assert stray.exists()


def test_bad_registry_changes_nothing(tmp_path):
    path = built(tmp_path)
    (tmp_path / "approved.yaml").write_text("pools: [1]", encoding="utf-8")
    with pytest.raises(PoolError):
        delete_pool(path)
    assert path.exists()


def test_pool_references(tmp_path):
    texts = {"a.yaml": config(), "b.yaml": config(pool="other"),
             "c.yaml": config(mode="template"), "d.yaml": ": : not yaml [", "e.yaml": "tables: 3"}
    assert pool_references(texts, "notes") == ["a.yaml"]
    assert pool_references(texts, "other") == ["b.yaml"]
    assert pool_references({}, "notes") == []


def test_blockers_only_for_the_approved_version(tmp_path):
    approved = built(tmp_path)
    older = built(tmp_path, items=("a different fictional note",), approve=False)
    texts = {"a.yaml": config()}
    assert delete_blockers(approved, texts) == ["a.yaml"]
    assert delete_blockers(older, texts) == []
    assert delete_blockers(approved, {"a.yaml": config(pool="other")}) == []


# --- CLI ----------------------------------------------------------------------------


def cli_project(tmp_path, uses_pool=True):
    pools = tmp_path / "pools"
    pools.mkdir()
    if uses_pool:
        (tmp_path / "c.yaml").write_text(config(), encoding="utf-8")
    return built(pools)


def run_cli(args, capsys):
    from synthgen.cli import main

    code = main(args)
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_delete_with_yes(tmp_path, capsys):
    path = cli_project(tmp_path, uses_pool=False)
    code, out, _ = run_cli(["pool", "delete", str(path), "--yes"], capsys)
    assert code == 0 and "deleted" in out and "its approval" in out
    assert not path.exists() and read_registry(path.parent) == {}


def test_cli_delete_asks_first(tmp_path, capsys, monkeypatch):
    path = cli_project(tmp_path, uses_pool=False)
    monkeypatch.setattr("builtins.input", lambda _prompt: "n")
    code, out, _ = run_cli(["pool", "delete", str(path)], capsys)
    assert code == 1 and "nothing was deleted" in out and path.exists()
    monkeypatch.setattr("builtins.input", lambda _prompt: "y")
    code, out, _ = run_cli(["pool", "delete", str(path)], capsys)
    assert code == 0 and not path.exists()


def test_cli_delete_refuses_without_a_terminal(tmp_path, capsys, monkeypatch):
    path = cli_project(tmp_path, uses_pool=False)

    def no_input(_prompt):
        raise EOFError

    monkeypatch.setattr("builtins.input", no_input)
    code, _, err = run_cli(["pool", "delete", str(path)], capsys)
    assert code == 1 and "use --yes" in err and path.exists()


def test_cli_delete_blocked_by_a_config(tmp_path, capsys):
    path = cli_project(tmp_path)
    code, _, err = run_cli(["pool", "delete", str(path), "--yes"], capsys)
    assert code == 1 and "in use by c.yaml" in err
    assert path.exists() and "notes" in read_registry(path.parent)


def test_cli_delete_project_dir_option(tmp_path, capsys):
    path = cli_project(tmp_path)
    elsewhere = tmp_path / "other"
    elsewhere.mkdir()
    code, _, _ = run_cli(["pool", "delete", str(path), "--yes", "--project-dir", str(elsewhere)],
                         capsys)
    assert code == 0 and not path.exists()


def test_cli_delete_missing_file(tmp_path, capsys):
    code, _, err = run_cli(["pool", "delete", str(tmp_path / "notes.0123456789ab.pool.json"),
                            "--yes"], capsys)
    assert code == 1 and "does not exist" in err
