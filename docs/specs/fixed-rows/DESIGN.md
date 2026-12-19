# DESIGN: Fixed rows (exact, hand-written rows for lookup tables)

**PRD:** Pending — no formal PRD yet (request from the owner, 2026-11-19, as part of the CashBot example)
**Branch:** feature/cashbot-example (separate commits; may be split out before merging)
**Status:** Implemented (2026-11-19)

## Problem and audience

Every generator makes values at random, from a range, a list with replacement, or a counter. There is no
way to say "this table has exactly these rows". Reference tables need exactly that: keyword lists, status
and type lists, e-mail template bodies, sample questions, named text blocks. With a UNIQUE key, `choice`
cannot fill them (it repeats values), and without UNIQUE the data is wrong.

Audience: analysts and developers who build a project for a schema that has lookup tables; first user is
the CashBot example (`docs/specs/cashbot-example/`).

## Goals

1. A table-level `rows:` setting: a list of rows, each a map of column to value. The table gets exactly
   those rows, in that order.
2. A column-level `listed` generator (`values: [...]`): row *i* gets the *i*-th value. `rows:` is built on
   it, and it is also useful on its own (a few fixed columns beside generated ones).
3. Columns not named in `rows:` are generated as usual (a sequence for a key, a generator, a default). So a
   lookup row can name only the columns that matter.
4. The row count of a fixed table never changes: not by `volume_scale`, not by a preset, and edge-case
   injection leaves its values alone.
5. Clear errors with a line number: unknown column, a column set both in `rows` and `columns`, a conflicting
   volume, a foreign-key column in `rows`, a value that does not fit the column type.
6. Fully documented like every other generator (reference entry, example, guide, JSON schema), and
   preserved by the web app's settings screens.

## Non-goals

- No CSV or file import (`rows_file`); a possible later step.
- No setting a foreign-key column in `rows` (the existing rule that an FK column uses `foreign_key` stays).
- No editing of `rows` in the web app's forms in this change; the app must keep them intact.
- No change to the output of any existing config: configs without `rows` or `listed` produce byte-identical data.

## Constraints

- CLAUDE.md: values in `rows` are authored text in a config, so the same data-handling rule applies as for
  any config: fictional or generic values only. The leak check still runs on the output.
- Generation stays deterministic. Fixed values do not depend on the seed.
- The engine passes each generator the row index, and a failed row is redrawn with the same index, so a
  fixed value is stable across retries. A row that breaks a rule can never be redrawn into validity, so the
  error must name the table and row.

## Architecture

- `generators/core.py`: `Listed` (registered as `listed`). Coerces each value to the column's type once,
  at build time (ISO date strings to dates, numeric text to numbers for number columns, 1/0 and true/false
  for BIT). Raises a clear error if the table has more rows than values.
- `config/loader.py`: reads `tables.<t>.rows`, validates it (see Goals 5), and expands it into `listed`
  generators for the named columns. Records `Config.fixed_rows: dict[table, row count]`, and puts the count
  into `Config.volumes`. A fixed table needs no entry under `volumes`; if one is given it must equal the row
  count. A preset may not set a different volume for it.
- `config/presets.py`: fixed tables keep their row count whatever `volume_scale` is.
- `edgecases.py`: skips fixed tables.
- `config/generators.py`, `config/generator_reference.py`: the `listed` spec, setting description, `use_for`
  and example.
- `config/schema_build.py` and `schema/config.schema.json`: `rows` (array of maps of scalar or null).
- Docs: `docs/rules-authoring-guide.md`, the generated generator section in `docs/guide/USER-GUIDE.md`,
  the assistant's guide copy.

## Key decisions and alternatives

| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Surface | `rows:` (table) built on `listed` (column) | Only `listed`; only `rows`; a `static` table type | Rows read naturally for lookups; `listed` reuses the generator machinery and is useful alone |
| Where the row count comes from | The length of `rows` | Require `volumes` to match | Less to get wrong; one source of truth |
| Scaling | Fixed tables are exempt | Scale and truncate | A scaled lookup would silently lose rows |
| Edge cases | Exempt | Allow | Curated values must stay as written |
| FK columns in `rows` | Not allowed in this change | Allow literal keys | Needs parent-key checks across tables; not required now |
| Unlisted columns | Generated as usual | Must list every column | Keeps lookup rows short, keys can stay sequences |

## Risks and open questions

- Long text (e-mail HTML) in YAML is awkward but works with block scalars. Document an example.
- The assistant's and web app's code that reads `tables.<t>` assumes only `columns`; tests must show `rows`
  survives edits and does not trip hints.
- A fixed row that violates a DDL CHECK or a rule fails generation. Good (it is a typo in the config), if
  the message is clear.

## Success criteria

- A config with `rows:` produces exactly those rows, in order, with unlisted columns generated, for any
  seed and any preset.
- Every error in Goal 5 is reported with a line number and a plain message; tests cover each.
- Existing example configs generate byte-identical output before and after.
- `listed` has a reference entry whose example is valid and runs; the guide, JSON schema and assistant
  guide are regenerated and their sync tests pass.
- Full test suite and `ruff` pass.
