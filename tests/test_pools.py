import json
import textwrap
from pathlib import Path

import pytest

from synthgen.pools.builder import (
    PoolBuildError,
    build_pool,
    build_prompt,
    parse_items,
    prompt_template_hash,
)
from synthgen.pools.providers import Provider, ProviderError, ProviderInfo
from synthgen.pools.spec import PoolSpecError, load_pool_spec
from synthgen.pools.store import (
    PoolError,
    approve_pool,
    load_approved_pool,
    load_pool,
    lookup_approved,
    make_pool,
    read_registry,
    save_pool,
)
from synthgen.safety import load_safety


class FakeProvider(Provider):
    def __init__(self, replies, digest="sha256:feed"):
        self.replies = list(replies)
        self.prompts = []
        self.digest = digest

    def info(self):
        return ProviderInfo("ollama", "llama3:8b", "127.0.0.1", model_digest=self.digest)

    def complete(self, prompt, *, max_tokens=1024, temperature=None):
        self.prompts.append(prompt)
        if not self.replies:
            raise ProviderError("no more replies")
        return self.replies.pop(0)


def reply(*items):
    return "\n".join(items)


def project(tmp_path, seeds=None, spec_extra="", seed_name="seeds/s.txt"):
    (tmp_path / "seeds").mkdir(exist_ok=True)
    if seeds is None:
        seeds = "# fabricated: true\nAdvising Quillfeather Ltd on a fictional merger.\n" \
                "Representing Dorvane Works in an invented dispute.\n"
    (tmp_path / "seeds" / "s.txt").write_text(seeds, encoding="utf-8")
    spec = tmp_path / "pool.yaml"
    spec.write_text(textwrap.dedent(f"""\
        name: matter_text
        provider: ollama
        model: llama3:8b
        items: 4
        per_request: 3
        min_length: 10
        seed_file: {seed_name}
        instruction: Write short descriptions of legal matters for a fictional firm.
        """) + spec_extra, encoding="utf-8")
    return spec


GOOD = ["Advising Fenwick Barrowby on an invented licensing question.",
        "Representing Tarnmoor Group in a made-up supply dispute.",
        "Counseling Elbright Labs about a fictional data matter.",
        "Acting for Marlow Freight on a pretend lease negotiation.",
        "Advising Selwick Media on a hypothetical financing round."]


# --- seed guard ---------------------------------------------------------------


def test_valid_spec_loads(tmp_path):
    spec = load_pool_spec(project(tmp_path), load_safety())
    assert spec.name == "matter_text" and spec.items == 4 and len(spec.seeds) == 2
    assert len(spec.seed_sha256) == 64 and len(spec.spec_sha256) == 64


def test_seed_file_must_declare_it_is_fabricated(tmp_path):
    spec = project(tmp_path, seeds="Advising Someone on something.\n")
    with pytest.raises(PoolSpecError, match="fabricated: true"):
        load_pool_spec(spec, load_safety())


@pytest.mark.parametrize("name", ["../outside.txt", "seeds/../../outside.txt"])
def test_seed_file_cannot_escape_the_project(tmp_path, name):
    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    (tmp_path / "outside.txt").write_text("# fabricated: true\nx y z\n", encoding="utf-8")
    spec = project(project_dir, seed_name=name)
    with pytest.raises(PoolSpecError, match="inside the project"):
        load_pool_spec(spec, load_safety())


def test_absolute_seed_path_is_refused(tmp_path):
    other = tmp_path / "abs.txt"
    other.write_text("# fabricated: true\nx y z\n", encoding="utf-8")
    spec = project(tmp_path, seed_name=str(other))
    with pytest.raises(PoolSpecError, match="relative path"):
        load_pool_spec(spec, load_safety())


def test_seed_file_type_size_and_existence(tmp_path):
    with pytest.raises(PoolSpecError, match="not found"):
        load_pool_spec(project(tmp_path, seed_name="seeds/missing.txt"), load_safety())
    big = tmp_path / "seeds" / "big.txt"
    (tmp_path / "seeds").mkdir(exist_ok=True)
    big.write_text("# fabricated: true\n" + "x " * 40000, encoding="utf-8")
    with pytest.raises(PoolSpecError, match="larger than"):
        load_pool_spec(project(tmp_path, seed_name="seeds/big.txt"), load_safety())
    with pytest.raises(PoolSpecError, match=r"\.txt"):
        load_pool_spec(project(tmp_path, seed_name="seeds/s.csv"), load_safety())


