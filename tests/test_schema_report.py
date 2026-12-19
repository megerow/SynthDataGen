import json
from pathlib import Path

import pytest

from synthgen.cli import main
from synthgen.config import load_config
from synthgen.engine import generate_dataset
from synthgen.schema import parse_ddl, parse_ddl_file
from synthgen.schema.report import LEVELS, build_report

EXAMPLES = Path(__file__).parent.parent / "examples"
AWKWARD = EXAMPLES / "awkward_schema" / "schema.sql"


def report_for(path, **kw):
    text = Path(path).read_text(encoding="utf-8")
    return build_report(parse_ddl(text), ddl_text=text, **kw)


def topics(report, level):
    return {i.topic for i in report.of_level(level)}


def messages(report, level):
    return " | ".join(i.message for i in report.of_level(level))


# --- reading the awkward schema ----------------------------


def test_the_awkward_schema_is_read_with_every_table(tmp_path):
    schema = parse_ddl_file(AWKWARD)
    assert set(schema.tables) == {"hr.employees", "billing.accounts", "billing.postings",
                                  "billing.cycle_a", "billing.cycle_b", "billing.codes"}
    employees = schema.table("hr.employees")
    assert "tenure_days" not in employees.column_names       # computed: left out
    assert "version_stamp" not in employees.column_names     # rowversion: left out
    assert employees.column("employee_id").identity
    assert employees.column("org_path").data_type == "HIERARCHYID"
    assert schema.table("billing.accounts").column("anything").data_type == "SQL_VARIANT"
    assert schema.table("billing.accounts").column("blob").length == -1


def test_unusual_types_keep_their_real_names():
    schema = parse_ddl("CREATE TABLE t (a HIERARCHYID NULL, b SQL_VARIANT NULL, c GEOGRAPHY NULL);")
    assert [c.data_type for c in schema.table("t").columns] == [
        "HIERARCHYID", "SQL_VARIANT", "GEOGRAPHY"]


# --- the report ----------------------------


def test_levels_are_ordered_problems_first():
    report = report_for(AWKWARD)
    order = [LEVELS.index(i.level) for i in report.items]
    assert order == sorted(order)


def test_the_unnamed_cycle_is_a_problem_with_advice():
    report = report_for(AWKWARD)
    assert "cycle between tables" in topics(report, "problem")
    cycle = next(i for i in report.of_level("problem") if i.topic == "cycle between tables")
    assert "billing.cycle_a" in cycle.message and "name" in cycle.advice.lower()
    assert report.has_problems


def test_a_named_cycle_only_needs_attention():
    ddl = ("CREATE TABLE a (id INT NOT NULL PRIMARY KEY, b_id INT NULL,"
           " CONSTRAINT fk_a_b FOREIGN KEY (b_id) REFERENCES b (id));"
           "CREATE TABLE b (id INT NOT NULL PRIMARY KEY, a_id INT NULL,"
           " CONSTRAINT fk_b_a FOREIGN KEY (a_id) REFERENCES a (id));")
    report = build_report(parse_ddl(ddl))
    assert not report.has_problems
    item = next(i for i in report.of_level("attention") if i.topic == "cycle between tables")
    assert "fk_a_b" in item.message and "break_fks" in item.advice


def test_attention_items_for_types_checks_and_filtered_indexes():
    report = report_for(AWKWARD)
    text = messages(report, "attention")
    assert "org_path (HIERARCHYID)" in text and "home (GEOGRAPHY)" in text
    assert "meta (XML)" in text and "blob (VARBINARY)" in text and "anything (SQL_VARIANT)" in text
    assert "DATEDIFF" in text                           # a CHECK the generator cannot enforce
    assert "filtered" in text                            # partial unique index


