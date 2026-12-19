import random
import re
import textwrap

import pytest

from synthgen.config import check_config, load_config
from synthgen.engine import generate_dataset
from synthgen.generators import Env, GeneratorError, create_generator
from synthgen.generators.legal import _person
from synthgen.scaffold.heuristics import suggest
from synthgen.schema import parse_ddl
from synthgen.schema.model import Column

COL = Column("email", "NVARCHAR", nullable=False, length=80)
LOCAL = re.compile(r"^[a-z0-9]+([._-]?[a-z0-9]+)*$")


def gen(column=COL, **params):
    params = {"first_name": "first_name", "last_name": "last_name", **params}
    return create_generator("email", params, column, Env())


def run(g, rows, seed=1):
    rng = random.Random(seed)
    return [g.generate(rng, i, r) for i, r in enumerate(rows)]


JANE = {"first_name": "Jane", "last_name": "Doe"}


@pytest.mark.parametrize(("params", "expected"), [
    ({}, "jane.doe@example.com"),
    ({"format": "first_last"}, "jane_doe@example.com"),
    ({"format": "first-last"}, "jane-doe@example.com"),
    ({"format": "firstlast"}, "janedoe@example.com"),
    ({"format": "last.first"}, "doe.jane@example.com"),
    ({"format": "last_first"}, "doe_jane@example.com"),
    ({"format": "lastfirst"}, "doejane@example.com"),
    ({"first_chars": 1, "format": "firstlast"}, "jdoe@example.com"),
    ({"first_chars": 1}, "j.doe@example.com"),
    ({"first_chars": 2, "last_chars": 2}, "ja.do@example.com"),
    ({"last_chars": 1, "format": "last.first"}, "d.jane@example.com"),
    ({"first_chars": 99}, "jane.doe@example.com"),
    ({"domain": "mail.example.org"}, "jane.doe@mail.example.org"),
])
def test_formats_and_character_counts(params, expected):
    assert run(gen(**params), [JANE]) == [expected]


@pytest.mark.parametrize(("first", "last", "expected"), [
    ("Zoë", "O'Brien-Smith", "zoe.obriensmith"),
    ("Jean Luc", "Picard", "jeanluc.picard"),
    ("José", "Núñez", "jose.nunez"),
    ("A1", "B2", "a1.b2"),
])
def test_names_are_cleaned_for_an_address(first, last, expected):
    got = run(gen(), [{"first_name": first, "last_name": last}])[0]
    assert got == f"{expected}@example.com"


@pytest.mark.parametrize("row", [
    {"first_name": None, "last_name": "Doe"}, {"first_name": "Jane", "last_name": None},
    {"first_name": "Ольга", "last_name": "Иванова"}, {"first_name": "", "last_name": "  "},
    {},
])
def test_an_unusable_part_is_replaced_by_an_invented_one(row):
    address = run(gen(), [row])[0]
    local, domain = address.split("@")
    assert domain == "example.com" and LOCAL.match(local) and "." in local


def test_a_repeated_address_gets_a_number_only_on_the_repeats():
    got = run(gen(), [JANE, JANE, {"first_name": "Jane", "last_name": "Roe"}, JANE])
    assert got == ["jane.doe@example.com", "jane.doe2@example.com", "jane.roe@example.com",
                   "jane.doe3@example.com"]


def test_a_row_drawn_again_does_not_use_up_a_number():
    g = gen()
    rng = random.Random(1)
    first = g.generate(rng, 0, JANE)
    redraw = g.generate(rng, 1, JANE)            # row 1, first try
    again = g.generate(rng, 1, JANE)             # row 1 rejected by a rule, drawn again
    assert (first, redraw, again) == ("jane.doe@example.com", "jane.doe2@example.com",
                                      "jane.doe2@example.com")
    assert g.generate(rng, 2, JANE) == "jane.doe3@example.com"


