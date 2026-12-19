# DESIGN: Gendered names (a `gender` generator that `given_name` follows)

**PRD:** Pending — no formal PRD yet (request from the owner, 2026-12-16)
**Branch:** feature/gendered-names (cut from feature/name-generators, which is not yet merged)
**Status:** Implemented (2026-12-16)

## Problem and audience

A person table often has a `gender` column next to the name columns. Today `given_name` (see
`docs/specs/name-generators/`) picks a name with no regard to any other column, so a row can read
"Male" with a name that is usually female. The owner wants the gender value tied to the given name.

Audience: anyone filling a person table that has a gender column (the first target is a PitchBook-shaped
person table); the SynthDataGen owner.

## Goals

1. A `gender` generator that fills a gender column with "Male" or "Female" (labels settable).
2. A `given_name` param `gender: <column>` that makes the name match that column's value in the same row.
   It applies to first names, middle names and middle initials alike, so a row stays consistent.
3. Separate male and female given-name lists, each a few hundred names.
4. The config loader checks the link (the column exists, is text, is not the name column itself, and uses
   the `gender` generator), so a mistake is caught before generation.
5. `synthgen init` suggests `gender` for gender or sex columns, and links name columns to it.
6. Deterministic per seed; passes validation and the leak check; documented everywhere generators are.

## Non-goals

- No third value (Unspecified, Non-binary). Only two values, as decided with the owner.
- No name-first direction (a gender that looks up an existing name). Gender drives the name.
- No link to the email column, and no check that a row's first and middle names differ.
- No change to `last_name`, or to how `person_name` and the text templates pick names.
- No PitchBook schema or example project (separate work).

## Constraints

- CLAUDE.md data-handling rules: fictional names, no LLM in the core, no database connection.
- **Real first names:** the owner approved real but uncommon first names for `FIRST_NAMES` as a bounded
  exception (see the name-generators DESIGN). The new male and female lists fall under the same exception
  and the same limits: uncommon names only, always paired with invented surnames, leak check on.
- Gender labels are settable (default "Male" and "Female"), so the name column must read the labels from
  the gender column's own settings, not from its own copy that could disagree.
- Existing seeds: unlinked `given_name`, `person_name` and the text templates must keep their current
  output, so this change adds lists and does not alter `FIRST_NAMES`.

## Architecture

- `src/synthgen/wordlists.py`: add `MALE_NAMES` and `FEMALE_NAMES`. `FIRST_NAMES` (mostly neutral) is
  unchanged. No name appears in both new lists.
- `src/synthgen/generators/legal.py`:
  - `Gender`: returns the male label with probability `male_share` (default 0.5), otherwise the female
    label.
  - `GivenName`: with `gender: <column>`, reads that column's value from the row context. A value equal to
    the male label draws from `MALE_NAMES`, the female label from `FEMALE_NAMES`. A NULL or unknown value
    draws from `FIRST_NAMES`, as an unlinked column does. `initial` still returns the first letter of the
    chosen name.
- `src/synthgen/engine.py` (near line 348): a `gender` param adds a dependency, like `follow` does, so the
  gender column is drawn first whatever the column order in the DDL.
- `src/synthgen/config/loader.py`: `_check_gender_link` validates the link (exists, text, not itself, the
  linked column uses the `gender` generator), with errors naming the column.
- Labels (spike result): when the engine builds a gender-linked `given_name`, it reads the linked column's
  `male` and `female` settings and passes them to the generator as the internal param `_gender_labels`
  (`_with_gender_labels` in `src/synthgen/engine.py`). The labels are cut to the gender column's length the
  same way its values are, so a CHAR(1) gender column (values M and F) still matches. The generator reads
  nothing from other columns' settings at run time.
- `src/synthgen/config/generators.py`, `generator_reference.py`, `schema/config.schema.json` (regenerate
  with `synthgen config-schema --write`), `docs/guide/USER-GUIDE.md` (regenerate with
  `scripts/build_generator_reference.py`) and `src/synthgen/assist/guide.md` (`scripts/sync_assist_guide.py`).
- `src/synthgen/scaffold/heuristics.py`: `gender` or `sex` text columns get `gender`; first-name,
  middle-name and middle-initial suggestions in the same table get `gender: <that column>`.

## Key decisions and alternatives

| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Direction | Gender first, name follows (owner, 2026-12-16) | Name first, gender looks it up; both | Matches the name column to gender for first name, middle name and initial in one row; the name-first way cannot do that |
| Values | Male and Female, labels settable (owner) | A third value | Keeps the lists and the config simple; labels fit existing columns (for example M and F) |
| Name lists | New `MALE_NAMES` and `FEMALE_NAMES` (owner) | Sort the 321 existing names | Most existing names are neutral, so sorted lists would be short and repeat often |
| Labels | `given_name` reads them from the linked `gender` column | Repeat the labels on both columns | One place to set them; cannot disagree |
| Unlinked or NULL gender | Draw from `FIRST_NAMES` | Error; draw from all three lists | Keeps current output and seeds stable; a NULL gender (from `null_rate`) still gets a sensible name |
| Branch | From feature/name-generators (owner) | Merge name-generators first | The work depends on `given_name`, which only exists there |

## Risks and open questions

1. **Real first names (exception).** Two more lists of real names. Same bounds as before; review the list
   contents at PR time.
2. **Edge cases.** The `edge_cases` setting from `synthgen init` can overwrite a name or gender value after
   generation, so a row may rarely mismatch. That is intended edge-case behaviour; document it.
3. **Link mechanics.** Settled by the spike: the engine resolves the labels (see Architecture). A scaffolded
   short gender column (under 6 characters) gets the labels M and F so they are not cut oddly.
4. **Gender is a social attribute.** Names do not determine gender. This feature only makes synthetic data
   look internally consistent; say so in the guide so nobody reads it as a rule.
5. **Same first and middle name.** A row can still draw the same name twice. Out of scope; note it.

## Success criteria

- `gender` appears in the config schema, generator reference, assistant guide, user guide and scaffold.
- With `gender: <column>` linked, 100% of a 5,000-row test table's names for Male come from `MALE_NAMES`
  and for Female from `FEMALE_NAMES`, with edge cases off, for first name, middle name and middle initial.
- The Male share is close to `male_share` (for example 50% plus or minus 3% over 5,000 rows).
- A link to a missing column, itself, a non-text column, or a column that does not use `gender` is
  rejected with a clear error naming the column.
- Column order in the DDL does not matter (name column before gender column works).
- Unlinked `given_name`, `person_name` and the shipped examples produce the same values as before.
- Two runs with the same seed are identical; `synthgen validate` passes (leak check included).
- Full test suite and `ruff` pass (no new `ruff` errors).
