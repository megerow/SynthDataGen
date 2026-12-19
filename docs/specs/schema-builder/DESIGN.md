# DESIGN: Schema builder — add tables and columns in the UI, or start a project blank

**PRD:** Pending — no formal PRD yet
**Branch:** feature/schema-builder (from `development`)
**Status:** Draft

## Problem and audience
A project's tables come only from an uploaded DDL file, and the app never edits it. To add a column or a table
that the imported SQL does not have (a field a report needs, a lookup table, a whole data set modelled by hand),
a person has to change the SQL outside the tool and re-import. There is also no way to start without SQL.
Audience: analysts who set up and review projects, and anyone who wants to design a fictional data set from
nothing.

## Goals
- Add tables, and add columns to tables that are already in the DDL, from the Settings tab.
- Start a project blank (no SQL) and build its tables entirely in the UI.
- A builder covering: table and column names, type (with length, or precision and scale), nullable, default,
  identity, primary key, unique constraints, and links to other tables.
- Everything added behaves like any other table or column: generators, rules, volumes, the diagram, the
  Documentation tab and exports, exclusions, checks, preview, run output and loads.
- A **Download DDL** button: a T-SQL script of the project's schema (the imported DDL plus the additions, or the
  additions alone in a blank project), for a database team.
- Changes follow the usual draft, review and adoption steps; anyone can draft, an approver adopts.

## Non-goals
- No editing or deleting of what the imported DDL already defines (types, keys, existing columns): additions only.
  Hiding existing items is already possible with exclusions.
- No CHECK constraints, computed columns, indexes, views or procedures in the builder.
- No writing back into `schema.sql`; no importing the builder's model into a different project.
- No changing a database that already holds the tables: this tool only generates data and, on request, creates
  the tables it loads into.

## Constraints
- Names only, never data. Names typed into the builder are checked against the locked denylist and the
  real-identifier rules, as descriptions are; errors name the place, never the term.
- Identifier rules: letters, digits and underscores, starting with a letter or underscore, up to 128 characters,
  with an optional schema prefix for tables. This keeps every generated script free of quoting surprises.
- Defaults are limited to a safe set (a number, a quoted string, NULL, `GETDATE()`, `SYSUTCDATETIME()`,
  `NEWID()`, 0/1): nothing is run, but the text is written into a script a person may run.
- Types limited to those the generators understand (`type_category`), so every added column can be generated.
- Existing projects have no `schema.added` key and must behave exactly as before.

## Architecture
- **Settings model (`config/schema_build.py`, `config/loader.py`)**: a new `schema.added` section:
  ```yaml
  schema:
    ddl: schema.sql
    added:
      tables:
        Matter:                       # Name or schema.Name
          columns:
            - {name: MatterID, type: INT, nullable: false, identity: true}
            - {name: Title, type: NVARCHAR, length: 120, nullable: false, default: "''"}
          primary_key: [MatterID]
          unique: [[Title]]
          links:                      # real foreign keys, written to the script
            - {columns: [ClientID], references: {table: Client, columns: [ClientID]}}
      columns:                        # extra columns on tables the DDL already defines
        PB.Company:
          - {name: Region, type: NVARCHAR, length: 40, nullable: true}
  ```
  The loader validates it (names, types, a primary key that names real columns, links to real tables and
  columns of matching types, no duplicates with existing columns, added columns on DDL tables must be nullable
  or have a default) and builds the schema in this order: parse DDL, add the new tables and columns, apply
  declared links, then exclusions. Everything built from `Config.schema` needs no change.
- **Model helper (`schema/additions.py`, new)**: `apply_additions(schema, added) -> list[Problem]` building
  `Table` and `Column` objects (links as ordinary `ForeignKey`, `declared=False`); and `additions_tsql(added,
  schema)`: `CREATE TABLE` for added tables (parents first) and `ALTER TABLE ... ADD` for added columns, reusing
  the T-SQL emitter in `schema/tsql.py`.
