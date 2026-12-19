import random
import textwrap

import pytest

from synthgen import wordlists
from synthgen.config import check_config, load_config
from synthgen.engine import generate_dataset
from synthgen.generators import Env, GeneratorError, create_generator
from synthgen.scaffold.heuristics import suggest
from synthgen.schema import parse_ddl
from synthgen.schema.model import Column

MALE = set(wordlists.MALE_NAMES)
FEMALE = set(wordlists.FEMALE_NAMES)

DDL = """
CREATE TABLE people (
    id INT NOT NULL PRIMARY KEY,
    first_name NVARCHAR(40) NOT NULL,
    middle_name NVARCHAR(40) NULL,
    middle_initial NCHAR(1) NULL,
    sex_code CHAR(1) NULL,
    gender NVARCHAR(10) NOT NULL
);
"""


def make(tmp_path, columns, *, ddl=DDL, volume=2000, extra=""):
    (tmp_path / "s.sql").write_text(ddl, encoding="utf-8")
    cfg = tmp_path / "c.yaml"
    body = textwrap.indent(textwrap.dedent(columns), "      ")
    cfg.write_text(
        "version: 1\nseed: 5\nschema: {ddl: s.sql}\n"
        f"volumes: {{people: {volume}}}\n{extra}tables:\n  people:\n    columns:\n{body}",
        encoding="utf-8")
    return cfg


LINKED = """\
gender: {generator: gender}
first_name: {generator: given_name, gender: gender}
middle_name: {generator: given_name, gender: gender, null_rate: 0.3}
middle_initial: {generator: given_name, gender: gender, initial: true}
sex_code: {generator: constant, value: X}
"""


def rows(tmp_path, columns, **kw):
    return generate_dataset(load_config(make(tmp_path, columns, **kw))).tables["people"].rows


def rows_in(tmp_path, folder, columns, **kw):
    """Like rows(), in a fresh sub-folder, for a test that builds more than one config."""
    (tmp_path / folder).mkdir()
    return rows(tmp_path / folder, columns, **kw)


def test_name_lists_are_clean_and_do_not_overlap():
    assert not MALE & FEMALE
    for names in (wordlists.MALE_NAMES, wordlists.FEMALE_NAMES):
        assert len({n.lower() for n in names}) == len(names)
        assert all(n.isalpha() for n in names)
        assert len(names) >= 150


def test_names_match_the_gender_in_the_same_row(tmp_path):
    got = rows(tmp_path, LINKED)
    assert {r["gender"] for r in got} == {"Male", "Female"}
    for r in got:
        pool = MALE if r["gender"] == "Male" else FEMALE
        assert r["first_name"] in pool
        assert r["middle_name"] is None or r["middle_name"] in pool
        assert any(n.startswith(r["middle_initial"]) for n in pool)


def test_male_share_is_followed(tmp_path):
    linked = LINKED.replace("generator: gender}", "generator: gender, male_share: 0.8}", 1)
    got = rows(tmp_path, linked, volume=3000)
    share = sum(r["gender"] == "Male" for r in got) / len(got)
    assert 0.77 < share < 0.83


def test_column_order_in_the_ddl_does_not_matter(tmp_path):
    gender_first = ("CREATE TABLE people (id INT NOT NULL PRIMARY KEY, "
                    "gender NVARCHAR(10) NOT NULL, first_name NVARCHAR(40) NOT NULL);")
    gender_last = ("CREATE TABLE people (id INT NOT NULL PRIMARY KEY, "
                   "first_name NVARCHAR(40) NOT NULL, gender NVARCHAR(10) NOT NULL);")
    cols = "gender: {generator: gender}\nfirst_name: {generator: given_name, gender: gender}\n"
    for folder, ddl in (("a", gender_first), ("b", gender_last)):
        got = rows_in(tmp_path, folder, cols, ddl=ddl, volume=300)
        assert all(r["first_name"] in (MALE if r["gender"] == "Male" else FEMALE) for r in got)


