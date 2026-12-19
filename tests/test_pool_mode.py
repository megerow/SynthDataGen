import json
import textwrap
from pathlib import Path

import pytest

from synthgen.audit import build_manifest
from synthgen.cli import main
from synthgen.config import check_config, load_config
from synthgen.engine import GenerationError, generate_dataset
from synthgen.pools import providers
from synthgen.pools.builder import build_pool
from synthgen.pools.providers import Provider, ProviderInfo
from synthgen.pools.spec import load_pool_spec
from synthgen.pools.store import approve_pool, save_pool
from synthgen.safety import load_safety
from synthgen.validators import run_validators

ITEMS = [f"Advising invented client number {w} on a fictional matter of kind {k}."
         for w, k in zip(["alpha", "beta", "gamma", "delta", "epsilon", "zeta"],
                         ["one", "two", "three", "four", "five", "six"], strict=True)]


class FakeProvider(Provider):
    def __init__(self, replies):
        self.replies = list(replies)

    def info(self):
        return ProviderInfo("ollama", "llama3:8b", "127.0.0.1", model_digest="sha256:abc")

    def complete(self, prompt, *, max_tokens=1024, temperature=None):
        return self.replies.pop(0)


def make_project(tmp_path, pool_mode=True):
    (tmp_path / "s.sql").write_text(
        "CREATE TABLE notes (id INT NOT NULL PRIMARY KEY, body NVARCHAR(200) NULL);")
    gen = ("{generator: text, mode: pool, pool: notes}" if pool_mode
           else "{generator: text, template: generic}")
    (tmp_path / "c.yaml").write_text(textwrap.dedent(f"""\
        version: 1
        seed: 9
        schema: {{ddl: s.sql}}
        volumes: {{notes: 50}}
        tables: {{notes: {{columns: {{body: {gen}}}}}}}
        """), encoding="utf-8")
    seeds = tmp_path / "pools" / "seeds"
    seeds.mkdir(parents=True)
    seed_lines = ["# fabricated: true", "Advising a pretend client on an invented matter."]
    (seeds / "n.txt").write_text("\n".join(seed_lines) + "\n", encoding="utf-8")
    (tmp_path / "pools" / "notes.pool.yaml").write_text(textwrap.dedent("""\
        name: notes
        provider: ollama
        model: llama3:8b
        items: 6
        per_request: 6
        min_length: 20
        seed_file: seeds/n.txt
        instruction: Write short notes about fictional legal matters for a fictional firm.
        """), encoding="utf-8")
    return tmp_path


def build_and_approve(tmp_path, reviewer="R. Reviewer"):
    safety = load_safety()
    spec = load_pool_spec(tmp_path / "pools" / "notes.pool.yaml", safety)
    pool = build_pool(spec, FakeProvider(["\n".join(ITEMS)]), safety)
    path = save_pool(pool, tmp_path / "pools")
    if reviewer:
        approve_pool(path, reviewer, safety, note="sampled all items")
    return pool, path


def test_unapproved_pool_is_rejected_by_validate_config(tmp_path):
    make_project(tmp_path)
    _, issues = check_config(tmp_path / "c.yaml")
    assert any("not approved" in i.message and i.severity == "error" for i in issues)


def test_pool_mode_generates_only_pool_items_and_records_provenance(tmp_path):
    make_project(tmp_path)
    pool, _ = build_and_approve(tmp_path)
    config = load_config(tmp_path / "c.yaml")
    ds = generate_dataset(config)
    bodies = {r["body"] for r in ds.tables["notes"].rows}
    assert bodies <= set(ITEMS) and len(bodies) > 1
    assert ds.pools[0]["sha256"] == pool.sha256
    assert ds.pools[0]["approved_by"] == "R. Reviewer"
    assert ds.pools[0]["model_digest"] == "sha256:abc"
    manifest = build_manifest(ds, run_validators(ds, load_safety()), load_safety())
    assert manifest["pools"][0]["name"] == "notes"


def test_pool_mode_is_deterministic(tmp_path):
    make_project(tmp_path)
    build_and_approve(tmp_path)
    config = load_config(tmp_path / "c.yaml")
    a, b = generate_dataset(config), generate_dataset(config)
    assert a.tables["notes"].rows == b.tables["notes"].rows


