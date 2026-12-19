# DESIGN: Empty tables first, and skip tables, when loading SQL Server or SQLite

**PRD:** Pending — no formal PRD yet (request from the owner, 2026-11-13)
**Branch:** feature/empty-and-skip-tables
**Status:** Implemented

## Problem and audience

Loading into a database whose tables already exist (*existing schema*) stops with "table X is not
empty; refusing to load" whenever an earlier load left rows behind. The tool never deletes rows, so
the person has to write and run `DELETE` statements by hand, in the right order, with the right
permissions. Separately, a schema often has tables the person does not want touched (an Entity
Framework migrations table, backup copies, tables owned by another team), but the tool always
creates and loads every table in the DDL.

Audience: developers and analysts loading a dev SQL Server; the owner who sets the locked safety
settings.

## Goals

1. An opt-in **"empty these tables first"** for a SQL Server load into an existing schema: the tool
   deletes the rows of the tables it is about to load, then loads them, in one transaction.
2. A **skip list**: tables left out of a SQL Server load entirely. When the tool creates the schema,
   skipped tables are not created; when tables already exist, skipped tables are not emptied, not
   checked for emptiness, and not loaded.
3. Skip is chosen three ways: `load: {skip_tables: [...]}` in the config (saved with the project),
   a "Tables to skip" checklist on the Run screen (this run only), and `--skip-table NAME`
   (repeatable) on the command line. The three are combined.
4. The same two options for a **SQLite** load (see *SQLite* below): skip tables, load into tables
   that already exist, and empty them first.
5. Emptying is gated: off unless the owner enables it in the locked safety settings; the run screen
   shows exactly which tables and how many rows will be deleted, and the person types the database
   name to confirm.

## Non-goals

