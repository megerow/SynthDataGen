import random
import re

import pytest

from synthgen import safety
from synthgen.generators import Env, GeneratorError, create_generator
from synthgen.schema.model import Column


def values(name, params=None, column=None, n=300, seed=1):
    column = column or Column("c", "NVARCHAR", nullable=False, length=200)
    gen = create_generator(name, params or {}, column, Env())
    rng = random.Random(seed)
    return [gen.generate(rng, i, {}) for i in range(n)]


@pytest.mark.parametrize("name", [
    "person_name", "given_name", "last_name", "company_name", "email", "phone", "matter_title",
    "billing_code", "city_name", "office_name", "country_code", "practice_area",
])
def test_deterministic_nonempty_and_varied(name):
    a = values(name)
    assert a == values(name)
    assert all(isinstance(v, str) and v for v in a)
    assert len(set(a)) > 1


def test_person_name_has_first_and_last():
    assert all(len(v.split()) == 2 for v in values("person_name"))


@pytest.mark.parametrize("attr", ["FIRST_NAMES", "SURNAME_PREFIXES", "SURNAME_SUFFIXES"])
def test_name_lists_have_no_repeats_and_only_letters(attr):
    from synthgen import wordlists

    items = getattr(wordlists, attr)
    assert len({i.lower() for i in items}) == len(items)
    assert all(i.isalpha() for i in items)


def test_name_lists_are_large_enough():
    from synthgen import wordlists

    assert len(wordlists.FIRST_NAMES) >= 300
    assert len(wordlists.SURNAME_PREFIXES) * len(wordlists.SURNAME_SUFFIXES) >= 2500


def test_company_name_has_legal_suffix():
    assert all(re.search(r"(LLC|Inc\.|Ltd\.|Corp\.|LLP|GmbH|S\.A\.|PLC)$", v)
               for v in values("company_name"))


def test_email_is_in_reserved_domain():
    for v in values("email"):
        assert re.fullmatch(r"[a-z0-9.]+@example\.com", v), v


def test_email_custom_reserved_domain_and_rejection():
    assert all(v.endswith("@corp.test") for v in values("email", {"domain": "corp.test"}))
    with pytest.raises(GeneratorError, match="reserved"):
        values("email", {"domain": "gmail.com"})


def test_phone_is_in_reserved_555_01xx_range():
    for v in values("phone"):
        m = re.fullmatch(r"\((\d{3})\) 555-(\d{4})", v)
        assert m, v
        assert 100 <= int(m.group(2)) <= 199


def test_billing_code_format_fits_ten_chars():
    col = Column("c", "VARCHAR", nullable=True, length=10)
    for v in values("billing_code", column=col):
        assert re.fullmatch(r"L\d{3}-A\d{3}", v)


def test_output_is_truncated_to_column_length():
    col = Column("c", "NVARCHAR", nullable=False, length=12)
    assert all(len(v) <= 12 for v in values("matter_title", column=col))
    assert all(len(v) <= 12 for v in values("company_name", column=col))


def test_country_code_is_two_letters():
    assert all(re.fullmatch(r"[A-Z]{2}", v) for v in values("country_code"))


def test_reserved_domain_helper():
    assert safety.is_reserved_domain("example.com")
    assert safety.is_reserved_domain("mail.example.org")
    assert safety.is_reserved_domain("anything.test")
    assert safety.is_reserved_domain("test")
    assert not safety.is_reserved_domain("example.com.evil.io")
    assert not safety.is_reserved_domain("gmail.com")


def test_filename_is_unique_has_an_extension_and_keeps_it_when_shortened():
    names = values("filename", {"extensions": ["pdf", ".docx"]})
    assert len(set(names)) == len(names)
    assert all(re.fullmatch(r"[A-Za-z0-9_-]+\.(pdf|docx)", n) for n in names)
    short = values("filename", column=Column("c", "NVARCHAR", nullable=False, length=20))
    assert all(len(n) <= 20 and re.search(r"\.(pdf|docx|xlsx|txt)$", n) for n in short)


def test_filename_rejects_odd_extensions():
    with pytest.raises(GeneratorError, match="extensions"):
        values("filename", {"extensions": ["not an extension"]}, n=1)


def test_a_file_name_column_is_suggested_the_filename_generator():
    from synthgen.scaffold.heuristics import suggest
    from synthgen.schema.model import Table

    table = Table("Attachment", [])
    for name in ("FileName", "file_name", "Filename"):
        got = suggest(table, Column(name, "NVARCHAR", nullable=True, length=255),
                      is_key=False, start_column=None)
        assert got and got.generator == "filename", name


def test_filename_can_use_one_fixed_extension():
    assert all(n.endswith(".pdf") for n in values("filename", {"extension": "pdf"}))
    with pytest.raises(GeneratorError, match="not both"):
        values("filename", {"extension": "pdf", "extensions": ["doc"]}, n=1)


def test_given_name_is_one_word_from_the_list():
    from synthgen import wordlists

    got = values("given_name")
    assert all(v in wordlists.FIRST_NAMES for v in got)
    assert len(set(got)) > 20


def test_last_name_is_one_capitalised_word():
    got = values("last_name")
    assert all(v.isalpha() and v == v.capitalize() for v in got)


def test_last_name_has_many_distinct_values():
    assert len(set(values("last_name", n=10_000))) >= 2000


def test_given_name_initial_is_one_capital_letter():
    got = values("given_name", {"initial": True})
    assert all(len(v) == 1 and v.isupper() for v in got)
    assert len(set(got)) > 5


@pytest.mark.parametrize("bad", ["yes", 1, None])
def test_given_name_initial_must_be_a_boolean(bad):
    with pytest.raises(GeneratorError, match="initial"):
        values("given_name", {"initial": bad})


def test_given_name_and_last_name_are_cut_to_the_column_length():
    col = Column("c", "NVARCHAR", nullable=True, length=3)
    assert all(len(v) <= 3 for v in values("given_name", column=col))
    assert all(len(v) <= 3 for v in values("last_name", column=col))


def test_given_name_can_be_null_for_a_share_of_rows():
    got = values("given_name", {"null_rate": 0.5}, n=400)
    assert 100 < sum(v is None for v in got) < 300
