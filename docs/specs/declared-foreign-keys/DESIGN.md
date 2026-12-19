# DESIGN: Declared foreign keys (parent/child links the DDL does not state)

**PRD:** Pending — no formal PRD yet
**Branch:** feature/declared-foreign-keys
**Status:** Implemented

## Problem and audience
Many real schemas have no `FOREIGN KEY` constraints: the relationship exists only in the
application (for example `company_contact.company_id` always holds a `company.company_id`).
The generator learns relationships only from constraints in the imported DDL, so for such a
schema it fills the column with unrelated values, and child rows point at parents that do not
exist. Analysts (project owners and drafters) need to tell the tool about those relationships
without editing the DDL or the source database.

## Goals
- A project can declare parent/child relationships that the DDL lacks. A declared key then behaves
  exactly like a DDL key during generation: parents are generated first, each child row picks an
  existing parent, `foreign_key` generator options (`distribution`, `match`), `via` aliases,
  `aggregate`, rules and the `integrity` validator all work with it.
- Declare them in the UI (Settings → new **Relationships** tab) and in the config file.
- Declarations follow the existing draft → review → adopt flow and travel with project export/import.
- Cover single-column keys, composite keys, self-referencing keys, and a parent column that is not
  a primary/unique key.

## Non-goals
- No change to the DDL file, and no write to any database.
- Declared keys are **not** emitted as constraints: the exported `schema.sqlserver.sql`, the
  SQLite tables and SQL Server `CREATE TABLE` plans stay exactly as the imported DDL describes them.
- No automatic detection or "suggest from column names" (a possible later feature).
- No change to how real DDL keys are read.

## Constraints
- Config-driven and deterministic: same config and seed give the same data. No LLM, no database
  connection (CLAUDE.md hard rules). Only table and column names are involved; no client data.
- Locked safety settings are unaffected; this adds no connection or credential handling.
- Existing configs and projects without the new block must behave identically.

## Architecture
Config (optional list under `schema`):

```yaml
schema:
  ddl: schema.sql
  declared_fks:
    - table: company_contact
      columns: [company_id]
      references: {table: company, columns: [company_id]}
      name: fk_company_contact_company     # optional
```

- **Model:** `ForeignKey` gains `declared: bool = False`.
- **Loader (`config/loader.py`):** right after the DDL is parsed, a new function `apply_declared_fks`
  validates each entry against the parsed schema and appends a `ForeignKey(declared=True)` to the
  child table. Everything downstream already reads `table.foreign_keys`, so generation order
  (`planner/dependency.py`), the engine, rules, `via`, aggregates and validators need no change.
  A key without a `name` gets a stable generated one (`declared_<table>_<columns>`), because the
  code addresses keys by name (`break_fks`, `via`, `aggregate.fk`).
- **Output writers:** `schema/tsql.py` and `schema/sqlite.py` skip `declared` keys when writing
  `CREATE TABLE`/`ALTER TABLE`; the SQL Server loader's "constraints present in the database"
  logic keeps using the real database, so declared keys are never treated as enforced.
- **Config schema (`config/schema_build.py`):** documents `schema.declared_fks`.
- **UI:** `ui/service.py` already returns tables, columns and keys. The Settings page gets a
  Relationships tab: a list of DDL keys (read-only, marked "from DDL") and declared keys (removable)
  and a form (child table + columns, parent table + columns, optional name). It writes through the
  existing config edit operations, so it is a draft until adopted.
- **Overview/schema report:** declared keys are listed and marked "declared", and the "columns that
  look like foreign keys but have none" hint (`schema/report.py`) stops listing columns that are
  now declared.

Validation (errors fail `validate-config`; warnings do not):
- child/parent table or column does not exist (error); column counts differ (error);
- a declared key duplicates a DDL key on the same columns (warning, ignored);
- name already used by another key on the table (error);
- column types differ in kind (for example text to integer) (warning);
- parent columns are not a primary key or unique constraint (warning): children copy the value of
  a chosen parent row, so the link holds, but several parent rows may share that value;
- the planner's cycle check runs after declarations are applied, so a declared key that creates a
  cycle is reported by the existing message and can be listed in `schema.break_fks`.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Where it is stored | `schema.declared_fks` in the project config | Edit the DDL file; separate relationships file | The DDL is imported and replaced on re-import; the config already has drafts, review, adoption and export |
| How downstream code sees it | Inject into the parsed schema as `ForeignKey(declared=True)` | A parallel structure consulted by each consumer | One change point; engine, planner, rules and validators already read `foreign_keys` |
| Emit as constraints in output | No (generation only) | Add to exported/created tables | The real DDL has no such constraint; adding one would change what is loaded, and could fail loads into databases that already hold data |
| Naming | Optional name; generated name when absent | Require a name | Less friction; names are still needed internally and for `break_fks` |
| Parent column not a key | Allowed with a warning | Refuse | Real systems link on non-key columns; the link still holds |
| Suggest links from names | Not now | Include | Guessing can be wrong and silently shapes the data; keep the first version explicit |

## Risks and open questions
- Self-referencing keys: confirm how the engine and planner treat a table that references itself
  (first rows have no parent). Expected to need a nullable column or `break_fks`; verify with a test
  before relying on it, and document the requirement.
- A declared key on a NOT NULL column that forms a cycle cannot be generated; the existing cycle
  message must name the declared key.
- The SQL Server loader checks real constraints when emptying tables and refuses on outside
  references; declared keys are invisible to it. Intended, but the docs must say so: declared keys
  do not protect an existing database.
- Composite keys with a non-key parent: ambiguity of which parent row supplies the tuple; the engine
  picks a whole parent row, so the tuple stays consistent.
- Re-import of the DDL after a source change can leave a declared key pointing at a removed column:
  `validate-config` reports it; the UI shows the broken entry with a remove button.

## Success criteria
- On a DDL with no keys, declaring `company_contact.company_id -> company.company_id` makes the
  generated data pass the `integrity` check: every contact's `company_id` exists in `company`, and
  companies are generated first.
- The same works for a composite key, a self-referencing key, and a non-key parent column (with the
  warning).
- A config without `declared_fks` generates byte-identical output to before.
- `schema.sqlserver.sql`, SQLite tables and `CREATE TABLE` plans are unchanged by declared keys.
- A declared key can be added, listed and removed in the UI, saved as a draft, adopted, exported and
  re-imported with the project.
- Every invalid declaration produces a clear message naming the table and column.
