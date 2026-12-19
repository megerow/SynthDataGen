# PLAN: Emails built from a row's first and last name columns

Design: docs/specs/email-from-names/DESIGN.md

## Status
Approved

## Tasks
- [x] Spike: check what the engine does when a rule rejects a row and it is drawn again (does a generator's memory of earlier values stay valid?), and how long an email column must be; note the answers in DESIGN.md
- [x] Add a name-part helper (fold accents, lower-case, keep `a-z0-9`, cut to N characters, fall back to an invented part when empty) in `src/synthgen/generators/legal.py`, with tests
- [x] Add the new `Email` settings (`first_name`, `last_name`, `first_chars`, `last_chars`, `format`) and build the address from the row; unlinked behaviour unchanged
- [x] Number only the repeats, keeping the whole address (number and domain) within the column length
- [x] Register the settings in `src/synthgen/config/generators.py` (with the `format` list and the `first_chars`/`last_chars` minimum of 1) and add reference entries in `generator_reference.py`
- [x] Make the two column settings dependencies in `src/synthgen/engine.py` so DDL column order does not matter
- [x] Validate the link in `src/synthgen/config/loader.py` with clear messages (see Success criteria)
- [x] Suggest the link in `src/synthgen/scaffold/heuristics.py` when the table has first-name-like and last-name-like text columns
- [x] Add column drop-downs for `first_name` and `last_name` of `email` in `src/synthgen/ui/static/settings.js`
- [x] Regenerate `schema/config.schema.json`, the generator section of `docs/guide/USER-GUIDE.md` and the assistant guide copy; add a short note (formats, characters, repeats, edge cases); check the guide-search tests still pass
- [x] Add tests: each format and `*_chars` case, accents and non-Latin names, repeats and UNIQUE, short column, DDL column order, each rejected setting, same-seed repeatability, unlinked output unchanged, NULL name part, scaffold suggestion
- [x] Try it end to end: a person table (given_name, last_name, email) validated and generated twice with the same seed; look at the Settings drop-downs in the app
- [x] Run the full test suite and `ruff`