def test_edited_pool_file_stops_generation(tmp_path):
    make_project(tmp_path)
    _, path = build_and_approve(tmp_path)
    config = load_config(tmp_path / "c.yaml")
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["items"][0] = "A sneaky replacement item that was never reviewed by anyone."
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(GenerationError, match="edited after it was built"):
        generate_dataset(config)


def test_pool_provenance_validator_flags_a_pool_changed_after_generation(tmp_path):
    make_project(tmp_path)
    _, path = build_and_approve(tmp_path)
    ds = generate_dataset(load_config(tmp_path / "c.yaml"))
    assert run_validators(ds, load_safety()).passed
    path.unlink()
    report = run_validators(ds, load_safety())
    assert not report.passed and report.summary()["pools"]["errors"] == 1


def test_pool_items_that_become_denylisted_stop_generation(tmp_path):
    make_project(tmp_path)
    build_and_approve(tmp_path)
    deny = tmp_path / "deny.txt"
    deny.write_text("epsilon\n", encoding="utf-8")
    (tmp_path / "c.yaml").write_text(
        (tmp_path / "c.yaml").read_text(encoding="utf-8")
        + "safety: {extra_denylist_files: [deny.txt]}\n", encoding="utf-8")
    with pytest.raises(GenerationError, match="now matches the safety checks"):
        generate_dataset(load_config(tmp_path / "c.yaml"))


# --- CLI ----------------------------------------------------------------------------


def run_cli(args, capsys):
    code = main(args)
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_build_show_approve_list_roundtrip(tmp_path, capsys, monkeypatch):
    make_project(tmp_path)
    monkeypatch.setattr(providers, "create_provider",
                        lambda *a, **k: FakeProvider(["\n".join(ITEMS)]))
    spec = str(tmp_path / "pools" / "notes.pool.yaml")
    code, out, _ = run_cli(["pool", "build", spec], capsys)
    assert code == 0 and "built 6 items" in out and "NOT YET USABLE" in out
    pool_file = next((tmp_path / "pools").glob("*.pool.json"))

    code, out, _ = run_cli(["pool", "list", str(tmp_path / "pools")], capsys)
    assert "not approved" in out
    code, out, _ = run_cli(["pool", "show", str(pool_file), "-n", "2"], capsys)
    assert out.count("- Advising") == 2 and "(2 of 6 items" in out
    code, out, _ = run_cli(["pool", "approve", str(pool_file), "--by", "R. Reviewer"], capsys)
    assert code == 0 and "approved" in out
    code, out, _ = run_cli(["pool", "list", str(tmp_path / "pools")], capsys)
    assert "approved by R. Reviewer" in out
    assert main(["validate-config", str(tmp_path / "c.yaml")]) == 0


def test_cli_reports_errors_without_tracebacks(tmp_path, capsys):
    make_project(tmp_path)
    code, _, err = run_cli(["pool", "build", str(tmp_path / "missing.yaml")], capsys)
    assert code == 1 and err.startswith("error: cannot read pool spec")
    code, _, err = run_cli(["pool", "approve", str(tmp_path / "x.pool.json"), "--by", "R"], capsys)
    assert code == 1 and "not a readable pool file" in err
    assert main(["pool"]) == 2


def test_cli_build_surfaces_missing_credentials(tmp_path, capsys, monkeypatch):
    make_project(tmp_path)
    spec = tmp_path / "pools" / "notes.pool.yaml"
    text = spec.read_text(encoding="utf-8").replace("provider: ollama", "provider: anthropic")
    spec.write_text(text, encoding="utf-8")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    code, _, err = run_cli(["pool", "build", str(spec)], capsys)
    assert code == 1 and "ANTHROPIC_API_KEY is not set" in err


def test_cli_has_no_credential_flags():
    from synthgen.cli import build_parser

    parser = build_parser()
    pool = parser._subparsers._group_actions[0].choices["pool"]  # noqa: SLF001
    text = pool.format_help()
    for sub in pool._subparsers._group_actions[0].choices.values():  # noqa: SLF001
        text += sub.format_help()
    for word in ("key", "token", "password", "secret"):
        assert word not in text.lower()


def test_example_project_loads_pool_specs_from_its_directory():
    example = Path(__file__).parent.parent / "examples" / "legal_schema"
    assert (example / "pools" / "matter_descriptions.pool.yaml").is_file()