- SQLite keeps its existing `--replace` (drop and recreate the dataset's tables) unchanged.
- No `DROP` or `TRUNCATE`, no deleting from tables outside the dataset, no deleting by condition.
  Only whole-table `DELETE FROM` of tables this load is about to fill.
- No reading keys from a skipped parent to keep generated child rows valid (see decisions).
- Skipping does not change what is generated or validated; it only changes what is loaded.
- Not authentication: "who may" is the locked setting, not a login.

## Constraints

- CLAUDE.md: no real data in code, tests or config; no production database connection in the core
  generator (these changes are in the loader only, which already connects only to allowlisted dev
  servers); credentials never stored.
- Existing rules stay: allowlisted hosts only, encrypted connection, DDL statement classification.
  The DDL guard still refuses `DROP` / `TRUNCATE` / `DELETE` found in the *schema script*; the new
  `DELETE` is issued by the loader itself, never taken from a script.
- Defaults are unchanged: with nothing set, behaviour is exactly as today.

## Architecture

**Skip list.** `SqlServerLoader` gets `skip_tables` (a set of table names, case-insensitive,
matched on bare name or `schema.name`). Resolution happens once, before any SQL:
- every name must be a table in the dataset (unknown name → error naming the nearest table);
- **closure check:** if a skipped table is referenced by a foreign key from a table that is *not*
  skipped, refuse and list the tables that must also be skipped (generated child rows would point at
  parent rows that were never loaded);
- skipped tables are removed from the load plan, the counts verified afterwards, the emptiness
  check, the empty-first step, and the identity/deferred-key steps.

**Creating the schema with a skip list.** `plan_ddl` already splits the script into statements and
classifies them. It gains the skip set: a `CREATE TABLE` for a skipped table, and any `ALTER TABLE`
or `CREATE INDEX` on one, is dropped from the run list with a note ("skipped table X"). A foreign
key from a skipped table to a loaded one disappears with the skipped table's `CREATE`; a foreign
key *to* a skipped table cannot exist among loaded tables, by the closure check.

**Existing schema with a skip list.** Skipped tables are not required to exist, are not checked
for emptiness, and are left untouched.

**Emptying first.** New loader option `empty_first` (command line `--empty-first`, run field
`empty_first`). Only meaningful with an existing schema (when the tool creates tables it already
refuses a non-empty target unless `replace` applies); combining it with creating tables is an
error that says so. Sequence, inside the load's transaction:
1. work out the tables to empty = tables in the dataset, minus skipped, minus protected;
2. refuse if any of them is referenced by a foreign key from a table outside the empty set that
   holds rows (a `DELETE` would fail or orphan data); list those tables;
3. `DELETE FROM` each, children before parents (the reverse of the load order);
4. continue with the normal load; any failure rolls back the deletes too.

**Protected tables.** `__EFMigrationsHistory` and any table named in the locked
`protected_tables` list are never emptied. If a protected table is in the dataset and is not empty,
the load refuses and says to skip it or empty it by hand (it is not silently skipped, so nothing
is half-loaded).

**Locked settings.** Two new fields in `safety.yaml`: `allow_empty_tables` (bool, default `false`)
and `protected_tables` (list of exact table names, default `[]`; `__EFMigrationsHistory` is always
protected). `--empty-first` with `allow_empty_tables: false` refuses with the setting's name, as
Windows sign-in does today. Validation rejects wildcards and non-strings, like the other lists.

**Typed confirmation and the dry-run.** Both the command line and the app first print the plan:
the target, each table to be emptied with its current row count (a `SELECT COUNT_BIG(*)`), and each
skipped table. In the app the Run screen shows it and requires the database name to be typed
before *Load* is enabled; on the command line `--empty-first` requires `--confirm-database NAME`
equal to `--database`. The counts are shown again in the run output and written to the manifest
(`emptied: {table: rows_deleted}`, `skipped: [...]`).

**SQLite.** The SQLite loader today always creates the tables of the dataset in the file; if they
exist it refuses unless `--replace`, which drops and recreates them. It gets the same three
capabilities, with the same rules and the same code for resolving the skip set, the closure check
and the protected list:
- `--skip-table NAME` / `load.skip_tables` / run-screen checklist: skipped tables are not created,
  not replaced, not emptied, not loaded; other tables in the file are untouched (as today).
- **`--existing-schema`** (new for SQLite): do not create tables; each table to load must already
  exist in the file (a missing one is an error). It is refused together with `--replace`.
- **`--empty-first`**: with `--existing-schema`, `DELETE FROM` each table to be loaded (same empty
  set rules: not skipped, not protected, children first), inside the load's transaction, with the
  same plan output (table, current rows), the same `allow_empty_tables` locked setting, and the
  typed confirmation, which for SQLite is the **file name** (`--confirm-database` is reused and
  must equal the file's base name). Foreign keys are checked at commit, as today.
- A SQLite `:memory:` target ignores `--empty-first` (nothing exists to empty).
- Without `--empty-first`, `--existing-schema` into a table that has rows refuses ("not empty"),
  exactly as for SQL Server.

**UI.**
- Run screen (SQL Server and SQLite; the SQLite choice shows the file path): a "Tables to skip" checklist (all tables, with those already in the
  config's `skip_tables` ticked and marked "from settings"), and under *The tables already exist* a
  tick "Empty these tables first", disabled with the reason when the locked setting is off. When
  ticked, the plan panel and the typed confirmation appear.
- Settings: a "Tables to skip when loading" checklist writing `load.skip_tables`.
- The server enforces everything (locked setting, confirmation, closure, protected tables); the UI
  only makes it easy.

**Config.** A new optional top-level `load:` block, `load: {skip_tables: [name, ...]}`, in the
config schema, validated when the config loads (unknown table names are reported with the line).
Presets do not override it.

## Key decisions and alternatives

| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Who may empty | Locked `allow_empty_tables` (default off) plus typed confirmation | Approvers only; any user | Owner's choice; matches how other risky capabilities (Windows sign-in, SQL login) are gated. |
| How rows are removed | `DELETE FROM` in FK order, in the load's transaction | `TRUNCATE`; `DROP` and recreate | TRUNCATE fails on referenced tables and needs more permission; DROP is forbidden; the transaction makes a failed load leave the data as it was. |
| Which tables | Dataset tables minus skipped minus protected | Everything in the database | Never touches anything the dataset does not describe. |
| Protected tables | `__EFMigrationsHistory` always, plus a locked list | A hard-coded list only | The owner can protect other tables without a code change. |
| Skip location | `load.skip_tables` in config, run-screen checklist, `--skip-table` | One place only | Owner's choice; saved defaults plus per-run override. |
| Skipping a referenced table | Refuse and name the tables to also skip | Read parent keys from the database; let SQL Server reject | Owner's choice; keeps the generator free of a database connection and avoids confusing key failures. |
| Skipping and generation | Skipped tables are still generated and validated, just not loaded | Exclude from generation | Keeps one dataset, one fingerprint and one set of checks; a skipped table costs only time. |
| SQLite | Same options and rules as SQL Server, one shared implementation; one locked switch | A separate switch for SQLite; leave SQLite as is | Owner asked for "the same"; a local file can still be a database someone cares about, so the same gate and typed confirmation (the file name) apply. |
| Skipped tables when creating the schema | Not created | Create but do not load | Matches "skip for creating tables" in the request. |

## Risks and open questions

- **Deleting data is irreversible once committed.** Mitigations: opt-in locked setting (off by
  default), allowlisted dev servers only, plan with row counts, typed database name, protected
  tables, only dataset tables, one transaction. A person can still empty tables that hold data
  they care about; the plan shows counts so they can notice.
- **Large deletes.** `DELETE` of millions of rows logs a lot and can be slow, and holds locks for
  the load's duration. Acceptable for a dev database; the plan shows counts first. A batched delete
  is a possible follow-up, not in this feature.
- **Triggers and cascades.** `DELETE` fires delete triggers and `ON DELETE CASCADE` can remove
  rows in tables outside the empty set; the closure check on foreign keys from outside tables that
  hold rows refuses those cases, but triggers are not inspected. Documented.
- **Identity columns.** After `DELETE`, identity seeds are not reset; the loader already uses
  `IDENTITY_INSERT` for generated keys, so this does not matter.
- **Permissions.** Needs `DELETE` on the tables; if missing, SQL Server's error is shown and the
  transaction rolls back.
- **Table-name matching.** Case-insensitive; a bare name that exists in two schemas is ambiguous
  and is refused with the qualified names.
- **SQLite file is any local path.** It can point at a database that matters, so emptying is gated
  by the same locked setting and typed confirmation as SQL Server. Existing `--replace` keeps working.
- **SQLite and `--existing-schema`.** Only the table's existence is checked, not its columns; a
  column mismatch shows as the SQLite insert error and the transaction rolls back.
- **Config change.** A new top-level `load:` block changes the config schema; older configs
  without it work unchanged.

## Success criteria

1. With the setting off, `--empty-first` and the app's tick refuse with a message naming
   `allow_empty_tables`; nothing is changed in the database.
2. With it on, a load into an existing schema whose tables hold rows deletes them (children first),
   loads the dataset, and the manifest records the rows deleted per table; a forced failure
   during the load leaves the original rows in place.
3. `__EFMigrationsHistory` and listed protected tables are never deleted; a non-empty protected
   table in the dataset stops the load with advice.
4. A skipped table is not created, not emptied and not loaded; skipping a table referenced by a
   loaded table is refused with the list to add.
5. The three ways of choosing skipped tables combine; unknown names are errors.
6. The Run screen shows the plan with row counts and will not enable *Load* until the database
   name is typed.
7. For SQLite: `--existing-schema --empty-first` into a file whose tables hold rows empties and
   reloads them (children first, one transaction, a failure rolls everything back), refuses when
   `allow_empty_tables` is off or the file name was not confirmed, and skipped tables are not
   created, emptied or loaded.
8. Behaviour with none of the new options set is identical to today; the full test suite passes.