def test_custom_labels_and_a_short_column_still_match(tmp_path):
    ddl = """CREATE TABLE people (id INT NOT NULL PRIMARY KEY, first_name NVARCHAR(40) NOT NULL,
             gender CHAR(1) NOT NULL);"""
    cols = ("gender: {generator: gender}\n"
            "first_name: {generator: given_name, gender: gender}\n")
    got = rows(tmp_path, cols, ddl=ddl, volume=500)       # Male and Female are cut to M and F
    assert {r["gender"] for r in got} == {"M", "F"}
    assert all(r["first_name"] in (MALE if r["gender"] == "M" else FEMALE) for r in got)

    cols = ("gender: {generator: gender, male: Man, female: Woman}\n"
            "first_name: {generator: given_name, gender: gender}\n")
    ddl = ddl.replace("CHAR(1)", "NVARCHAR(10)")
    got = rows_in(tmp_path, "x", cols, ddl=ddl, volume=500)
    assert {r["gender"] for r in got} == {"Man", "Woman"}
    assert all(r["first_name"] in (MALE if r["gender"] == "Man" else FEMALE) for r in got)


def test_null_gender_falls_back_to_any_name(tmp_path):
    cols = ("gender: {generator: gender, null_rate: 1.0}\n"
            "first_name: {generator: given_name, gender: gender}\n")
    ddl = DDL.replace("gender NVARCHAR(10) NOT NULL", "gender NVARCHAR(10) NULL")
    got = rows(tmp_path, cols, ddl=ddl, volume=200)
    assert all(r["gender"] is None and r["first_name"] in wordlists.FIRST_NAMES for r in got)


def test_same_seed_is_repeatable(tmp_path):
    a = rows(tmp_path, LINKED, volume=200)
    b = rows(tmp_path, LINKED, volume=200)
    assert a == b


def test_unlinked_given_name_is_unchanged(tmp_path):
    got = rows(tmp_path, "first_name: {generator: given_name}\ngender: {generator: gender}\n",
               volume=300)
    assert all(r["first_name"] in wordlists.FIRST_NAMES for r in got)


@pytest.mark.parametrize(("line", "fragment"), [
    ("first_name: {generator: given_name, gender: nope}\n", "unknown column"),
    ("first_name: {generator: given_name, gender: first_name}\n", "from itself"),
    ("first_name: {generator: given_name, gender: id}\n", "not text"),
    ("first_name: {generator: given_name, gender: middle_name}\n"
     "middle_name: {generator: person_name}\n", "must use the `gender` generator"),
])
def test_bad_gender_links_are_rejected(tmp_path, line, fragment):
    cfg = make(tmp_path, "gender: {generator: gender}\n" + line)
    _config, issues = check_config(cfg)
    assert any(fragment in i.message for i in issues if i.severity == "error"), \
        [i.message for i in issues]


@pytest.mark.parametrize("params", [
    {"male": "X", "female": "X"}, {"male_share": 1.5}, {"male_share": "half"},
    {"male_share": True},
])
def test_gender_rejects_bad_settings(params):
    col = Column("g", "NVARCHAR", nullable=False, length=20)
    with pytest.raises(GeneratorError):
        create_generator("gender", params, col, Env())


def test_gender_generator_alone_uses_the_labels():
    col = Column("g", "NVARCHAR", nullable=False, length=20)
    gen = create_generator("gender", {"male": "M", "female": "F"}, col, Env())
    rng = random.Random(1)
    assert {gen.generate(rng, i, {}) for i in range(100)} == {"M", "F"}


def test_scaffold_suggests_gender_and_links_name_columns():
    table = parse_ddl(DDL).table("people")

    def pick(name):
        got = suggest(table, table.column(name), is_key=False, start_column=None)
        return got.generator, got.params

    assert pick("gender") == ("gender", {})
    assert pick("first_name") == ("given_name", {"gender": "gender"})
    assert pick("middle_initial") == ("given_name", {"initial": True, "gender": "gender"})


def test_scaffold_uses_one_letter_labels_for_a_short_gender_column():
    table = parse_ddl("CREATE TABLE p (id INT NOT NULL PRIMARY KEY, sex CHAR(1) NULL);").table("p")
    got = suggest(table, table.column("sex"), is_key=False, start_column=None)
    assert (got.generator, got.params) == ("gender", {"male": "M", "female": "F"})