def test_numbers_and_domain_fit_a_short_column():
    short = Column("email", "NVARCHAR", nullable=False, length=24)
    rows = [{"first_name": "Bartholomew", "last_name": "Featherstonehaugh"}] * 12
    got = run(gen(column=short), rows)
    assert len(set(got)) == 12 and all(len(a) <= 24 and a.endswith("@example.com") for a in got)


def test_a_column_too_short_for_the_domain_is_refused():
    tiny = Column("email", "NVARCHAR", nullable=False, length=14)
    with pytest.raises(GeneratorError, match="too short"):
        gen(column=tiny)


@pytest.mark.parametrize("params", [
    {"first_name": "a"}, {"last_name": "b"},                   # only one of the two
])
def test_both_name_columns_or_neither(params):
    with pytest.raises(GeneratorError, match="both"):
        create_generator("email", params, COL, Env())


@pytest.mark.parametrize("params", [
    {"first_chars": 0}, {"first_chars": -1}, {"first_chars": 1.5}, {"first_chars": True},
    {"last_chars": "2"}, {"format": "nope"},
])
def test_bad_settings_are_refused(params):
    with pytest.raises(GeneratorError):
        gen(**params)


def test_chars_and_format_need_the_name_columns():
    for key, value in (("first_chars", 1), ("last_chars", 1), ("format", "firstlast")):
        with pytest.raises(GeneratorError, match="needs"):
            create_generator("email", {key: value}, COL, Env())


def test_unlinked_email_is_exactly_what_it_was():
    got = run(create_generator("email", {}, COL, Env()), [{}] * 20, seed=7)
    rng = random.Random(7)
    expected = []
    for _ in range(20):
        first, last = _person(rng)
        local = re.sub(r"[^a-z0-9.]", "", f"{first}.{last}".lower())
        expected.append(f"{local}{rng.randint(1, 999)}@example.com")
    assert got == expected


# --- in a config --------------------------------------------------------------------------------

DDL = """
CREATE TABLE people (
    id INT NOT NULL PRIMARY KEY,
    email NVARCHAR(80) NOT NULL UNIQUE,
    first_name NVARCHAR(40) NOT NULL,
    last_name NVARCHAR(40) NOT NULL
);
"""


def project(tmp_path, email="{generator: email, first_name: first_name, last_name: last_name}",
            names="", ddl=DDL, volume=3000):
    (tmp_path / "s.sql").write_text(ddl, encoding="utf-8")
    cfg = tmp_path / "c.yaml"
    cfg.write_text(textwrap.dedent(f"""\
        version: 1
        seed: 4
        schema: {{ddl: s.sql}}
        volumes: {{people: {volume}}}
        tables:
          people:
            columns:
              email: {email}
              first_name: {{generator: given_name}}
              last_name: {{generator: last_name}}
              {names}
        """), encoding="utf-8")
    return cfg


def errors(cfg):
    _config, issues = check_config(cfg)
    return " | ".join(i.message for i in issues if i.severity == "error")


def test_every_email_matches_its_rows_names_and_is_unique(tmp_path):
    rows = generate_dataset(load_config(project(tmp_path))).tables["people"].rows
    assert len({r["email"] for r in rows}) == len(rows)                # a UNIQUE column works
    for r in rows:
        local, domain = r["email"].split("@")
        assert domain == "example.com" and LOCAL.match(local)
        base = f"{r['first_name'].lower()}.{r['last_name'].lower()}"
        assert re.fullmatch(re.escape(base) + r"\d*", local), (r, local)


def test_the_short_form_from_the_owners_example(tmp_path):
    cfg = project(tmp_path, email="{generator: email, first_name: first_name, "
                  "last_name: last_name, first_chars: 1, format: firstlast}", volume=300)
    rows = generate_dataset(load_config(cfg)).tables["people"].rows
    for r in rows:
        assert re.fullmatch(f"{r['first_name'][0].lower()}{r['last_name'].lower()}\\d*",
                            r["email"].split("@")[0]), r