- **Blank project**: `Workspace.create_project` accepts no DDL: it writes a `schema.sql` holding one comment
  line, and a starter config with `schema.added: {tables: {}}` and a `default_volume`. Project import and the
  "no tables" warnings accept a project whose tables are all added.
- **Loads and files**: `SQL Server` loads and `write_schema_files` use `deployable_ddl(DDL text)` followed by
  `additions_tsql(...)`; the SQLite loader and `emit_sqlite` already work from the schema model, so added items
  appear without change. The audit manifest records a hash of the additions.
- **Download DDL**: `GET /api/projects/{name}/ddl?config=` returns the same script (this user's draft when there
  is one).
- **UI (`settings.js`, `schemabuilder.js`, new)**: a **Schema** section on Settings listing added tables and
  columns, with **Add table**, **Add column** (on any table) and remove for items the user added. A native
  `<dialog>` edits one table (name, columns table with type, length or precision, nullable, default, identity,
  key and unique ticks, links to other tables via the existing link picker). Edits save as ordinary draft
  edits to `schema.added`. A **Start blank** choice on the new-project page.
- **Safety**: `description_leaks` style check for names on save and at load; the assistant is told only the
  names (already allowed) and is never sent defaults or data.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Where additions live | In the settings (`schema.added`), draft, review, adopt | Rewrite `schema.sql`; both | Keeps the shared DDL file untouched and reviewable like all other settings; chosen with the user |
| Scope | Tables, columns, PK, unique, links | Names and types only; everything the parser reads | Chosen with the user; models a typical schema without CHECK/computed columns |
| Blank start and DDL out | Both | Blank only; additions only | Chosen with the user; a blank project is only useful if the model can leave the tool |
| Added links | Real foreign keys in the model and script | Declared (generation-only) links | A designed schema's links belong in the script; declared links stay for undeclared DDL links |
| Existing DDL items | Not editable, additions only | Edit in place | Avoids a merge of two sources of truth; exclusions cover hiding |
| Added columns on DDL tables | Nullable or with a default | Any column | A script that adds a required column with no default fails on a table that already has rows |
| Who | Anyone drafts, approver adopts | Approvers only | Chosen with the user |

## Risks and open questions
- Several places read the DDL text directly (SQL Server load, deploy script, Azure SQL check, schema report, the
  `check-schema` command, project bundles). Each must either use the combined schema or be told it sees the DDL
  only; the plan lists them and a test checks that an added table reaches each output.
- SQL Server loading into an existing database that lacks the added columns will fail at insert time: the
  existing-schema mode must report missing columns clearly; I have only SQLite to test loads here.
- Large models make the settings file long and hard to hand-edit; the builder is the intended way to edit them.
- Round trip: a blank project's script has no data types beyond the supported set; check that `parse_ddl` reads
  the emitted script back to the same schema (a test).
- Bundles exported from this version and imported by an older version would refuse the unknown `schema.added`
  key with a clear message; acceptable.
- The new-project page and the Documentation/diagram screens must cope with a project that has no DDL tables.
- Name collision rules across schemas and case (SQL Server is case-insensitive) must be consistent with the
  existing duplicate-name handling.

## Success criteria
- A blank project: add two tables with a link, set generators and volumes, preview, run, and the output has the
  tables; Download DDL gives a script that `parse_ddl` reads back to the same tables, columns, keys and links,
  and that SQLite loads (SQL Server script text checked, not run).
- An imported project: add a nullable column and a new table linked to an existing table; they appear in the
  diagram, the dictionary, generation and the load, and in Download DDL after the original script.
- Every refused input (bad name, duplicate, unknown type, a required column without default on a DDL table,
  a link to a missing column, a name matching the denylist) is explained next to the field and by the loader.
- Existing projects and tests unchanged; full suite and ruff clean; browser check for the builder; guide updated.
