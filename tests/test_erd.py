"""The diagram text: entities, keys, cardinality, safe names, filters and the cap."""

import re

import pytest

from synthgen.erd import MAX_ENTITIES, ErdError, build_erd, make_erd, select_tables
from synthgen.schema import parse_ddl
from synthgen.schema.declared import apply_declared_fks

DDL = """
CREATE TABLE PB.Company (
    CompanyID INT NOT NULL PRIMARY KEY, Name NVARCHAR(80) NOT NULL);
CREATE TABLE PB.Deal (
    DealID INT NOT NULL PRIMARY KEY, CompanyID INT NOT NULL, Note NVARCHAR(40) NULL,
    CONSTRAINT FK_Deal_Company FOREIGN KEY (CompanyID) REFERENCES PB.Company (CompanyID));
CREATE TABLE PB.Investor (InvestorID INT NOT NULL PRIMARY KEY, Name NVARCHAR(80) NOT NULL);
CREATE TABLE PB.DealInvestorRelation (
    RelationID INT NOT NULL PRIMARY KEY, DealID INT NOT NULL, InvestorID INT NULL);
CREATE TABLE PB.Lonely (LonelyID INT NOT NULL PRIMARY KEY);
CREATE TABLE HR.Person (PersonID INT NOT NULL PRIMARY KEY, ManagerID INT NULL);
"""
DECLARED = [
    {"table": "PB.DealInvestorRelation", "columns": ["DealID"],
     "references": {"table": "PB.Deal", "columns": ["DealID"]}},
    {"table": "PB.DealInvestorRelation", "columns": ["InvestorID"],
     "references": {"table": "PB.Investor", "columns": ["InvestorID"]}},
]


def schema_with(declared=()):
    """Parse the sample DDL and apply the given declared links."""
    schema = parse_ddl(DDL)
    problems = apply_declared_fks(schema, list(declared))
    assert [p for p in problems if p.severity == "error"] == []
    return schema


def lines(text):
    """The stripped lines of a diagram text."""
    return [line.strip() for line in text.splitlines()]


# --- the text --------------------


def test_one_entity_per_table_with_key_markers_and_a_ddl_link():
    text = build_erd(schema_with())
    assert text.splitlines()[0] == "erDiagram"
    assert 'PB_Company["PB.Company"] {' in lines(text)
    assert "int CompanyID PK" in lines(text)
    assert "int CompanyID FK" in lines(text)           # the deal's own column
    assert 'PB_Company ||--o{ PB_Deal : "CompanyID"' in lines(text)


def test_a_declared_link_is_dashed_and_a_ddl_link_is_solid():
    text = build_erd(schema_with(DECLARED))
    assert 'PB_Deal ||..o{ PB_DealInvestorRelation : "DealID"' in lines(text)
    assert "PB_Company ||--o{ PB_Deal" in text


def test_a_nullable_link_makes_the_parent_side_optional():
    text = build_erd(schema_with(DECLARED))
    assert 'PB_Investor |o..o{ PB_DealInvestorRelation : "InvestorID"' in lines(text)


def test_columns_that_are_the_childs_whole_key_make_it_one_to_one():
    schema = parse_ddl("""
        CREATE TABLE a (id INT NOT NULL PRIMARY KEY);
        CREATE TABLE b (id INT NOT NULL PRIMARY KEY,
            FOREIGN KEY (id) REFERENCES a (id));""")
    assert "a ||--o| b" in build_erd(schema)


def test_a_composite_link_is_one_line_naming_every_column():
    schema = parse_ddl("""
        CREATE TABLE p (a INT NOT NULL, b INT NOT NULL, PRIMARY KEY (a, b));
        CREATE TABLE c (id INT NOT NULL PRIMARY KEY, a INT NOT NULL, b INT NOT NULL,
            FOREIGN KEY (a, b) REFERENCES p (a, b));""")
    text = build_erd(schema)
    assert text.count("||--o{") == 1
    assert 'p ||--o{ c : "a, b"' in lines(text)


def test_a_self_link_is_drawn():
    schema = parse_ddl("""
        CREATE TABLE emp (id INT NOT NULL PRIMARY KEY, boss INT NULL,
            FOREIGN KEY (boss) REFERENCES emp (id));""")
    assert 'emp |o--o{ emp : "boss"' in lines(build_erd(schema))


def test_a_table_with_no_links_is_still_a_box():
    text = build_erd(schema_with())
    assert 'PB_Lonely["PB.Lonely"] {' in lines(text)


