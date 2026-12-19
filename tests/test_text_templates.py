import random

import pytest

from synthgen.generators import Env, GeneratorError, create_generator, registered_names
from synthgen.schema.model import Column
from synthgen.text.templates import GRAMMARS, TEMPLATE_NAMES, Grammar, expand


def samples(name, n=300, seed=1, column=None):
    column = column or Column("c", "NVARCHAR", nullable=True, length=1000)
    gen = create_generator("text", {"template": name}, column, Env())
    rng = random.Random(seed)
    return [gen.generate(rng, i, {}) for i in range(n)]


@pytest.mark.parametrize("name", sorted(TEMPLATE_NAMES))
def test_each_template_is_deterministic_varied_and_fully_expanded(name):
    a = samples(name)
    assert a == samples(name)
    assert len(set(a)) > 20
    for text in a:
        assert text and "<" not in text and ">" not in text, text


def test_all_nonterminals_in_every_grammar_are_defined():
    # expanding many samples would catch these by chance; check structurally as well
    import re

    from synthgen.text import templates

    for name, g in GRAMMARS.items():
        for alternatives in (*g.rules.values(), (g.start,)):
            for alt in alternatives:
                for ref in re.findall(r"<([a-z_0-9]+)>", alt):
                    assert ref in g.rules or ref in templates._DYNAMIC, (name, ref)


def test_output_is_truncated_to_column_length():
    col = Column("c", "NVARCHAR", nullable=True, length=30)
    assert all(len(t) <= 30 for t in samples("time_narrative", column=col))


def test_default_template_is_generic():
    gen = create_generator("text", {}, Column("c", "NVARCHAR", nullable=True, length=500), Env())
    assert gen.generate(random.Random(1), 0, {})


def test_unknown_template_and_pool_mode_fail_clearly():
    col = Column("c", "NVARCHAR", nullable=True, length=100)
    with pytest.raises(GeneratorError, match="unknown text template"):
        create_generator("text", {"template": "nope"}, col, Env())
    with pytest.raises(GeneratorError, match="is not loaded"):
        create_generator("text", {"mode": "pool", "pool": "p"}, col, Env())


def test_unknown_nonterminal_raises():
    with pytest.raises(KeyError):
        expand(Grammar("<missing>"), random.Random(1))


def test_runaway_recursion_is_stopped():
    with pytest.raises(RecursionError):
        expand(Grammar("<a>", {"a": ("<a>",)}), random.Random(1))


def test_text_generator_is_registered():
    assert "text" in registered_names()


def test_sentences_start_with_a_capital():
    assert all(t[0].isupper() for t in samples("invoice_line_description"))
