# DESIGN: Approve changes in the web app

**PRD:** Pending — no formal PRD yet (request from the owner, Mark Gerow)
**Branch:** feature/ui-approval (branched from feature/synthetic-data-generator, which holds all the code; this repo's `master` does not have it yet)
**Status:** Implemented

## Problem and audience
Analysts edit a private *draft* of a project's config. Today the only way to make a draft the shared config is for the owner to run `synthgen workspace adopt` on the command line after receiving an exported bundle. The owner and any delegated reviewers want to review and approve changes inside the app.

Audience: approvers (the owner and people they name) and the analysts who wait for them.

## Goals
- An approver sees which drafts exist (per project, per analyst), reads the diff against the current shared config, checks that it still generates cleanly, and adopts it with one click.
- The previous shared config is always kept (as `adopt_draft` already does), and every adoption is recorded: who adopted, whose draft, when.
- Who may approve is a locked setting, not something a user can change in the app.
- Everyone else keeps today's behaviour (private draft, export for review) and is told who the approvers are.

## Non-goals
- Real authentication. The app trusts the operating-system user name, as it does for drafts today. The approver list is a guardrail against mistakes and a record for audit, not a security boundary against someone who deliberately runs the app under another name.
- A request/approval queue with comments or rejection messages (a possible later step; rejection here is simply "discard" or leaving it).
- Editing someone else's draft.
- Approving changes to the DDL or safety settings (still locked).

## Constraints
- CLAUDE.md data rules unchanged; no new external services; no push without go-ahead.
- Adoption must go through the same validation `adopt_draft` already does (a draft with problems is refused).
- The app serves one local user; the workspace may sit on a shared drive with several users' drafts.

## Architecture
- **Locked setting `approvers`** in the safety settings (same locked location as the permitted-server list, overridable by `SYNTHGEN_SAFETY_DIR`). Default: empty list = nobody can approve in the app (CLI adopt still works), so a fresh install changes nothing. Names compared exactly to the session user, case-insensitively.
- **Service** gains `can_approve`, `review_queue()` (all drafts across projects with user, size, last edited), `review(project, user, config)` (diff vs shared plus a validation result from generating in memory), and `adopt(project, user, config, confirm)`.
- **Workspace** gains an append-only `adoptions.log` per project and returns the backup name; draft metadata records the hash of the shared config it started from so adoption can detect that the shared config changed in the meantime.
- **API:** `GET /api/session` adds `can_approve` and the approver names; `GET /api/review`, `GET /api/review/{project}/{user}/{config}`, `POST /api/review/{project}/{user}/{config}/adopt` (typed confirmation of the project name). All unsafe methods keep the session-token check.
- **UI:** a new top-level **Review** page (visible to everyone; approvers get the actions, others see a read-only explanation) and an "Adopt my own changes" button on **My changes** for approvers. Diff view reuses the existing My-changes diff.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Who approves | Named approvers in locked safety settings | Any user adopts own draft; request/approve queue | Chosen by the owner. Keeps the review control in DESIGN rev 10 while moving it into the app. |
| Identity | OS user name | Sign-in, tokens | No auth infrastructure in a local tool; the limit is documented. |
| Stale drafts | Record base hash; refuse if shared config changed since, unless approver confirms "adopt anyway" after seeing the diff | Always overwrite; automatic merge | Prevents silently undoing someone else's adopted change; merge is too risky. |
| Audit | Append-only log per project plus kept backup | Git-only history | Workspaces are plain folders, not repos. |
| Draft after adopt | Removed (a copy lives in the backup/log) | Keep | Avoids a second, identical draft confusing the analyst. |

## Risks and open questions
- Name spoofing on a shared drive (see non-goals). Mitigation: audit log; the owner can still restrict write access on the shared folder.
- Existing drafts have no base hash; treated as "unknown base", which always asks for confirmation.
- Open: should approvers be notified of waiting drafts (no; they see the Review page) and should the analyst see "adopted by X on <date>" on My changes (yes, from the log, cheap).

## Success criteria
- An approver adopts a validated draft from the UI; the shared config changes, a backup and a log line exist, the draft is gone.
- A non-approver can see the Review page but every adopt action is refused by the server (403), not just hidden.
- A draft with problems, a changed base, or a missing typed confirmation is refused with a clear message.
- Tests cover server-side refusal, log, backup, stale-base path, and the UI static checks.