def test_notes_explain_what_is_skipped_or_automatic():
    report = report_for(AWKWARD)
    notes = messages(report, "note")
    assert "IDENTITY" in notes and "computed column" in notes and "rowversion" in notes
    assert "CREATE VIEW" in notes and "CREATE TRIGGER" in notes
    assert "have no name" in notes and "placeholder values" in notes
    views = next(i for i in report.of_level("note") if "CREATE VIEW" in i.message)
    assert "not read or created" in views.advice


def test_not_null_column_of_an_unsupported_type_is_a_problem():
    report = build_report(parse_ddl("CREATE TABLE t (id INT NOT NULL PRIMARY KEY, "
                                    "g GEOGRAPHY NOT NULL);"))
    assert "needs a generator" in topics(report, "problem")
    nullable = build_report(parse_ddl("CREATE TABLE t (id INT NOT NULL PRIMARY KEY, "
                                      "g GEOGRAPHY NULL);"))
    assert "needs a generator" in topics(nullable, "attention") and not nullable.has_problems


def test_an_unreadable_table_and_a_dangling_foreign_key_are_problems():
    ddl = ("CREATE TABLE ok (id INT NOT NULL PRIMARY KEY, bad_id INT NULL,"
           " CONSTRAINT fk_ok_bad FOREIGN KEY (bad_id) REFERENCES bad (id));"
           "CREATE TABLE bad (id INT NOT NULL, INDEX ix NONCLUSTERED COLUMNSTORE (id));")
    report = build_report(parse_ddl(ddl))
    assert {"table not read", "missing table"} <= topics(report, "problem")


def test_azure_findings_appear_only_when_asked_for():
    ddl = "CREATE TABLE t (id INT NOT NULL PRIMARY KEY);\nCREATE ASSEMBLY a FROM 'x.dll';"
    assert "Azure SQL Database" not in topics(build_report(parse_ddl(ddl), ddl_text=ddl),
                                              "problem")
    azure = build_report(parse_ddl(ddl), ddl_text=ddl, azure=True)
    assert "Azure SQL Database" in topics(azure, "problem")


def test_a_clean_schema_has_no_problems_or_attention():
    report = report_for(EXAMPLES / "legal_schema" / "schema.sql")
    assert not report.has_problems and report.of_level("attention") == []


def test_the_ssms_script_reads_cleanly_with_only_notes():
    report = report_for(EXAMPLES / "ssms_style" / "schema.sql")
    assert not report.has_problems and report.of_level("attention") == []
    assert "identity column" in topics(report, "note")


def test_report_serializes_for_the_ui():
    data = build_report(parse_ddl_file(AWKWARD)).to_dict()
    assert data["tables"] == 6 and data["items"][0]["level"] == "problem"
    json.dumps(data)


# --- the engine copes with what the report flags ----------------------------


def test_nullable_columns_of_unsupported_types_are_left_null_with_a_note(tmp_path):
    (tmp_path / "s.sql").write_text(
        "CREATE TABLE t (id INT NOT NULL PRIMARY KEY, g GEOGRAPHY NULL, x XML NULL);",
        encoding="utf-8")
    (tmp_path / "c.yaml").write_text(
        "version: 1\nseed: 1\nschema: {ddl: s.sql}\nvolumes: {t: 4}\n", encoding="utf-8")
    ds = generate_dataset(load_config(tmp_path / "c.yaml"))
    assert all(r["g"] is None for r in ds.tables["t"].rows)
    assert any("'g' (GEOGRAPHY)" in w and "left NULL" in w for w in ds.warnings)


def test_not_null_columns_of_unsupported_types_still_stop_generation(tmp_path):
    from synthgen.engine import GenerationError

    (tmp_path / "s.sql").write_text(
        "CREATE TABLE t (id INT NOT NULL PRIMARY KEY, g GEOGRAPHY NOT NULL);", encoding="utf-8")
    (tmp_path / "c.yaml").write_text(
        "version: 1\nseed: 1\nschema: {ddl: s.sql}\nvolumes: {t: 4}\n", encoding="utf-8")
    with pytest.raises(GenerationError, match="configure a generator"):
        generate_dataset(load_config(tmp_path / "c.yaml"))


