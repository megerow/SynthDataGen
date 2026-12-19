"""Build a text pool by asking an approved provider for fictional examples.

The prompt contains the spec's instruction, fixed rules, and a few fabricated seed examples,
nothing else. Replies are split into items, filtered (length, refusals, duplicates), and every
kept item is leak-checked: any denylist or built-in hit **fails the build** (the report names
the entries, never the text). The result still needs human review and ``pool approve`` before
it can be used.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import random
import re
from collections import Counter
from typing import Any

from synthgen import __version__
from synthgen.pools.providers import Provider, ProviderError
from synthgen.pools.spec import PoolSpec
from synthgen.pools.store import Pool, make_pool
from synthgen.safety import SafetySettings, tokens
from synthgen.seeding import derive_seed

RULES = (
    "Rules:\n"
    "- Everything must be fictional. Invent all names; never use real people, companies, "
    "clients, courts, or products.\n"
    "- Do not include email addresses, phone numbers, web addresses, or identification numbers.\n"
    "- Write {n} different items, one per line, with no numbering, bullets, or blank lines."
)
_BULLET = re.compile(r"^\s*(?:[-*•]+|\(?\d+[.)])\s+")
_REFUSAL = re.compile(r"\b(i can(?:no|')t|i cannot|i'm sorry|i am sorry|as an ai)\b", re.IGNORECASE)


class PoolBuildError(RuntimeError):
    """The pool could not be built (provider failure, leak-check hit, or too few items)."""


def prompt_template_hash(spec: PoolSpec) -> str:
    return hashlib.sha256((spec.instruction + "\n" + RULES).encode("utf-8")).hexdigest()


def build_prompt(spec: PoolSpec, request_index: int, n: int) -> str:
    rng = random.Random(derive_seed(0, "pool-prompt", spec.name, str(request_index)))
    count = min(spec.seed_examples_per_request, len(spec.seeds))
    examples = "\n".join(f"- {s}" for s in rng.sample(list(spec.seeds), count))
    return (f"{spec.instruction}\n\n{RULES.format(n=n)}\n\n"
            f"Examples of the style (all fictional):\n{examples}\n")


def parse_items(reply: str) -> list[str]:
    items: list[str] = []
    for line in reply.splitlines():
        text = _BULLET.sub("", line).strip().strip('"“”').strip()
        if not text or text.endswith(":"):
            continue
        items.append(text)
    return items


def build_pool(spec: PoolSpec, provider: Provider, safety: SafetySettings, *,
               now: dt.datetime | None = None) -> Pool:
    kept: list[str] = []
    seen: set[tuple[str, ...]] = set()
    dropped: Counter[str] = Counter()
    requests = 0

    while len(kept) < spec.items and requests < spec.max_requests:
        n = min(spec.per_request, spec.items - len(kept) + 2)
        prompt = build_prompt(spec, requests, n)
        requests += 1
        try:
            reply = provider.complete(prompt, max_tokens=spec.max_tokens,
                                      temperature=spec.temperature)
        except ProviderError as exc:
            raise PoolBuildError(f"provider failed on request {requests}: {exc}") from None

        batch: list[str] = []
        for item in parse_items(reply):
            reason = _reject_reason(item, spec, seen)
            if reason:
                dropped[reason] += 1
                continue
            seen.add(tokens(item))
            batch.append(item)

        hits = sorted({hit.ref for item in batch for hit in safety.find(item)})
        if hits:
            raise PoolBuildError(
                "leak check failed: generated text matched the safety checks "
                f"({', '.join(hits)}) in request {requests}. Nothing was saved; investigate "
                "before rebuilding."
            )
        kept.extend(batch)

    if len(kept) < spec.items:
        raise PoolBuildError(
            f"only {len(kept)} of {spec.items} usable items after {requests} requests "
            f"(dropped: {dict(dropped) or 'none'}); raise max_requests or adjust the instruction"
        )

    info = provider.info()
    provenance: dict[str, Any] = {
        "provider": info.provider, "model": info.model, "model_digest": info.model_digest,
        "endpoint_host": info.endpoint_host, "api_version": info.api_version,
        "prompt_sha256": prompt_template_hash(spec), "seed_sha256": spec.seed_sha256,
        "spec_sha256": spec.spec_sha256, "temperature": spec.temperature,
        "requests": requests, "dropped": dict(dropped),
        "denylist_fingerprint": safety.fingerprint, "tool_version": __version__,
        "created_utc": (now or dt.datetime.now(dt.UTC)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    return make_pool(spec.name, kept[: spec.items], provenance)


def _reject_reason(item: str, spec: PoolSpec, seen: set[tuple[str, ...]]) -> str | None:
    if len(item) < spec.min_length:
        return "too_short"
    if len(item) > spec.max_length:
        return "too_long"
    if _REFUSAL.search(item):
        return "refusal"
    if item[0] in "=+@":
        return "formula_like"  # a spreadsheet could run it as a formula
    if tokens(item) in seen:
        return "duplicate"
    return None
