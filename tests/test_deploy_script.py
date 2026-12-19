"""The schema script written next to exported data names no database and holds only the schema."""

from synthgen.schema import parse_ddl
from synthgen.schema.deploy_script import deployable_ddl

SSMS = """\
USE [master]
GO
/****** Object:  Database [Source_DB]    Script Date: 1/1/2026 ******/
CREATE DATABASE [Source_DB]
GO
ALTER DATABASE [Source_DB] SET COMPATIBILITY_LEVEL = 160
GO
ALTER DATABASE [Source_DB] SET ANSI_NULLS OFF
GO
USE [Source_DB]
GO
SET ANSI_NULLS ON
GO
SET QUOTED_IDENTIFIER ON
GO
CREATE SCHEMA [sales]
GO
CREATE TABLE [dbo].[Client](
    [ClientId] [int] NOT NULL,
    [Name] [nvarchar](100) NOT NULL,
 CONSTRAINT [PK_Client] PRIMARY KEY CLUSTERED ([ClientId] ASC)
) ON [PRIMARY]
GO
CREATE TABLE [sales].[Invoice](
    [InvoiceId] [int] NOT NULL,
    [ClientId] [int] NOT NULL,
 CONSTRAINT [PK_Invoice] PRIMARY KEY CLUSTERED ([InvoiceId] ASC)
) ON [PRIMARY]
GO
ALTER TABLE [sales].[Invoice] WITH CHECK ADD CONSTRAINT [FK_Invoice_Client]
    FOREIGN KEY([ClientId]) REFERENCES [dbo].[Client] ([ClientId])
GO
ALTER TABLE [sales].[Invoice] CHECK CONSTRAINT [FK_Invoice_Client]
GO
CREATE NONCLUSTERED INDEX [IX_Invoice_Client] ON [sales].[Invoice] ([ClientId])
GO
CREATE VIEW [dbo].[ClientNames] AS SELECT [Name] FROM [dbo].[Client]
GO
CREATE PROCEDURE [dbo].[Touch] AS BEGIN SELECT 1; END
GO
CREATE USER [someone] FOR LOGIN [someone]
GO
EXEC sys.sp_addrolemember N'db_datareader', N'someone'
GO
USE [master]
GO
ALTER DATABASE [Source_DB] SET READ_WRITE
GO
"""


def test_no_database_name_or_setup_statement_survives():
    script, left = deployable_ddl(SSMS)
    assert "Source_DB" not in script
    for banned in ("CREATE DATABASE", "ALTER DATABASE", "USE [", "CREATE USER", "sp_addrolemember",
                   "CREATE VIEW", "CREATE PROCEDURE"):
        assert banned not in script, banned
    assert left["database_setup"] >= 4 and left["views_procedures_triggers"] == 2


def test_tables_keys_indexes_and_the_set_lines_are_kept_in_order():
    script, _ = deployable_ddl(SSMS)
    order = [script.index(s) for s in (
        "SET ANSI_NULLS ON", "CREATE SCHEMA [sales]", "CREATE TABLE [dbo].[Client]",
        "CREATE TABLE [sales].[Invoice]", "FOREIGN KEY", "CHECK CONSTRAINT",
        "CREATE NONCLUSTERED INDEX")]
    assert order == sorted(order)
    # every statement ends its own batch, so CREATE SCHEMA is alone in one
    assert script.count("GO") >= 8 and "CREATE SCHEMA [sales]\nGO" in script


def test_the_script_still_describes_the_same_schema():
    original = parse_ddl(SSMS)
    again = parse_ddl(deployable_ddl(SSMS)[0])
    assert sorted(again.tables) == sorted(original.tables)
    for name, table in original.tables.items():
        assert [c.name for c in again.tables[name].columns] == [c.name for c in table.columns]
        assert [f.ref_table for f in again.tables[name].foreign_keys] == [
            f.ref_table for f in table.foreign_keys]


def test_it_says_what_it_left_out_and_that_there_is_no_use_statement():
    script, _ = deployable_ddl(SSMS)
    first = script.splitlines()[:3]
    assert "no USE statement" in first[1] and "Left out of the original script" in first[2]


def test_a_script_with_only_tables_is_unchanged_in_substance():
    plain = "CREATE TABLE dbo.T (Id INT NOT NULL PRIMARY KEY);\n"
    script, left = deployable_ddl(plain)
    assert "CREATE TABLE dbo.T" in script and sum(left.values()) == 0
    assert "Left out" not in script
