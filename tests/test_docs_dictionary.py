"""The data dictionary: schema facts, generator summaries (names only) and descriptions."""

from synthgen.docs.dictionary import build_dictionary
from synthgen.schema import parse_ddl
from synthgen.schema.declared import apply_declared_fks

DDL = """
CREATE TABLE PB.Company (
    CompanyID INT NOT NULL PRIMARY KEY, Name NVARCHAR(80) NOT NULL, Notes NVARCHAR(MAX) NULL,
    Revenue DECIMAL(12, 2) NULL);
CREATE TABLE PB.Deal (
    DealID INT IDENTITY(1,1) NOT NULL PRIMARY KEY, CompanyID INT NOT NULL, Stage VARCHAR(20) NULL,
    CONSTRAINT FK_Deal_Company FOREIGN KEY (CompanyID) REFERENCES PB.Company (CompanyID));
CREATE TABLE PB.Note (NoteID INT NOT NULL PRIMARY KEY, DealID INT NULL);
"""
DECLARED = [{"table": "PB.Note", "columns": ["DealID"],
             "references": {"table": "PB.Deal", "columns": ["DealID"]}}]


def make(data=None, tables=None):
    schema = parse_ddl(DDL)
    apply_declared_fks(schema, list(DECLARED))
    return build_dictionary(schema, data or {}, tables=tables)


def table(d, name):
    return next(t for t in d.tables if t.name == name)


def column(d, tname, cname):
    return next(c for c in table(d, tname).columns if c.name == cname)


def test_schema_facts():
    d = make()
    assert [t.name for t in d.tables] == ["PB.Company", "PB.Deal", "PB.Note"]
    name = column(d, "PB.Company", "Name")
    assert (name.data_type, name.nullable, name.primary_key) == ("NVARCHAR(80)", False, False)
    assert column(d, "PB.Company", "Notes").data_type == "NVARCHAR(MAX)"
    assert column(d, "PB.Company", "Revenue").data_type == "DECIMAL(12,2)"
    assert column(d, "PB.Company", "CompanyID").primary_key is True
    assert column(d, "PB.Deal", "DealID").identity is True


def test_links_and_cardinality_from_ddl_and_declared():
    d = make()
    ddl_link = column(d, "PB.Deal", "CompanyID")
    assert ddl_link.links_to == ["PB.Company.CompanyID"]
    assert ddl_link.link_declared is False
    declared = column(d, "PB.Note", "DealID")
    assert declared.links_to == ["PB.Deal.DealID"] and declared.link_declared is True
    by_child = {(k.child, k.columns): k for k in d.links}
    assert by_child[("PB.Deal", ("CompanyID",))].optional is False
    assert by_child[("PB.Note", ("DealID",))].optional is True
    assert by_child[("PB.Note", ("DealID",))].declared is True


def test_generator_summary_has_names_and_numbers_but_no_values():
    data = {"tables": {"PB.Deal": {"columns": {
        "Stage": {"generator": "choice", "values": ["Seed", "SeriesA", "SeriesB"],
                  "null_rate": 0.1},
        "DealID": {"generator": "sequence", "start": 100, "step": 5}}},
        "PB.Company": {"columns": {
            "Name": {"generator": "text", "mode": "pool", "pool": "company_names"},
            "Revenue": {"generator": "decimal_range", "min": 1, "max": 99,
                        "distribution": "revenue_dist"}}}}}
    d = make(data)
    stage = column(d, "PB.Deal", "Stage")
    assert stage.generator == "choice"
    assert stage.settings["values"] == "3 values"
    assert stage.settings["null_rate"] == "0.1"
    assert "Seed" not in repr(stage) and "SeriesB" not in repr(stage)
    assert column(d, "PB.Deal", "DealID").settings == {"start": "100", "step": "5"}
    assert column(d, "PB.Company", "Name").settings["pool"] == "company_names"
    assert column(d, "PB.Company", "Revenue").settings["distribution"] == "revenue_dist"
    assert column(d, "PB.Company", "Notes").generator == ""        # default generator


def test_constant_and_listed_values_are_not_copied():
    data = {"tables": {"PB.Deal": {"columns": {
        "Stage": {"generator": "constant", "value": "SECRET-LOOKING"}}}}}
    d = make(data)
    assert "SECRET-LOOKING" not in repr(d)
    assert column(d, "PB.Deal", "Stage").generator == "constant"


def test_descriptions_and_labels():
    data = {"tables": {"PB.Company": {
        "description": "A fictional company.", "label": "Company",
        "column_docs": {"Name": {"description": "Trading name.", "label": "Name"}}}}}
    d = make(data)
    assert table(d, "PB.Company").description == "A fictional company."
    assert table(d, "PB.Company").label == "Company"
    assert column(d, "PB.Company", "Name").description == "Trading name."
    assert column(d, "PB.Company", "Revenue").description == ""
    assert table(d, "PB.Deal").description == ""