# --- CLI ----------------------------


def test_cli_prints_sections_and_exits_nonzero_for_problems(capsys):
    assert main(["check-schema", str(AWKWARD)]) == 1
    out = capsys.readouterr().out
    assert "PROBLEMS: fix these before generating (1)" in out
    assert "NEEDS ATTENTION" in out and "NOTES" in out and "what to do:" in out


def test_cli_exit_zero_for_a_schema_without_problems_and_accepts_a_config(capsys):
    assert main(["check-schema", str(EXAMPLES / "legal_schema" / "config.yaml")]) == 0
    assert "NOTES" in capsys.readouterr().out


def test_cli_json_and_error_paths(capsys, tmp_path):
    assert main(["check-schema", str(AWKWARD), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["tables"] == 6
    assert main(["check-schema", str(tmp_path / "missing.sql")]) == 1
    assert "cannot read" in capsys.readouterr().err


SSMS_SCRIPT = r"""
USE [master]
GO
/****** Object:  Database [Demo]    Script Date: 1/1/2026 10:00:00 AM ******/
CREATE DATABASE [Demo]
 CONTAINMENT = NONE
 ON  PRIMARY
( NAME = N'Demo', FILENAME = N'C:\Data\Demo.mdf' , SIZE = 8192KB , FILEGROWTH = 65536KB )
GO
ALTER DATABASE [Demo] SET COMPATIBILITY_LEVEL = 160
GO
ALTER DATABASE [Demo] SET ANSI_NULLS OFF
GO
ALTER DATABASE [Demo] SET QUERY_STORE = ON
GO
USE [Demo]
GO
/****** Object:  User [demo_user]    Script Date: 1/1/2026 10:00:00 AM ******/
CREATE USER [demo_user] FOR LOGIN [demo_user] WITH DEFAULT_SCHEMA=[dbo]
GO
ALTER ROLE [db_owner] ADD MEMBER [demo_user]
GO
EXEC sys.sp_addrolemember @rolename = N'db_owner', @membername = N'demo_user'
GO
/****** Object:  Table [dbo].[Item]    Script Date: 1/1/2026 10:00:00 AM ******/
SET ANSI_NULLS ON
GO
SET QUOTED_IDENTIFIER ON
GO
CREATE TABLE [dbo].[Item](
    [ItemId] [int] IDENTITY(1,1) NOT NULL,
    [Status] [utinyint] NOT NULL,
    [Flag] [boolean] NOT NULL,
 CONSTRAINT [PK_Item] PRIMARY KEY CLUSTERED ([ItemId] ASC)
) ON [PRIMARY]
GO
/****** Object:  Index [IX_Item_Status]    Script Date: 1/1/2026 10:00:00 AM ******/
CREATE NONCLUSTERED INDEX [IX_Item_Status] ON [dbo].[Item] ([Status] ASC)
GO
/****** Object:  StoredProcedure [dbo].[GetItems]    Script Date: 1/1/2026 10:00:00 AM ******/
SET ANSI_NULLS ON
GO
CREATE PROCEDURE [dbo].[GetItems] @Min INT AS
BEGIN
    IF @Min < 1 SET @Min = 1;
    SELECT * FROM dbo.Item WHERE ItemId >= @Min;
END
GO
"""


def test_an_ssms_script_is_summarised_not_listed_line_by_line():
    report = build_report(parse_ddl(SSMS_SCRIPT), ddl_text=SSMS_SCRIPT)
    assert report.tables == 1
    assert not report.has_problems
    # nothing here can affect the data, so nothing should ask for the analyst's attention
    assert not [i for i in report.of_level("attention")], \
        [(i.topic, i.message[:60]) for i in report.of_level("attention")]
    topics_seen = {i.topic for i in report.items}
    assert {"database settings ignored", "users and permissions not created",
            "not created", "type treated as another"} <= topics_seen
    assert len(report.items) < 14                       # the raw script has dozens of statements
    settings = next(i for i in report.items if i.topic == "database settings ignored")
    assert "not its tables" in settings.advice


def test_a_statement_that_could_matter_is_still_reported_on_its_own():
    ddl = ("CREATE TABLE a (id INT NOT NULL PRIMARY KEY);\n"
           "ALTER TABLE a SWITCH PARTITION 1 TO a_archive;")
    report = build_report(parse_ddl(ddl), ddl_text=ddl)
    skipped = [i for i in report.of_level("attention") if "ALTER TABLE" in i.message]
    assert len(skipped) == 1 and skipped[0].topic == "statement skipped"


def test_preview_warnings_are_condensed_to_a_few_lines():
    from synthgen.schema.report import condense_warnings

    raw = [str(w) for w in parse_ddl(SSMS_SCRIPT).warnings]
    short = condense_warnings(raw)
    assert len(raw) > len(short)
    text = " | ".join(short)
    assert "COMPATIBILITY_LEVEL" not in text and "CREATE PROCEDURE" not in text
    assert "database settings were ignored" in text or "setting statement(s) were ignored" in text
    assert "UTINYINT is not a SQL Server type" in text      # useful, so kept as written
    assert "identity column(s)" in text
    # a warning that could matter is passed through unchanged
    odd = ["[t] column 'g' (GEOGRAPHY) has no default generator; it is left NULL"]
    assert condense_warnings(odd) == odd


FILTERED = ("CREATE TABLE m (id INT NOT NULL PRIMARY KEY, gid NVARCHAR(10) NULL, s INT NULL);\n"
            "CREATE UNIQUE NONCLUSTERED INDEX ix_gid ON m (gid) WHERE (gid IS NOT NULL);\n")


def test_a_unique_index_filtered_to_non_null_rows_is_enforced_for_those_rows():
    table = parse_ddl(FILTERED).table("m")
    assert [(u.columns, u.ignore_nulls) for u in table.uniques] == [(("gid",), True)]
    assert not parse_ddl(FILTERED).warnings
    other = parse_ddl(FILTERED.replace("gid IS NOT NULL", "s = 1"))
    assert not other.table("m").uniques and any("filtered" in w.message for w in other.warnings)


def test_generation_keeps_non_empty_values_different_and_allows_many_empty_ones(tmp_path):
    (tmp_path / "s.sql").write_text(FILTERED, encoding="utf-8")
    (tmp_path / "c.yaml").write_text(
        "version: 1\nseed: 3\nschema: {ddl: s.sql}\nvolumes: {m: 40}\n"
        "tables:\n  m:\n    columns:\n"
        "      gid: {generator: choice, values: [a, b, c, d, e, f, g, h, i, j], null_rate: 0.8}\n",
        encoding="utf-8")
    ds = generate_dataset(load_config(tmp_path / "c.yaml"))
    values = [r["gid"] for r in ds.tables["m"].rows]
    present = [v for v in values if v is not None]
    assert len(present) == len(set(present))              # no duplicates where there is a value
    assert values.count(None) > 1                          # but many empty ones are fine
    from synthgen.validators import run_validators

    assert run_validators(ds).passed


def test_an_ssms_filtered_index_with_trailing_options_is_still_recognised():
    ddl = ("CREATE TABLE m (id INT NOT NULL PRIMARY KEY, gid NVARCHAR(10) NULL);\nGO\n"
           "CREATE UNIQUE NONCLUSTERED INDEX [IX_m_gid] ON [dbo].[m]\n(\n\t[gid] ASC\n)\n"
           "WHERE ([gid] IS NOT NULL)\nWITH (STATISTICS_NORECOMPUTE = OFF, IGNORE_DUP_KEY = OFF, "
           "ONLINE = OFF) ON [PRIMARY]\nGO\n")
    uniques = parse_ddl(ddl).table("m").uniques
    assert [(u.columns, u.ignore_nulls) for u in uniques] == [(("gid",), True)]
