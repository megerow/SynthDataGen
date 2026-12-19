"""Domain packs: a project's own fictional vocabulary, text templates, and identifier formats.

A pack is a YAML file listed under ``packs:`` in a config:

    name: patents
    templates:                       # used with {generator: text, template: claim_text}
      claim_text:
        start: "<claim>"
        rules:
          claim: ["A <device> comprising <part>.", ...]
          device: [adapter, regulator, ...]      # a word list is just a rule with alternatives
    patterns:                        # used with {generator: pattern, ref: application_number}
      application_number: "FX-{n:07d}"

Everything in a pack goes through the same checks as built-in data when it loads: every word-list
entry and a sample of rendered text and identifiers are checked against the denylist and the
real-identifier rules, every ``<reference>`` must exist, and a template that never terminates is
rejected. A pack cannot replace a built-in template, and two packs cannot define the same name.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jsonschema
import yaml

from synthgen.safety import SafetySettings
from synthgen.text.templates import DYNAMIC_NONTERMINALS, GRAMMARS, REFERENCE, Grammar, expand

SAMPLES = 200
_NAME = r"^[A-Za-z][A-Za-z0-9_]{0,63}$"
_SCHEMA = {
    "type": "object",
    "required": ["name"],
    "additionalProperties": False,
    "properties": {
        "name": {"type": "string", "pattern": _NAME},
        "description": {"type": "string"},
        "templates": {
            "type": "object",
            "propertyNames": {"pattern": _NAME},
            "additionalProperties": {
                "type": "object",
                "required": ["start", "rules"],
                "additionalProperties": False,
                "properties": {
                    "start": {"type": "string", "minLength": 1},
                    "rules": {
                        "type": "object",
                        "propertyNames": {"pattern": r"^[a-z][a-z0-9_]*$"},
                        "additionalProperties": {
                            "type": "array", "minItems": 1, "items": {"type": ["string", "number"]},
                        },
                    },
                },
            },
        },
        "patterns": {
            "type": "object",
            "propertyNames": {"pattern": _NAME},
            "additionalProperties": {"type": "string", "minLength": 1},
        },
    },
}


class PackError(ValueError):
    """A pack is invalid or fails the safety checks."""


@dataclass
class Pack:
    name: str
    grammars: dict[str, Grammar] = field(default_factory=dict)
    patterns: dict[str, str] = field(default_factory=dict)
    source: str = ""


def load_pack(path: Path, safety: SafetySettings) -> Pack:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise PackError(f"{path.name}: cannot read pack: {exc}") from None
    if not isinstance(data, dict):
        raise PackError(f"{path.name}: a pack must be a mapping")
    problems = sorted(jsonschema.Draft202012Validator(_SCHEMA).iter_errors(data),
                      key=lambda e: list(map(str, e.absolute_path)))
    if problems:
        where = ".".join(str(p) for p in problems[0].absolute_path) or "pack"
        raise PackError(f"{path.name}: {where}: {problems[0].message}")

    pack = Pack(name=data["name"], source=path.name)
    for name, spec in (data.get("templates") or {}).items():
        if name in GRAMMARS:
            raise PackError(f"{path.name}: template {name!r} would replace a built-in template; "
                            "choose another name")
        rules = {k: tuple(str(v) for v in values) for k, values in spec["rules"].items()}
        grammar = Grammar(spec["start"], rules)
        _check_grammar(path.name, name, grammar)
        pack.grammars[name] = grammar
    for name, pattern in (data.get("patterns") or {}).items():
        _check_pattern(path.name, name, pattern)
        pack.patterns[name] = pattern
    _check_safety(path.name, pack, safety)
    return pack


def _check_grammar(file: str, name: str, grammar: Grammar) -> None:
    known = set(grammar.rules) | set(DYNAMIC_NONTERMINALS)
    texts = [grammar.start, *(alt for alts in grammar.rules.values() for alt in alts)]
    for text in texts:
        for ref in REFERENCE.findall(text):
            if ref not in known:
                raise PackError(
                    f"{file}: template {name!r} refers to <{ref}>, which is not defined")
    rng = random.Random(0)
    for _ in range(20):
        try:
            expand(grammar, rng)
        except RecursionError:
            raise PackError(f"{file}: template {name!r} never finishes (a rule refers back "
                            "to itself without an exit)") from None


def _check_pattern(file: str, name: str, pattern: str) -> None:
    try:
        first, second = pattern.format(n=1), pattern.format(n=2)
    except (KeyError, IndexError, ValueError) as exc:
        raise PackError(f"{file}: pattern {name!r} is not a valid format ({exc!r}); "
                        "use {n} or {n:06d}") from None
    if first == second:
        raise PackError(f"{file}: pattern {name!r} has no {{n}} counter, so every row would get "
                        "the same value")


def _check_safety(file: str, pack: Pack, safety: SafetySettings) -> None:
    """Every word, rendered sample, and identifier must pass the denylist and built-in rules."""
    refs: set[str] = set()
    for grammar in pack.grammars.values():
        for alternatives in grammar.rules.values():
            for alternative in alternatives:
                refs.update(h.ref for h in safety.find(alternative))
        rng = random.Random(1)
        for _ in range(SAMPLES):
            refs.update(h.ref for h in safety.find(expand(grammar, rng)))
    for pattern in pack.patterns.values():
        for n in (1, 2, 3, 99, 12345):
            refs.update(h.ref for h in safety.find(pattern.format(n=n)))
    if refs:
        raise PackError(f"{file}: pack content matches the safety checks "
                        f"({', '.join(sorted(refs))}); packs must contain only invented text")


def load_packs(paths: list[Path], safety: SafetySettings) -> tuple[dict[str, Grammar],
                                                                   dict[str, str], list[Pack]]:
    grammars: dict[str, Grammar] = {}
    patterns: dict[str, str] = {}
    packs: list[Pack] = []
    for path in paths:
        pack = load_pack(path, safety)
        for name in pack.grammars:
            if name in grammars:
                raise PackError(
                    f"{path.name}: template {name!r} is already defined by another pack")
        for name in pack.patterns:
            if name in patterns:
                raise PackError(f"{path.name}: pattern {name!r} is already defined by another pack")
        grammars.update(pack.grammars)
        patterns.update(pack.patterns)
        packs.append(pack)
    return grammars, patterns, packs


def describe(packs: list[Pack]) -> list[dict[str, Any]]:
    return [{"name": p.name, "file": p.source, "templates": sorted(p.grammars),
             "patterns": sorted(p.patterns)} for p in packs]
