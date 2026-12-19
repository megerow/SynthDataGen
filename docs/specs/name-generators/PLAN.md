# PLAN: Name generators (`given_name`, `last_name`) and larger name lists

Design: docs/specs/name-generators/DESIGN.md

## Status
Approved

## Tasks
- [x] Find tests and examples that pin name output (expected names, seed snapshots) so later tasks know what to update
- [x] Enlarge `FIRST_NAMES` (a few hundred real but uncommon, mostly gender-neutral names) and widen surname syllables in `src/synthgen/wordlists.py`; add a test for no repeats and letters only
- [x] Add `GivenName` and `LastName` generators in `src/synthgen/generators/legal.py`, sharing the existing helpers, with the `initial` param
- [x] Register both in `src/synthgen/config/generators.py` with the `initial` boolean param and its validation
- [x] Update `schema/config.schema.json` (regenerate if it is generated)
- [x] Add entries to `src/synthgen/config/generator_reference.py`
- [x] Add scaffold suggestions in `src/synthgen/scaffold/heuristics.py` for first, middle, given and last name columns
- [x] Document the generators in `src/synthgen/assist/guide.md` and `docs/guide/USER-GUIDE.md`
- [x] Add tests in `tests/test_legal_generators.py`: determinism, one word, `initial` gives one capital letter, non-boolean `initial` rejected, length truncation, `null_rate`, variety over 10,000 draws
- [x] Fix tests and example expectations that change because the lists grew
- [x] Release-notes line: the repo keeps only a template (docs/release-notes-TEMPLATE.md), so the note goes in the release notes when one is written: same-seed name output changes (person_name, text templates, shipped examples)
- [x] Validate a throwaway config with first, middle, middle-initial and last name columns (0 errors, leak check, repeatable with the same seed)
- [x] Run the full test suite and `ruff`