def test_scope_keeps_only_chosen_tables_and_links_between_them():
    d = make(tables=["PB.Deal", "PB.Company"])
    assert [t.name for t in d.tables] == ["PB.Company", "PB.Deal"]
    assert [(k.parent, k.child) for k in d.links] == [("PB.Company", "PB.Deal")]


def test_bad_config_shapes_are_ignored_not_raised():
    for data in ({"tables": []}, {"tables": {"PB.Deal": "x"}},
                 {"tables": {"PB.Deal": {"columns": {"Stage": 5}, "column_docs": []}}}):
        assert [t.name for t in make(data).tables] == ["PB.Company", "PB.Deal", "PB.Note"]


def test_output_is_deterministic():
    assert make() == make()


# --- schema-context-accuracy: CHECK values, checks, unique, range, approximate rows -------------

CHECKED_DDL = """
CREATE TABLE dbo.Account (
    AccountID INT NOT NULL PRIMARY KEY,
    Code VARCHAR(12) NOT NULL UNIQUE,
    Status VARCHAR(20) NOT NULL CHECK (Status IN ('active', 'inactive', 'archived')),
    Tier INT NULL,
    OpenedOn DATE NOT NULL, ClosedOn DATE NULL, Rate DECIMAL(9,2) NOT NULL,
    CONSTRAINT ck_tier CHECK (Tier = 1 OR Tier = 2 OR Tier IS NULL),
    CONSTRAINT ck_dates CHECK (ClosedOn IS NULL OR ClosedOn >= OpenedOn),
    CONSTRAINT ck_rate CHECK (Rate > 0));
"""


def make_checked(data=None, ddl=CHECKED_DDL):
    return build_dictionary(parse_ddl(ddl), data or {})


def test_allowed_values_come_from_ddl_check_constraints():
    d = make_checked()
    assert column(d, "Account", "Status").allowed_values == ["active", "inactive", "archived"]
    assert column(d, "Account", "Tier").allowed_values == [1, 2]
    assert column(d, "Account", "Rate").allowed_values == []
    assert column(d, "Account", "Status").values_truncated is False


def test_checks_that_are_not_value_lists_are_kept_as_text():
    checks = table(make_checked(), "Account").checks
    assert any("ClosedOn" in c and "OpenedOn" in c for c in checks)
    assert any("Rate > 0" in c for c in checks)
    assert not any("Status" in c or "Tier" in c for c in checks)
    assert all("\n" not in c for c in checks)


def test_allowed_values_are_capped():
    many = ", ".join(f"'v{i}'" for i in range(80))
    long = "'" + "x" * 200 + "'"
    ddl = (f"CREATE TABLE dbo.T (ID INT NOT NULL PRIMARY KEY, "
           f"A VARCHAR(250) NULL CHECK (A IN ({many})), "
           f"B VARCHAR(250) NULL CHECK (B IN ('ok', {long})));")
    d = make_checked(ddl=ddl)
    a, b = column(d, "T", "A"), column(d, "T", "B")
    assert len(a.allowed_values) == 50 and a.values_truncated is True
    assert b.allowed_values == ["ok"] and b.values_truncated is True


def test_unique_columns_are_marked():
    d = make_checked()
    assert column(d, "Account", "Code").unique is True
    assert column(d, "Account", "Status").unique is False


def test_range_comes_from_generator_numbers_only():
    data = {"tables": {"Account": {"columns": {
        "Rate": {"generator": "decimal_range", "min": 10, "max": 450, "null_rate": 0.1},
        "OpenedOn": {"generator": "date_range", "start": "2005-01-01", "end": "2024-12-31"}}}}}
    d = make_checked(data)
    assert column(d, "Account", "Rate").range == {"min": "10", "max": "450"}
    assert column(d, "Account", "OpenedOn").range == {"start": "2005-01-01",
                                                          "end": "2024-12-31"}
    assert column(d, "Account", "Code").range == {}


def test_approximate_rows_come_from_volumes():
    assert table(make_checked({"volumes": {"Account": 250}}), "Account").approx_rows == 250
    assert table(make_checked({"volumes": {"Account": 7}}), "Account").approx_rows == 7
    assert table(make_checked({"default_volume": 40}), "Account").approx_rows == 40
    assert table(make_checked(), "Account").approx_rows is None
    assert table(make_checked({"volumes": {"Account": "lots"}}),
                 "Account").approx_rows is None


def test_config_choice_values_never_become_allowed_values():
    data = {"tables": {"Account": {"columns": {
        "Code": {"generator": "choice", "values": ["CFG-ONLY-1", "CFG-ONLY-2"]}}}}}
    d = make_checked(data)
    assert column(d, "Account", "Code").allowed_values == []
    assert "CFG-ONLY" not in repr(d)