def test_seeds_that_match_the_denylist_or_builtin_checks_are_refused(tmp_path):
    deny = tmp_path / "deny.txt"
    deny.write_text("Quillfeather\n", encoding="utf-8")
    safety = load_safety([deny])
    with pytest.raises(PoolSpecError) as exc:
        load_pool_spec(project(tmp_path), safety)
    assert "deny.txt:1" in str(exc.value) and "Quillfeather" not in str(exc.value)

    realistic = "# fabricated: true\nContact jo@realfirm.com about the matter.\n"
    with pytest.raises(PoolSpecError, match="email-domain"):
        load_pool_spec(project(tmp_path, seeds=realistic), load_safety())


@pytest.mark.parametrize("extra", ["bogus: 1\n", "provider_options: {a: 1}\n"])
def test_spec_schema_is_strict(tmp_path, extra):
    with pytest.raises(PoolSpecError):
        load_pool_spec(project(tmp_path, spec_extra=extra), load_safety())


def test_unknown_provider_in_spec_is_rejected(tmp_path):
    spec = project(tmp_path)
    text = spec.read_text(encoding="utf-8").replace("provider: ollama", "provider: openai")
    spec.write_text(text, encoding="utf-8")
    with pytest.raises(PoolSpecError, match="openai"):
        load_pool_spec(spec, load_safety())


# --- prompt and parsing ---------------------------------------------------------


def test_parse_items_strips_numbering_bullets_quotes_and_preambles():
    text = 'Here are 3 items:\n1. "First item here"\n- Second item here\n\n  3) Third item here\n'
    assert parse_items(text) == ["First item here", "Second item here", "Third item here"]


def test_prompt_contains_only_instruction_rules_and_seeds(tmp_path):
    spec = load_pool_spec(project(tmp_path), load_safety())
    prompt = build_prompt(spec, 0, 3)
    assert spec.instruction in prompt and "fictional" in prompt
    assert "Advising Quillfeather Ltd" in prompt or "Representing Dorvane Works" in prompt
    assert prompt == build_prompt(spec, 0, 3)  # deterministic
    assert len(prompt_template_hash(spec)) == 64


# --- building -------------------------------------------------------------------


def test_build_collects_dedupes_and_records_provenance(tmp_path):
    spec = load_pool_spec(project(tmp_path), load_safety())
    provider = FakeProvider([
        reply(GOOD[0], GOOD[1], GOOD[1].upper(), "short"),          # duplicate (case) + too short
        reply(GOOD[2], "I'm sorry, I cannot help with that request.", GOOD[3], GOOD[4]),
    ])
    pool = build_pool(spec, provider, load_safety())
    assert list(pool.items) == GOOD[:4]
    prov = pool.provenance
    assert prov["provider"] == "ollama" and prov["model"] == "llama3:8b"
    assert prov["model_digest"] == "sha256:feed"
    assert prov["requests"] == 2
    assert prov["dropped"] == {"duplicate": 1, "too_short": 1, "refusal": 1}
    assert prov["seed_sha256"] == spec.seed_sha256
    assert pool.pool_id == pool.sha256[:12]


def test_build_fails_without_saving_when_an_item_hits_the_denylist(tmp_path):
    deny = tmp_path / "deny.txt"
    deny.write_text("Tarnmoor\n", encoding="utf-8")
    safety = load_safety([deny])
    spec = load_pool_spec(project(tmp_path), load_safety())
    provider = FakeProvider([reply(*GOOD[:3]), reply(*GOOD[3:])])
    with pytest.raises(PoolBuildError) as exc:
        build_pool(spec, provider, safety)
    assert "deny.txt:1" in str(exc.value) and "Tarnmoor" not in str(exc.value)


