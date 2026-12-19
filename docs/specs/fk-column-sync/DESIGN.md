# DESIGN: Keep the child column in step with a declared link

**PRD:** Pending — no formal PRD yet
**Branch:** feature/fk-column-sync
**Status:** Approved

## Problem and audience
Adding a link on Settings → Relationships only writes `schema.declared_fks`. The child column keeps
whatever generator it had. That breaks generation, because the engine (`engine._build_steps`) raises
when a column in a foreign key has any generator other than `foreign_key`. A starter config gives
every ID column a `pattern` counter with `null_rate: 0.15` (the Pitchbook project is like this), so
the user must find each child column on the Columns tab and fix it by hand. The reverse also breaks:
a column left as `foreign_key` after its link is removed raises "uses 'foreign_key' but is not part of
a foreign key".

Audience: project owners and drafters who declare links in the UI.

## Goals
- Adding a link in the UI sets every child column of that link to `generator: foreign_key` and
  `null_rate: 0`, in the same draft save as the link itself.
- The user is told which columns were changed and what they held before.
- Removing a declared link in the UI deletes the column setting of its child columns, so the config
  stays valid.
- The result passes `validate-config` and the `integrity` check without any manual column edits.

## Non-goals
- No change to the DDL, the exported schema script, or any database (a declared link stays
  generation-only, as in `declared-foreign-keys`). "No nulls" means `null_rate: 0` in the config,
  not `NOT NULL` in the schema.
- No restoring of the generator a column had before the link was added.
- No change to links read from the DDL, and no automatic detection of links from column names.
- No change to config files edited by hand: the sync is a UI behaviour.

## Constraints
- Deterministic and config-driven; no LLM, no database connection (CLAUDE.md hard rules). Only table
  and column names are involved.
- Goes through the existing draft flow: nothing shared changes until the draft is exported and adopted.
- The AI assistant must not gain a way to apply this; it only proposes, and the user applies.
- Existing configs behave identically until a link is added or removed in the UI.

## Architecture
New module `src/synthgen/ui/links.py` with two pure functions, so the rule lives in one tested place:

- `add_link_ops(data, schema, entry) -> (ops, changes)`
  `ops` are config edit operations; `changes` lists `{table, column, before}` for the message.
  - Appends `entry` to `schema.declared_fks`.
  - For each child column of the link: if the column setting is already `generator: foreign_key`, leave
    it (the user may have set `distribution` or `match`); otherwise replace it with
    `{generator: foreign_key, null_rate: 0}`.
  - Self-referencing link (child table = parent table): set `generator: foreign_key` and drop any
    `null_rate`, so the engine default (`SELF_REF_NULL_RATE`, 0.8) leaves root rows without a parent.
- `remove_link_ops(data, schema, index) -> ops`
  - Removes the entry from `schema.declared_fks`.
  - For each child column of that link that no other key (DDL or declared) still covers and whose setting
    is `foreign_key`, deletes the column setting. Columns still covered by another key are left alone.

Two endpoints beside the existing config edit endpoint, each applying link and column ops as one
edit so a failure leaves nothing half-applied:
- `POST /api/projects/{name}/config/{config}/links` (body: the link entry) → edited payload + `changes`
- `POST /api/projects/{name}/config/{config}/links/remove` (body: index of the declared link)

`settings.js` `relationships()` calls these instead of writing `schema.declared_fks` directly, then shows
a notice such as "Set 2 columns to foreign_key with no nulls: PB.Deal.CompanyID (was pattern)". Help text,
glossary entry `declared_fks` and the user guide get a sentence on the new behaviour.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Where the rule lives | Server-side `ui/links.py`, with endpoints | Build the ops in `settings.js` | The repo has no JS test runner; Python tests can cover the rule and edge cases |
| Existing column setting on add | Replace, and report what changed | Ask first; refuse | Chosen by the owner. It is only a draft until adopted, and the message names every change |
| Link removed | Delete the column setting | Restore the old generator; leave a warning | Chosen by the owner. Simple and always leaves a valid config |
| "No nulls" | `null_rate: 0` in the config | Change the DDL to NOT NULL | Chosen by the owner. The DDL stays as imported |
| Self-referencing link | `foreign_key`, default null rate kept | `null_rate: 0` | With 0 the first row has no possible parent and generation fails |
| Column already `foreign_key` | Keep its settings | Overwrite | Preserves a deliberate `distribution` or `match` |

## Risks and open questions
- A column setting overwritten on add cannot be restored on remove. The notice shows the previous
  generator so the user can reapply it; the draft history (`history.js`) also keeps earlier states.
- Composite links: the engine reads the key's settings from the first covered column only, but every
  covered column needs `generator: foreign_key`. Set all of them; verify with a test.
- The config edit `set` operation may need intermediate keys to exist (`tables.<t>.columns`). Verify
  with a test on a project whose config has no `tables` entry for the child table.
- A column covered by both a DDL key and a declared link: removing the declared link must not delete the
  setting. Covered by the "still covered" rule and a test.
- Links added by editing the YAML or by import are not synced; `validate-config` already reports the
  mismatch with the engine's message.

## Success criteria
- On the Pitchbook project, adding `PB.Deal.CompanyID → PB.Company.CompanyID` in the UI leaves a config
  where `PB.Deal.CompanyID` is `{generator: foreign_key, null_rate: 0}`, `validate-config` is clean, and a
  generated run passes `integrity` with every deal pointing at an existing company.
- Removing that link leaves no `PB.Deal.CompanyID` column setting and the config still validates.
- A composite link sets all its columns; a self link keeps root rows; a column already `foreign_key`
  keeps its `distribution`.
- The notice lists each changed column and its previous generator.
