# DESIGN: Exclude tables and columns from a project

**PRD:** Pending — no formal PRD yet
**Branch:** feature/exclude-tables (from `development`)
**Status:** Draft (revised to add columns)

## Problem and audience
A project's tables and columns come from the DDL file uploaded when it was created (the app never edits it).
A real schema often holds tables and columns a reviewer does not need: backups, staging copies, audit and
housekeeping columns, things outside the scope of the data set (the Pitchbook workspace has 28 tables and 702
columns). Today everything is generated, drawn and documented; the only way to leave a table out is
`load.skip_tables`, which affects only the load step, and there is nothing for columns. People who set up and
review projects want to take tables and columns out without touching the DDL.

## Goals
- `exclude_tables` (top level): a list of `Name` or `schema.Name`.
- `exclude_columns` (per table, under `tables.<Table>`): a list of column names.
- Excluded tables and columns are left out of generation, the preview, checks, the diagram, the Documentation
  tab and every export made from it (dictionary, data model, ontology, LLM pack), and the load (an excluded
  column is omitted from the INSERT, so the database fills it with its default or NULL).
- A Tables panel on the Settings tab: tick tables to exclude, expand a table to tick columns, with counts and
  "Include again". Excluded items stay listed, greyed out, so they are easy to restore.
- Refuse, with the reason, anything that would break the data (rules below). The UI shows the reason and
  disables the box; the loader enforces the same rules and names the tables or columns, never data.
- The settings follow the usual draft, review and share steps. Clearing them restores everything, including
  the settings kept for the excluded items.

## Non-goals
- No change to the DDL file. No automatic removal of dependants and no dropping of links (refuse and list).
- No change to `load.skip_tables` (a table generated but not loaded).
- No "generate as empty but hidden" mode; no patterns or wildcards.

## Rules: what may not be excluded
Tables: a table that another included table points to (directly or through others) — reuses
`tableset.resolve_skip` / `must_also_skip`.

Columns (a column that is any of these is refused, and the reason is shown):
- part of the primary key;
- part of a foreign key, on either side (the child's link column, or a parent column another table points to,
  including declared links);
- NOT NULL with no default (an identity column counts as having one, but is normally a key anyway);
- part of a unique constraint;
- used by a rule, by a `*_link` generator of another column (gender/email links), or named in a CHECK
  constraint expression of the table.
So an excluded column is always one the database can fill by itself: nullable, or with a default.

## Constraints
- Settings only: names, never data; existing safety rules and leak checks apply unchanged.
- One definition of "which tables and columns are in the project", so no screen or export can disagree.
- Reuse `tableset.py` for names and dependants rather than copying it.
- Settings kept for an excluded item (volumes, generators, rules, presets, declared links, documentation)
  stay in the file and are ignored, so restoring loses nothing.

## Architecture
- **Config (`config/schema_build.py`, `config/loader.py`)**: add `exclude_tables` and
  `tables.<T>.exclude_columns`. The loader validates both (unknown names, the rules above) with errors on the
  setting's path, then sets `Config.schema` to a copy of the schema without the excluded tables and columns
  and records `Config.excluded` (tables and columns, resolved). Everything built from `Config.schema` (plan,
  generators, checks, preview, writers) needs no change; the loader works out the rules above from the full
  schema first.
- **Schema filter (`tableset.py` or a small `schema/exclusion.py`)**: `without_excluded(schema, tables,
  columns) -> Schema` and `protected_columns(schema, table, config) -> {column: reason}`, used by the
  loader and by every screen that parses the DDL itself.
- **Load (`loaders/*`)**: the SQL writers build INSERT column lists from the dataset's tables, which no longer
  contain the excluded columns. When the target table already exists (existing-schema mode), the omitted
  columns must be nullable or defaulted — guaranteed by the rules above for the DDL's own schema.
- **Entries that point at an excluded item** (volumes, presets, rules, declared links, fixed rows, column
  settings) are skipped and counted in a note ("3 settings refer to excluded items and are not used").
- **UI service/API**: the tables endpoint returns, per table, `excluded`, `required_by`, and its columns with
  `excluded` and `protected_reason` (empty when allowed). Edits use the existing
  `/config/{config}/edit` ops on `["exclude_tables"]` and `["tables", T, "exclude_columns"]`.
- **Settings tab (`settings.js`)**: Tables panel: search box, checkbox rows, expandable column lists,
  disabled boxes with their reason, "Exclude selected", "Include again", counts.
- **Screens that parse the DDL** (`ui/service.py`, `ui/assist.py`, `projectbundle.py`, `cli.py`) get the same
  filtered schema.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| What "remove" means | Exclude by setting, DDL untouched | Edit or replace the DDL; reuse `load.skip_tables` | Keeps the source of truth, reversible, reviewable; chosen with the user |
| Dependants | Refuse and list | Drop the link; cascade | No dangling keys or hidden loss; chosen with the user |
| Excluded column | Left out of the project entirely | Hide from documents only; generate NULL but hide | Chosen with the user; one meaning everywhere |
| Protected columns | PK, FK either side, NOT NULL without default, unique, rule/check use | Allow with a warning | Chosen with the user; guarantees the database can fill the column |
| Where applied | One schema filter in the loader plus a helper for screens | Filter in each screen and generator | A single definition prevents disagreement |
| Column setting location | `tables.<T>.exclude_columns` | Flat list of `Table.Column` strings | Avoids dotted-name ambiguity with schemas; matches the per-table layout |
| Settings for excluded items | Kept, ignored, counted in a note | Error on them; delete them | Restoring must not lose settings |
| UI | Tables panel with expandable columns on Settings | Remove buttons in the Documentation grid | One place, with restore; chosen with the user |

## Risks and open questions
- Detecting "named in a CHECK expression" and "used by a rule" is text matching on T-SQL and rule
  expressions: it may over-protect (a column whose name appears as a word in another context) but must not
  under-protect. Over-protection shows the reason, so it is visible. Verify on Pitchbook.
- A column excluded from the INSERT depends on the database default; a default expression we do not
  interpret (e.g. a function) is left to the database — that is the point, but untested against SQL Server here.
- Some screens parse the DDL themselves; each must apply the filter or it will still show the item. A test
  checks that no screen or export shows an excluded table or column.
- Existing projects have no keys, so nothing changes for them. Importing a bundle with the keys must run the
  same validation.
- Rules, presets and links that mention an excluded table are ignored with a count rather than an error
  (open question for review). A rule on an *included* table that names an excluded column makes that column
  protected, so it cannot reach that state.
- An excluded table that is also in `load.skip_tables`: harmless; the skip entry is ignored.
- Row-count totals in run and report screens drop the excluded tables.

## Success criteria
- Excluding a table with no dependants, or an allowed column, removes it from the diagram, dictionary, ontology,
  LLM pack, preview, generated files and the load; restoring brings all of it back with the old settings.
- Each protected case is refused in the UI (with the reason) and by the loader (with the names): primary key,
  foreign key either side, NOT NULL without default, unique, rule use, CHECK use, table with dependants.
- The Tables panel works in a real browser (tick, expand, disabled reasons, count, include again).
- A project loaded into SQLite with an excluded column succeeds and the column holds its default or NULL.
- Existing projects and tests unchanged; full suite and ruff clean; guide updated.
