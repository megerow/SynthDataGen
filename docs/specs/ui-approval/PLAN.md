# PLAN: Approve changes in the web app

Design: docs/specs/ui-approval/DESIGN.md

## Status
Approved (owner, in chat)

## Tasks
- [x] Safety setting `approvers` (locked, default empty, validated names); `/api/session` exposes `can_approve` and the approver names; tests
- [x] Draft metadata records the base config hash on first edit; unknown for existing drafts; tests
- [x] Workspace: `adoptions.log` (who, whose draft, when, backup name) and adoption returning the backup; reuse `adopt_draft` validation; tests
- [x] Service: `review_queue`, `review` (diff + in-memory validation), `adopt` (approver only, typed project name, stale-base confirmation); tests incl. refusal for non-approvers
- [x] API routes under `/api/review` with token check and 403 for non-approvers; tests
- [x] UI: Review page (queue, diff, validation result, Adopt with typed confirmation, stale-base warning) and "Adopt my own changes" on My changes; help text, glossary entry, tooltips
- [x] Static tests (esprima parse, import/export, CSP safety) and a headless-browser pass of the adopt flow
- [x] Docs: user guide (approving), README/safety docs (how to name approvers), e2e report entry