def test_the_same_input_gives_the_same_text():
    assert build_erd(schema_with(DECLARED)) == build_erd(schema_with(DECLARED))
    reversed_declared = list(reversed(DECLARED))
    assert build_erd(schema_with(DECLARED)) == build_erd(schema_with(reversed_declared))


# --- detail --------------------


def test_keys_only_hides_plain_columns_and_all_shows_them():
    keys_only = build_erd(schema_with(), detail="keys")
    everything = build_erd(schema_with(), detail="all")
    assert "Note" not in keys_only and "Name" not in keys_only
    assert "nvarchar Note" in everything
    assert "nvarchar Name" in everything


def test_keys_only_keeps_a_column_a_link_points_at():
    schema = parse_ddl("""
        CREATE TABLE p (id INT NOT NULL, code VARCHAR(5) NOT NULL UNIQUE, extra INT NULL);
        CREATE TABLE c (id INT NOT NULL PRIMARY KEY, pcode VARCHAR(5) NOT NULL,
            FOREIGN KEY (pcode) REFERENCES p (code));""")
    text = build_erd(schema, detail="keys")
    assert "varchar code" in text
    assert "extra" not in text


def test_an_unknown_detail_is_refused():
    with pytest.raises(ErdError, match="detail"):
        build_erd(schema_with(), detail="everything")


# --- names that could break or inject --------------------

HOSTILE = [
    "VC Name",
    "Contact(s) Email Address",
    'Quote"Name',
    "Brace}Name{",
    "semi;colon",
    "Ünï cödé 名前",
    "1starts_with_digit",
    "a--b||c",
    "x\nerDiagram\n    EVIL {",
    "<script>alert(1)</script>",
    "hash#tag;",
]


ENTITY_LINE = re.compile(r'^\w+\["[^"]*"\]( \{)?$')
ATTRIBUTE_LINE = re.compile(r'^\w+ \w+( PK| FK| PK, FK)?( "[^"]*")?$')
LINK_LINE = re.compile(r'^\w+ [|o}{]{2}(--|\.\.)[|o}{]{2} \w+ : "[^"]*"$')


def assert_every_line_is_well_formed(text):
    """Fail unless every line is an entity, attribute, closing brace or link line."""
    body = text.splitlines()
    assert body[0] == "erDiagram"
    for line in (ln.strip() for ln in body[1:]):
        assert (line == "}" or ENTITY_LINE.match(line) or ATTRIBUTE_LINE.match(line)
                or LINK_LINE.match(line)), line


@pytest.mark.parametrize("name", HOSTILE)
def test_a_hostile_column_name_stays_inside_its_own_row(name):
    from synthgen.schema.model import Column, Schema, Table

    table = Table("t", "S", [Column("id", "INT", nullable=False), Column(name, "INT")],
                  primary_key=("id",))
    text = build_erd(Schema({"S.t": table}), detail="all")
    assert_every_line_is_well_formed(text)
    assert "<" not in text and ">" not in text
    assert len([ln for ln in lines(text) if ATTRIBUTE_LINE.match(ln)]) == 2


def test_a_sanitised_column_name_keeps_the_real_name_in_the_comment():
    from synthgen.schema.model import Column, Schema, Table

    table = Table("t", "S", [Column("VC Name", "NVARCHAR", length=40)])
    text = build_erd(Schema({"S.t": table}), detail="all")
    assert 'nvarchar VC_Name "VC Name"' in lines(text)


def test_two_names_that_clean_to_the_same_word_stay_distinct():
    from synthgen.schema.model import Column, Schema, Table

    table = Table("t", None, [Column("a b", "INT"), Column("a_b", "INT"), Column("a-b", "INT")])
    text = build_erd(Schema({"t": table}), detail="all")
    names = [ln.split()[1] for ln in lines(text) if ln.startswith("int ")]
    assert len(set(names)) == 3


def test_two_tables_that_clean_to_the_same_id_stay_distinct():
    from synthgen.schema.model import Column, Schema, Table

    one = Table("a b", "S", [Column("id", "INT")])
    two = Table("a_b", "S", [Column("id", "INT")])
    text = build_erd(Schema({"S.a b": one, "S.a_b": two}))
    ids = [ln.split("[")[0] for ln in lines(text) if "[" in ln]
    assert len(ids) == 2 and len(set(ids)) == 2
    assert '"S.a b"' in text and '"S.a_b"' in text


