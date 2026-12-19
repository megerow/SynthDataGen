# DESIGN: Emails built from a row's first and last name columns

**PRD:** Pending — no formal PRD yet (request from the owner, 2026-12-16)
**Branch:** feature/email-from-names (cut from feature/choice-values-file, on top of feature/name-generators and feature/gendered-names; none of the four is merged yet)
**Status:** Implemented (2026-12-16)

## Problem and audience

The `email` generator makes its own random name plus a random number (for example
`kai.marford417@example.com`). It never matches the row's name columns, so a person named Jane Doe can
have the address `kai.marford417@example.com`. The owner wants the address tied to the first and last name
columns of the same row, with control over how much of each name is used, so the data can show
`jane.doe@example.com` or `jdoe@example.com`.

Audience: anyone filling a person or contact table that has name columns and an email column (the first
target is a PitchBook-shaped person table); the SynthDataGen owner.

## Goals

1. `email` takes `first_name: <column>` and `last_name: <column>`: other text columns of the same table.
   The address is built from the values in the same row.
2. `first_chars` and `last_chars` (whole numbers, 1 or more) keep only the first N characters of that
   part. Without them the whole part is used. So `jane` + `doe` gives `jane.doe`, and `first_chars: 1`
   with a format that has no separator gives `jdoe`.
3. A `format` setting with a few named shapes, default `first.last`:
   `first.last`, `first_last`, `first-last`, `firstlast`, `last.first`, `last_first`, `lastfirst`.
4. A repeated address gets a number **only on the repeats**: the first `jane.doe` is plain, the next
   `jane.doe2`, then `jane.doe3`, so a UNIQUE email column works. Repeatable for a seed.
5. The domain rule is unchanged: still a reserved example domain.
6. Without `first_name` and `last_name`, `email` behaves exactly as today (same output for the same seed).
7. Loader checks catch a bad link before generation; `synthgen init` links the email column to the table's
   name columns; the Settings screen offers column drop-downs for the two settings.

## Non-goals

- No middle name or initial in the address, no nicknames, no free-form templates (only the named
  formats), no name from a single full-name column.
- No per-row or per-column domain choice (one `domain` per column, as now).
- No change to the name generators, `person_name`, or gender linking.
- No guarantee that an address is unique across tables, only within the one column's table.

## Constraints

- CLAUDE.md data-handling rules: the domain stays a reserved example domain so an address can never reach
  a real person; names come from the fictional generators; no LLM in the core.
- Names can hold characters that cannot appear in the address (accents, spaces, apostrophes, hyphens,
  non-Latin letters). The address uses only `a-z` and `0-9` in each part, with accents folded to plain
  letters first.
- The column's length can force a shorter address. The domain is never cut off.
- Edge cases (`edge_cases`) can overwrite a name or an email after generation, so a row can rarely
  disagree. Intended; document it.
- Existing seeds: unlinked `email` output must not change.

## Architecture

- `src/synthgen/generators/legal.py` (`Email`): new params `first_name`, `last_name`, `first_chars`,
  `last_chars`, `format`.
  - Read the two columns from the row (case-insensitive name, as `follow` does).
  - Clean each value: fold accents (NFKD), lower-case, keep `a-z0-9`, cut to `*_chars`.
  - If a part is empty after cleaning (NULL, or all non-Latin letters), use an invented name part from the
    word lists for that part, so the address is never empty or one-sided.
  - Join by the `format`.
  - Repeats: the generator remembers the addresses it has produced and adds `2`, `3`, ... to repeats. The
    number is added before the `@`. If the column is too short, the local part is shortened first so the
    whole address (number and domain) fits; if the domain alone does not fit, the config is refused.
- `src/synthgen/engine.py` (near the `gender` and `follow` lines): the two settings add dependencies, so
  the name columns are drawn first whatever the DDL order.
- `src/synthgen/scaffold/init.py`: a name-linked email column no longer gets the "must be unique, but can
  repeat values" note, because repeats are numbered.
- `src/synthgen/config/loader.py`: `_check_email_link`: both `first_name` and `last_name` given together;
  each column exists, is text, is not the email column itself; `first_chars`/`last_chars` only with their
  column; `format` is one of the named ones (also in the JSON schema); the column is long enough for the
  domain plus a short local part.
- `src/synthgen/config/generators.py`, `generator_reference.py`, `schema/config.schema.json` (regenerate
  with `synthgen config-schema --write`), `docs/guide/USER-GUIDE.md` (regenerate the generator section with
  `scripts/build_generator_reference.py`, then sync with `scripts/sync_assist_guide.py`).
- `src/synthgen/scaffold/heuristics.py`: an email column in a table that has a first-name-like and a
  last-name-like text column gets `first_name` and `last_name` set to them.
- `src/synthgen/ui/static/settings.js`: drop-downs of the table's text columns for `first_name` and
  `last_name` of `email` (the same helper `follow` uses).

## Key decisions and alternatives

| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Source | First and last name columns (owner, 2026-12-16) | One full-name column; both | The owner wants separate control of how many characters of each name are used |
| Length control | `first_chars` and `last_chars` (owner) | Only named formats such as `flast` | One setting covers `jdoe`, `jane.d`, `ja.doe` and more, with no extra formats |
| Shapes | A few named formats, default `first.last` (owner) | One shape; a free-form template | Readable, easy to validate and document; the free-form template is not needed once chars are settable |
| Repeats | Number only on repeats (owner) | Never add; always add | Natural addresses, and a UNIQUE column still works |
| Empty name part | Use an invented part from the word lists | Return NULL; error | The address stays well-formed, and a NULL name still gets a sensible email |
| Branch | Stacked on feature/choice-values-file (owner) | Branch from development | Depends on the name generators and regenerates the same schema and guide files |

## Risks and open questions

1. **Per-instance memory for repeats.** Settled by the spike: the engine redraws a rejected row (up to 50
   tries) with the same row index. The generator remembers the last row it served, and a redraw of the same
   row releases the address the earlier try took, so there are no gaps and never a duplicate.
2. **Uniqueness only inside one column.** Two tables can share an address; that is expected.
3. **Short columns.** A very short email column (for example 20 characters) leaves little room after the
   domain; the loader reports it instead of cutting the domain.
4. **Real names in addresses.** First names may be real but uncommon (an owner-approved exception), always
   paired with invented surnames, and the domain is reserved, so the address cannot reach anyone.
5. **Edge cases.** The `edge_cases` setting can overwrite a name or email after generation, so a row can
   rarely not match. Document it, as for gender.

## Success criteria

- With `first_name`, `last_name` linked, every email's local part equals the format applied to that row's
  cleaned names (checked over thousands of rows), and the domain is the configured reserved one.
- `first_chars: 1` with format `firstlast` gives `jdoe`; `first.last` gives `jane.doe`; `last.first` gives
  `doe.jane`; `last_chars` cuts the surname.
- Accents, spaces, hyphens, apostrophes, and non-Latin names give valid addresses with only `a-z0-9` and
  the separator.
- A table with many identical names has all-different emails, with a number only on repeats, and passes a
  UNIQUE column.
- Column order in the DDL does not matter.
- The loader rejects: only one of the two columns, an unknown, non-text or self column, a bad `format`,
  `first_chars: 0`, chars without their column, a column too short for the domain.
- Unlinked `email` and the shipped examples give the same values as before; the same seed gives the same
  output.
- `synthgen validate` passes (leak check included); full test suite and `ruff` pass; schema and guides
  regenerated.
