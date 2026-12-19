# PLAN: CashBot example project

Design: docs/specs/cashbot-example/DESIGN.md

## Status
Approved (owner go-ahead 2026-11-19: changes to SynthDataGen only; no changes to the CashBot app)

## Decisions needed before implementation starts
- [x] Fixed lookup rows: option A, add to the tool with its own spec (`docs/specs/fixed-rows/`).
- [x] Cosmos-shaped data in v1: yes.
- [x] Approve the table list and contract coverage in DESIGN: approved.

## Tasks

Commit per task. Do not push without explicit go-ahead.

**Foundations**
- [x] 1. Spike (throwaway, not committed; done 2026-11-19, result in DESIGN under Key decisions): a 4-table prototype (`clients`, `invoices`, `invoice_lines`, `payments`) to find a payment approach that always validates (no overpayment, unapplied cash never negative). Record the chosen approach in DESIGN under Key decisions.
- [x] 2. Fixed rows (done, commit e23424a): finish `docs/specs/fixed-rows/` (spec, then implementation on its own branch merged first, or on this branch as separate commits); this plan resumes at task 3 once `rows:` works.

**Schema (examples/cashbot/schema.sql)**
- [x] 3. Organisation and client tables: `offices`, `departments`, `positions`, `employees`, `clients`, `client_contacts`, `matters`, `matter_attorneys`, with keys, FKs and CHECKs (statuses, credit hold, attorney roles).
- [x] 4. Work, billing and cash tables: `time_entries`, `cost_entries`, `invoices`, `invoice_lines`, `billing_documents`, `payments`, `payment_allocations`, `retainer_transactions`, `credit_memos`, `write_offs`.
- [x] 5. Documents, templates and chatbot tables: `netdocs_documents`, `engagement_letters`, `email_templates`, `lookup_data`, `chatbot_keywords`, `fraud_keywords`, `sample_questions`, `sample_question_types`, `user_personalization`, `testers`, `rag_bypass`, `user_access`, `matter_upload_fields`, `chatbot_intents`.
- [x] 5b. Cosmos-shaped tables: `query_logs`, `document_logs`, `promissory_note_values`, `promissory_note_lines`, `interest_rates`, `bot_error_logs`.
- [x] 6. Check the DDL loads into SQLite and parses with the tool's DDL parser (`synthgen validate` on a schema-only config); fix portability issues.

**Config and pack**
- [x] 7. `packs/cashbot.yaml`: vocabularies and templates (matter and cost descriptions, credit-memo and write-off reasons, intent descriptions) and identifier formats (client, matter, invoice, credit memo numbers).
- [x] 8. `config.yaml` part 1: seed, volumes, distributions, and columns for the organisation, client, matter and work tables.
- [x] 9. `config.yaml` part 2: invoices and lines (aggregates), payments (approach from task 1), retainers, credit memos, write-offs, and cross-table rules and date dependencies.
- [x] 10. `config.yaml` part 3: documents, templates, chatbot and Cosmos-shaped tables (lookups use `rows:`), the `demo`, `load-test` and `one-big-client` presets, and edge cases.
- [x] 11. `project.yaml` manifest, and `examples/cashbot/README.md` (what is fictional; how tables map to CashBot; how to load into SQLite).

**Prove it**
- [x] 12. Run validate, generate and load to SQLite for the demo and full presets; fix every failure; check determinism (same seed, identical output) and the spot checks in DESIGN (no overpayment, no negative unapplied cash, credit memos and write-offs point at real invoices).
- [x] 13. `queries/`: one reference query per stored procedure, in the order of the contract table (lookups first, then settings, then finance and hours, then the template and file queries).
- [x] 14. `tests/test_cashbot_example.py`: generate the demo dataset, run every reference query, and assert the columns and non-empty results listed in DESIGN; add the determinism and spot-check assertions.

**Integrate**
- [x] 15. Update existing tests that list the shipped examples (`tests/test_docker_files.py`: the seeded set and the manifest test; check `tests/test_init.py` and any other test that enumerates `examples/`).
- [x] 16. Docs: README examples paragraph, `docs/docker.md` if it lists the shipped projects, USER-GUIDE example list; an entry in `docs/e2e-report.md` only if that file tracks examples.
- [x] 17. Full `pytest` and `ruff check .`; fix anything the new example breaks (for example the leak check or the placeholders test).
- [x] 18. Final review against DESIGN success criteria; set DESIGN Status to Implemented; merge to `development` only with the owner's go-ahead. Done 2026-11-19: full suite run (the only failures are two pre-existing environment ones), merged on the owner's go-ahead.

## Follow-ups (not in this plan)
- [x] T-SQL stored procedures: done (2026-11-19), then moved out of this repo into **CashBotLocalHelpers** together with the
  scripts that run CashBot locally, because this repo is only for generating data. Its spec moved with it. The reference
  queries in `queries/` stay here: the procedures are tested against them.
- [ ] A local "mock procedures" layer that exposes the reference queries by procedure name over SQLite, for demos and a mock bot that needs no SQL Server.