def test_a_hostile_table_name_cannot_add_syntax():
    from synthgen.schema.model import Column, Schema, Table

    name = 'x"]\n    EVIL ||--|| EVIL : "y'
    table = Table(name, "S", [Column("id", "INT")])
    text = build_erd(Schema({f"S.{name}": table}), detail="all")
    assert_every_line_is_well_formed(text)


def test_an_entity_id_never_starts_with_a_digit():
    from synthgen.schema.model import Column, Schema, Table

    table = Table("2024 sales", None, [Column("id", "INT")])
    first = [ln for ln in lines(build_erd(Schema({"2024 sales": table}))) if "[" in ln][0]
    assert first[0].isalpha() or first[0] == "_"


# --- filters --------------------


def test_the_schema_filter_keeps_one_schema_and_drops_links_that_leave_it():
    result = make_erd(schema_with(DECLARED), schema_name="PB")
    assert result.tables == ["PB.Company", "PB.Deal", "PB.DealInvestorRelation", "PB.Investor",
                             "PB.Lonely"]
    assert "HR_Person" not in result.mermaid
    assert result.truncated is False


def test_around_one_table_depth_one_and_two():
    schema = schema_with(DECLARED)
    one = select_tables(schema, around="PB.Deal", depth=1)
    assert one == ["PB.Company", "PB.Deal", "PB.DealInvestorRelation"]
    two = select_tables(schema, around="PB.Deal", depth=2)
    assert two == ["PB.Company", "PB.Deal", "PB.DealInvestorRelation", "PB.Investor"]


def test_around_follows_a_link_in_either_direction():
    assert "PB.Deal" in select_tables(schema_with(), around="PB.Company", depth=1)
    assert "PB.Company" in select_tables(schema_with(), around="PB.Deal", depth=1)


def test_around_and_schema_filters_combine():
    chosen = select_tables(schema_with(DECLARED), schema_name="PB", around="PB.Deal", depth=2)
    assert "HR.Person" not in chosen and "PB.Investor" in chosen


def test_the_table_name_is_matched_without_regard_to_case():
    assert select_tables(schema_with(), around="pb.deal", depth=0) == ["PB.Deal"]


def test_an_unknown_table_or_schema_gives_a_clear_error():
    with pytest.raises(ErdError, match="no table 'PB.Nope'"):
        select_tables(schema_with(), around="PB.Nope")
    with pytest.raises(ErdError, match="no schema 'XX'"):
        select_tables(schema_with(), schema_name="XX")
    with pytest.raises(ErdError, match="depth"):
        select_tables(schema_with(), around="PB.Deal", depth=9)


def test_a_filtered_diagram_holds_only_what_it_shows():
    result = make_erd(schema_with(DECLARED), around="PB.Company", depth=1)
    assert result.tables == ["PB.Company", "PB.Deal"]
    assert "Investor" not in result.mermaid
    assert result.links == 1


def test_default_scope_is_every_table():
    result = make_erd(schema_with())
    assert len(result.tables) == 6 and result.all_tables == result.tables
    assert result.schemas == ["HR", "PB"]


def many_tables(n):
    """A schema of ``n`` one-column tables."""
    from synthgen.schema.model import Column, Schema, Table

    return Schema({f"S.t{i:03d}": Table(f"t{i:03d}", "S", [Column("id", "INT")])
                   for i in range(n)})


def test_over_the_cap_gives_no_text_and_says_why():
    result = make_erd(many_tables(MAX_ENTITIES + 1))
    assert result.truncated is True
    assert result.mermaid == "" and result.tables == []
    assert len(result.all_tables) == MAX_ENTITIES + 1
    assert str(MAX_ENTITIES) in result.reason


def test_exactly_at_the_cap_is_drawn():
    result = make_erd(many_tables(MAX_ENTITIES))
    assert result.truncated is False and len(result.tables) == MAX_ENTITIES


def test_an_empty_schema_gives_a_diagram_header_only():
    from synthgen.schema.model import Schema

    result = make_erd(Schema())
    assert result.mermaid.strip() == "erDiagram" and result.tables == []


def test_the_links_are_also_given_as_plain_rows_for_a_text_alternative():
    result = make_erd(schema_with(DECLARED), around="PB.Deal", depth=1)
    assert result.links == len(result.relations) == 2
    assert {"parent": "PB.Company", "child": "PB.Deal", "columns": ["CompanyID"],
            "declared": False, "optional": False} in result.relations
    assert {"parent": "PB.Deal", "child": "PB.DealInvestorRelation", "columns": ["DealID"],
            "declared": True, "optional": False} in result.relations
