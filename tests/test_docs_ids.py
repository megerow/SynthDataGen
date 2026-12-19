"""Stable IDs: one documented rule, pins win, clashes get a suffix, scope never changes an ID."""

from synthgen.docs import ids
from synthgen.docs.dictionary import build_dictionary
from synthgen.schema import parse_ddl

DDL = """
CREATE TABLE PB.Company (CompanyID INT NOT NULL PRIMARY KEY, [VC Name] NVARCHAR(40) NULL,
    [VC-Name] NVARCHAR(40) NULL);
CREATE TABLE PB.Deal (DealID INT NOT NULL PRIMARY KEY, CompanyID INT NOT NULL,
    CONSTRAINT FK_Deal_Company FOREIGN KEY (CompanyID) REFERENCES PB.Company (CompanyID));
CREATE TABLE clients (client_id INT NOT NULL PRIMARY KEY);
"""


def test_parts_follow_the_rule():
    assert ids.part("VC Name") == "vc_name"
    assert ids.part("Contact(s) Email Address") == "contact_s_email_address"
    assert ids.part("__x__") == "x" and ids.part("!!!") == "x"
    assert ids.default_table_id("PB.Company") == "pb.company"
    assert ids.default_table_id("clients") == "clients"


def test_clashes_get_a_suffix_in_sorted_order():
    got = ids.column_ids("t", ["VC-Name", "VC Name"])
    assert got == {"VC Name": "t.vc_name", "VC-Name": "t.vc_name~2"}


def test_a_pin_wins_and_is_never_suffixed():
    got = ids.table_ids(["Old", "New"], {"New": "old"})
    assert got == {"New": "old", "Old": "old~2"}


def test_pins_that_do_not_fit_are_ignored():
    assert ids.table_ids(["A"], {"A": "Bad ID!"}) == {"A": "a"}
    assert ids.column_ids("t", ["A"], {"A": "x.y"}) == {"A": "t.a"}


def test_link_id():
    assert ids.link_id("pb.deal", "pb.company", ["pb.deal.companyid"]) == \
        "pb.deal>pb.company:companyid"


def make(data=None, tables=None):
    return build_dictionary(parse_ddl(DDL), data or {}, tables=tables)


def test_the_dictionary_carries_ids():
    d = make()
    company = next(t for t in d.tables if t.name == "PB.Company")
    assert company.id == "pb.company"
    assert [c.id for c in company.columns] == [
        "pb.company.companyid", "pb.company.vc_name", "pb.company.vc_name~2"]
    assert [k.id for k in d.links] == ["pb.deal>pb.company:companyid"]


def test_pinned_ids_survive_a_rename():
    data = {"tables": {"PB.Company": {"id": "pb.firm",
                                      "column_docs": {"VC Name": {"id": "fund_name"}}}}}
    company = next(t for t in make(data).tables if t.name == "PB.Company")
    assert company.id == "pb.firm"
    assert company.columns[1].id == "pb.firm.fund_name"


def test_scope_does_not_change_ids():
    whole = {t.name: t.id for t in make().tables}
    part = {t.name: t.id for t in make(tables=["PB.Deal"]).tables}
    assert part == {"PB.Deal": whole["PB.Deal"]}
