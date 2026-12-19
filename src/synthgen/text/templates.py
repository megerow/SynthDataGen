"""Template/grammar free text: varied, obviously synthetic narratives without any LLM.

A grammar maps nonterminals to alternatives; ``<name>`` inside an alternative is expanded
recursively. A few nonterminals are dynamic (company, person, city, number) and are drawn from
the same invented word lists as the entity generators.
"""

from __future__ import annotations

import random
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from synthgen import wordlists as data

_REF = re.compile(r"<([a-z_0-9]+)>")
MAX_DEPTH = 12


@dataclass(frozen=True)
class Grammar:
    start: str
    rules: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


def _company(rng: random.Random) -> str:
    return f"{rng.choice(data.COMPANY_PREFIXES)} {rng.choice(data.COMPANY_KINDS)}"


def _person(rng: random.Random) -> str:
    surname = rng.choice(data.SURNAME_PREFIXES) + rng.choice(data.SURNAME_SUFFIXES)
    return f"{rng.choice(data.FIRST_NAMES)} {surname.capitalize()}"


_DYNAMIC: dict[str, Callable[[random.Random], str]] = {
    "company": _company,
    "person": _person,
    "city": lambda rng: rng.choice(data.CITY_ROOTS),
    "number": lambda rng: str(rng.randint(2, 40)),
}

_TOPICS = (
    "indemnification provisions", "limitation of liability", "the disclosure schedules",
    "discovery responses", "a regulatory filing", "board materials", "the data processing terms",
    "closing deliverables", "a licensing framework", "employment agreements",
    "the escrow arrangement", "an intellectual property assignment", "insurance coverage",
    "the purchase price adjustment", "jurisdictional issues", "a settlement proposal",
)

GRAMMARS: dict[str, Grammar] = {
    "generic": Grammar("<sentence>", {
        "sentence": ("Notes regarding <topic>.", "Follow-up on <topic> with <person>.",
                     "Summary of <topic> for <company>."),
        "topic": _TOPICS,
    }),
    "matter_description": Grammar("<description>", {
        "description": (
            "<role> <company> in connection with <deal>. <scope>",
            "<role> <company> on <deal>, including <scope_item>. <scope>",
            "Engagement for <company> relating to <deal>.",
        ),
        "role": ("Advising", "Representing", "Counseling", "Acting for"),
        "deal": ("a proposed acquisition", "a commercial dispute", "a financing transaction",
                 "a regulatory inquiry", "an intellectual property matter",
                 "a restructuring", "a joint venture", "an employment matter",
                 "a licensing arrangement", "a real estate transaction"),
        "scope_item": ("due diligence", "negotiation of definitive agreements",
                       "preparation of pleadings", "regulatory analysis",
                       "review of key contracts", "advice on <topic>"),
        "scope": ("Scope includes <scope_item> and <scope_item>.",
                  "Work to be coordinated with <person> at the client.",
                  "Expected duration of <number> weeks.",
                  "Staffing across <number> timekeepers."),
        "topic": _TOPICS,
    }),
    "time_narrative": Grammar("<entry>", {
        "entry": ("<action> <object><tail>", "<action> <object>; <action2> <object2><tail>"),
        "action": ("Review and analyze", "Draft and revise", "Prepare", "Research",
                   "Confer regarding", "Attend call regarding", "Finalize", "Summarize",
                   "Negotiate"),
        "action2": ("confer with <person> regarding", "update", "circulate",
                    "follow up on"),
        "object": ("<topic>", "draft agreement", "correspondence from <company>",
                   "memorandum on <topic>", "open issues list", "closing checklist"),
        "object2": ("<topic>", "revised draft", "next steps", "comments from <person>"),
        "tail": (".", " with <person>.", " for <company>.", " ahead of deadline."),
        "topic": _TOPICS,
    }),
    "conflict_note": Grammar("<note>", {
        "note": ("<result> <detail>", "<result>"),
        "result": ("No conflicts identified.", "Potential adverse relationship identified.",
                   "Related-party match requires review.", "Waiver requested."),
        "detail": ("Search covered <number> party names.",
                   "Referred to <person> for review.",
                   "Counterparty <company> appears in prior records.",
                   "Ethical wall under consideration."),
    }),
    "invoice_line_description": Grammar("<line>", {
        "line": ("Professional services: <service>", "<service> (<number> hours)",
                 "Fees for <service>"),
        "service": ("corporate advisory", "litigation support", "contract review",
                    "regulatory analysis", "due diligence", "transaction documents",
                    "discovery management", "client counseling"),
    }),
}

TEMPLATE_NAMES = frozenset(GRAMMARS)


def expand(grammar: Grammar, rng: random.Random) -> str:
    return _render(grammar.start, grammar, rng, 0)


def _render(text: str, grammar: Grammar, rng: random.Random, depth: int) -> str:
    if depth > MAX_DEPTH:
        raise RecursionError("grammar recursion too deep")

    def sub(match: re.Match[str]) -> str:
        name = match.group(1)
        if name in _DYNAMIC:
            return _DYNAMIC[name](rng)
        options = grammar.rules.get(name)
        if options is None:
            raise KeyError(f"grammar refers to unknown nonterminal <{name}>")
        return _render(rng.choice(options), grammar, rng, depth + 1)

    return _REF.sub(sub, text)


DYNAMIC_NONTERMINALS = _DYNAMIC
REFERENCE = _REF