def test_column_order_in_the_ddl_does_not_matter(tmp_path):
    ddl = """CREATE TABLE people (id INT NOT NULL PRIMARY KEY, last_name NVARCHAR(40) NOT NULL,
             first_name NVARCHAR(40) NOT NULL, email NVARCHAR(80) NOT NULL UNIQUE);"""
    rows = generate_dataset(load_config(project(tmp_path, ddl=ddl, volume=200))
                            ).tables["people"].rows
    assert all(r["first_name"].lower() in r["email"] for r in rows)


def test_the_same_seed_gives_the_same_emails(tmp_path):
    cfg = project(tmp_path, volume=300)
    a = generate_dataset(load_config(cfg)).tables["people"].rows
    b = generate_dataset(load_config(cfg)).tables["people"].rows
    assert a == b


@pytest.mark.parametrize(("email", "fragment"), [
    ("{generator: email, first_name: first_name}", "both"),
    ("{generator: email, last_name: last_name}", "both"),
    ("{generator: email, first_name: nope, last_name: last_name}", "unknown column"),
    ("{generator: email, first_name: email, last_name: last_name}", "itself"),
    ("{generator: email, first_name: id, last_name: last_name}", "not text"),
    ("{generator: email, first_name: first_name, last_name: last_name, first_chars: 0}",
     "minimum"),
    ("{generator: email, first_name: first_name, last_name: last_name, format: nope}",
     "is not one of"),
    ("{generator: email, first_chars: 1}", "needs"),
    ("{generator: email, format: firstlast}", "needs"),
])
def test_bad_links_are_rejected(tmp_path, email, fragment):
    message = errors(project(tmp_path, email=email))
    assert fragment in message, message


def test_a_column_too_short_for_the_domain_is_reported(tmp_path):
    ddl = DDL.replace("email NVARCHAR(80)", "email NVARCHAR(14)")
    assert "too short" in errors(project(tmp_path, ddl=ddl))


def test_the_domain_rule_still_applies(tmp_path):
    cfg = project(tmp_path, email="{generator: email, first_name: first_name, "
                  "last_name: last_name, domain: acme.com}")
    assert "reserved example domain" in errors(cfg)


# --- init ---------------------------------------------------------------------------------------


def pick(table, name):
    got = suggest(table, table.column(name), is_key=False, start_column=None)
    return got.generator, got.params


def test_scaffold_links_email_to_the_name_columns():
    table = parse_ddl(DDL).table("people")
    assert pick(table, "email") == ("email", {"first_name": "first_name",
                                              "last_name": "last_name"})


def test_scaffold_leaves_email_alone_without_both_name_columns():
    only_first = parse_ddl("CREATE TABLE p (id INT NOT NULL PRIMARY KEY, email VARCHAR(80) NULL,"
                           " first_name VARCHAR(40) NULL);").table("p")
    assert pick(only_first, "email") == ("email", {})
    middle = parse_ddl("CREATE TABLE p (id INT NOT NULL PRIMARY KEY, email VARCHAR(80) NULL,"
                       " middle_name VARCHAR(40) NULL, last_name VARCHAR(40) NULL);").table("p")
    assert pick(middle, "email") == ("email", {})


def test_init_does_not_warn_about_a_unique_email_built_from_names(tmp_path):
    from synthgen.scaffold.init import write_starter_config

    ddl = tmp_path / "s.sql"
    ddl.write_text(DDL, encoding="utf-8")
    scaffold = write_starter_config(ddl, tmp_path / "c.yaml")
    assert not any("email" in n and "must be unique" in n for n in scaffold.notes)
    ddl.write_text("CREATE TABLE p (id INT NOT NULL PRIMARY KEY, "
                   "email VARCHAR(80) NOT NULL UNIQUE);", encoding="utf-8")
    alone = write_starter_config(ddl, tmp_path / "d.yaml")
    assert any("email" in n and "must be unique" in n for n in alone.notes)
