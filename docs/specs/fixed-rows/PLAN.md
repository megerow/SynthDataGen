# PLAN: Fixed rows

Design: docs/specs/fixed-rows/DESIGN.md

## Status
Approved (owner go-ahead 2026-11-19: changes to SynthDataGen only; no changes to the CashBot app)

## Tasks

Commit per task. Do not push without explicit go-ahead.

- [x] 1. `listed` generator: implementation with type coercion and a clear "too few values" error; spec and reference entry (use_for, example); tests in `tests/test_fixed_rows.py`.
- [x] 2. Loader: parse and validate `tables.<t>.rows`; expand to `listed` generators; `Config.fixed_rows`; volume rules (no entry needed, must match if given); tests for each error with its line number.
- [x] 3. Presets and edge cases: fixed tables ignore `volume_scale`, a conflicting preset volume is an error, edge-case injection skips them; tests.
- [x] 4. Config JSON schema: add `rows`; regenerate `schema/config.schema.json` with `synthgen config-schema --write`; sync test passes.
- [x] 5. Web app and assistant: confirm a config with `rows` round-trips through Settings and the assistant's edit and hint code unchanged; add tests; fix anything that drops or trips on `rows`.
- [x] 6. Docs: `docs/rules-authoring-guide.md` section with an example; regenerate the generator section of `docs/guide/USER-GUIDE.md` (`scripts/build_generator_reference.py`) and the assistant guide copy (`scripts/sync_assist_guide.py`); sync tests pass.
- [x] 7. Regression: existing example configs produce byte-identical output; full `pytest` and `ruff check .` pass; set DESIGN Status to Implemented.