def test_build_fails_on_builtin_identifier_hit(tmp_path):
    spec = load_pool_spec(project(tmp_path), load_safety())
    provider = FakeProvider([reply("Advising a client reachable at bob@realcompany.com today.")])
    with pytest.raises(PoolBuildError, match="email-domain"):
        build_pool(spec, provider, load_safety())


def test_build_reports_shortfall_and_provider_failures(tmp_path):
    spec = load_pool_spec(project(tmp_path, spec_extra="max_requests: 2\n"), load_safety())
    with pytest.raises(PoolBuildError, match=r"only 2 of 4 usable items after 2 requests"):
        build_pool(spec, FakeProvider([reply(GOOD[0]), reply(GOOD[1])]), load_safety())
    with pytest.raises(PoolBuildError, match="provider failed on request 1"):
        build_pool(spec, FakeProvider([]), load_safety())


# --- store and approval ---------------------------------------------------------


def built(tmp_path):
    spec = load_pool_spec(project(tmp_path), load_safety())
    return build_pool(spec, FakeProvider([reply(*GOOD[:3]), reply(*GOOD[3:])]), load_safety())


def test_save_and_load_roundtrip_and_tamper_detection(tmp_path):
    pool = built(tmp_path)
    path = save_pool(pool, tmp_path / "pools")
    assert path.name == f"matter_text.{pool.pool_id}.pool.json"
    assert load_pool(path).items == pool.items
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["items"][0] = "Edited after the fact, so the hash no longer matches."
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(PoolError, match="edited after it was built"):
        load_pool(path)


def test_approval_registry_and_loading(tmp_path):
    pool = built(tmp_path)
    path = save_pool(pool, tmp_path / "pools")
    with pytest.raises(PoolError, match="not approved"):
        load_approved_pool(tmp_path / "pools", "matter_text", load_safety())
    entry = approve_pool(path, "R. Reviewer", load_safety(), note="read 40 samples")
    assert entry["approved_by"] == "R. Reviewer" and entry["sha256"] == pool.sha256
    assert read_registry(tmp_path / "pools")["matter_text"]["note"] == "read 40 samples"
    loaded = load_approved_pool(tmp_path / "pools", "matter_text", load_safety())
    assert loaded.items == pool.items
    assert lookup_approved(tmp_path / "pools", "matter_text")[0] == path


def test_approval_requires_reviewer_and_clean_pool(tmp_path):
    pool = built(tmp_path)
    path = save_pool(pool, tmp_path / "pools")
    with pytest.raises(PoolError, match="reviewer name"):
        approve_pool(path, "  ", load_safety())
    deny = tmp_path / "deny.txt"
    deny.write_text("Tarnmoor\n", encoding="utf-8")
    with pytest.raises(PoolError, match="refused"):
        approve_pool(path, "R", load_safety([deny]))


def test_approved_pool_is_refused_if_swapped_or_newly_flagged(tmp_path):
    pool = built(tmp_path)
    directory = tmp_path / "pools"
    path = save_pool(pool, directory)
    approve_pool(path, "R", load_safety())
    deny = tmp_path / "deny.txt"
    deny.write_text("Tarnmoor\n", encoding="utf-8")
    with pytest.raises(PoolError, match="now matches the safety checks"):
        load_approved_pool(directory, "matter_text", load_safety([deny]))
    other = make_pool("matter_text", ["A different pool of fictional text items here."], {})
    save_pool(other, directory)
    reg = directory / "approved.yaml"
    reg.write_text(reg.read_text(encoding="utf-8").replace(pool.sha256[:12], other.pool_id)
                   .replace(pool.sha256, other.sha256[:12] + "0" * 52), encoding="utf-8")
    with pytest.raises(PoolError):
        load_approved_pool(directory, "matter_text", load_safety())


@pytest.mark.parametrize("name", ["matter_descriptions", "time_narratives"])
def test_shipped_example_specs_pass_the_seed_guard(name):
    example = Path(__file__).parent.parent / "examples" / "legal_schema" / "pools"
    spec = load_pool_spec(example / f"{name}.pool.yaml", load_safety())
    assert spec.name == name and len(spec.seeds) >= 8
