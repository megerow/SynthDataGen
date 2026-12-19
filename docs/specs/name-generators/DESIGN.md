# DESIGN: Name generators (`given_name`, `last_name`) and larger name lists

**PRD:** Pending — no formal PRD yet (request from the owner, 2026-12-16)
**Branch:** feature/name-generators
**Status:** Implemented (2026-12-16)

## Problem and audience

The only people-name generator is `person_name`, which returns one combined "First Last" string. A table
with separate first-name, middle-name, middle-initial and last-name columns cannot be filled properly:
each column would get a full name. The first target is a PitchBook-shaped person table, but any schema
with split name columns has the same problem.

The name lists are also small. There are 60 first names and 24 x 16 = 384 surname combinations, so a
large person table repeats names heavily.

Audience: anyone writing a config for a schema with split name columns; the SynthDataGen owner.

## Goals

1. A `given_name` generator: one given name. The same generator fills first-name and middle-name columns.
2. A `given_name` param `initial` (boolean, default false). With `initial: true` it returns one capital
   letter, for a middle-initial column. `null_rate` (existing) makes any of these nullable.
3. A `last_name` generator: one surname.
4. Larger name pools: several thousand surname combinations and a few hundred more given names.
5. The new generators are deterministic per seed, honour column length (`fit()`), pass validation and the
   leak check, and are listed in every place generators are listed (config schema, generator reference,
   assistant guide, user guide, scaffold suggestions).

## Non-goals

- No change to `person_name` behaviour (its output changes only because the lists grow).
- No link between a row's name columns and its email column, and no link between a middle initial and a
  middle name in the same row. Each column is independent.
- No locale or gender options.
- No PitchBook schema or example project; that is separate work.

## Constraints

- CLAUDE.md data-handling rules: names come from fictional ranges and no LLM is needed. The core
  generator has no production connection.
- **Owner-approved, bounded exception (2026-12-16):** invented given names look fantasy-like, so the given
  name list may include a few hundred *real but uncommon, mostly gender-neutral* first names (the current
  list already mixes in real names such as Alex and Gideon). No very common names. Surnames stay invented
  (syllable-built). Real first names are only ever paired with invented surnames, so no full name should
  match a real person; the leak check against the denylist remains the backstop.
- `person_name` and the text templates (`src/synthgen/text/templates.py`) use the same lists, so for a
  given seed their output changes. Tests with fixed expected names or pinned-seed snapshots must be
  reviewed, and shipped example data will differ for the same seed (release-notes item).
- Schema JSON (`schema/config.schema.json`) lists the allowed generators; it may be generated from
  `generators.py`.

## Architecture

- `src/synthgen/wordlists.py`: grow `FIRST_NAMES`; widen `SURNAME_PREFIXES` and `SURNAME_SUFFIXES`.
- `src/synthgen/generators/legal.py`: add `GivenName` and `LastName` next to `PersonName`. All three share
  the helpers `_person` and `_surname`. `GivenName` reads the `initial` param and returns the first letter
  of the chosen name when it is true.
- `src/synthgen/config/generators.py`: `GeneratorSpec` entries, with the `initial` param declared and
  validated as a boolean (same pattern as `filename`'s `extension`).
- `src/synthgen/config/generator_reference.py`, `src/synthgen/assist/guide.md`,
  `docs/guide/USER-GUIDE.md`, `schema/config.schema.json`: list and document the new generators.
- `src/synthgen/scaffold/heuristics.py`: suggest `given_name` for first_name, given_name, middle_name,
  forename columns, `last_name` for last_name, surname, family_name columns (the generic `name` column
  keeps its current behaviour).

## Key decisions and alternatives

| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Middle initial | `initial` param on `given_name` (owner, 2026-12-16) | A separate `middle_initial` generator; an initial that follows another column | Fewest new names to maintain. Following another column is more realistic but needs both columns and possibly a core change |
| Name pools | Hybrid: widen invented surnames; add uncommon real given names (owner, 2026-12-16) | Fully invented; common real names too | Invented surnames look convincing, invented given names look like fantasy names. Common real names make full-name collisions with real people likely and break the "clearly fictional" rule too far |
| One generator for first and middle names | `given_name` | Separate `first_name` and `middle_name` | The owner will use it for both; fewer generators |
| `person_name` | Unchanged | Rebuild it from the new generators | Avoids behaviour changes beyond the larger lists |

## Risks and open questions

1. **Real first names.** The exception above departs from "clearly fictional". Mitigation: only uncommon
   names, paired with invented surnames, leak check on. The owner approved it; the list contents should
   still be reviewed at PR time.
2. **Changed output for existing seeds.** Wider lists change `person_name` and text-template output for the
   same seed. Check tests and shipped examples for pinned values; note it in release notes.
3. **Duplicate or accidental real surnames.** Syllable combinations can spell a real surname by chance
   (for example "Ashford"). The existing leak check is the control; a test checks the lists for repeats and
   non-letters.
4. **Variety.** Check how many distinct values 10,000 draws give for each generator, so the lists are
   large enough for the biggest shipped example.

## Success criteria

- `given_name`, `given_name` with `initial: true`, and `last_name` appear in the config schema, generator
  reference, assistant guide and user guide, and in scaffold suggestions.
- `initial: true` returns one uppercase letter; a non-boolean `initial` is rejected with a clear error.
- 10,000 `last_name` draws give at least 2,000 distinct values (the pool is 71 x 38 = 2,698 combinations).
- `synthgen validate` on a throwaway config with first name, middle name, middle initial (nullable) and
  last name columns: 0 errors, leak check passes; two runs with the same seed are identical.
- The full test suite and `ruff` pass.
