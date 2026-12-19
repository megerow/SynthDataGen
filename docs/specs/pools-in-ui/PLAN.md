# PLAN: Build, review and approve AI text pools in the web app

Design: docs/specs/pools-in-ui/DESIGN.md

## Status
Approved (owner, in chat)

## Tasks
- [x] Locked settings `pool_ui_max_items` and `pool_ui_max_requests` (defaults 500 and 100); tests
- [x] `GET /api/pools/providers`: ready yes/no per provider from the environment, caps, model patterns; test that no value is ever returned
- [x] Pool listing for a project (name, provider, model, items, built time, approved, hash prefix, approver); tests
- [x] Seed saving: typed text to `pools/seeds/<name>.txt` with the fabricated marker only when confirmed, leak check, size limit, safe paths; list existing seed files; tests
- [x] Build endpoint: validate the form, enforce locked caps and provider readiness, write the pool spec, start `synthgen pool build` as a managed subprocess (one at a time, cancel, output streamed, history); tests with a fake provider
- [x] Review endpoints: paged samples (recording that they were viewed) and approve (samples viewed, confirmation ticked, user and note recorded, existing approval code); tests including refusals
- [x] UI: Text pools tab (list, New pool form, confirmation naming provider/model/count and what leaves the machine, live output, sample reader, Approve); help, glossary, tooltips
- [x] Settings: the text generator's `pool` field offers the project's approved pools
- [x] Static tests (esprima parse, import/export, CSP safety) and a headless-browser pass of the whole flow against a fake provider
- [x] Docs: user guide, ai-providers.md (UI flow, environment-only credentials), DESIGN note, e2e report entry; owner-run live test per provider
