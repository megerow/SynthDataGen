# DESIGN: Show a person's name in the top bar (app side)

**PRD:** Pending — no formal PRD yet
**Branch:** feature/display-name
**Status:** Draft
**Companion spec:** LocalAppProxy `docs/specs/display-name/DESIGN.md` (the proxy looks the name up and sends it).

## Problem and audience
Behind LocalAppProxy the top bar shows the Windows account name (for example `adm-m020682 · v0.1.0`).
People would rather see their name. The proxy will send a preferred name in a header; the app only has
to read it and show it. The app must stay free of any database connection (CLAUDE.md).

## Goals
- A `--display-name-header NAME` option (env `SYNTHGEN_DISPLAY_NAME_HEADER`, default none, hosted only).
- When the header carries a name, the top bar shows it instead of the account name; the account name is
  still available on hover.
- No change when the option is absent or the header is missing: the top bar shows the account name.

## Non-goals
- Using the name as identity, in folder names, drafts, runs, approvals or the audit trail (all keep the
  account name).
- Showing names in lists of approvers, authors or reviewers (top bar only; those lists hold stored
  account names the app cannot look up).
- Any database or directory lookup in the app.
- Showing the name when not hosted (no trusted source).

## Constraints
- A display name is personnel data. It is held for the current request only: not in the session token,
  logs, run records, the audit trail, `localStorage`, or anything sent to the AI assistant.
- Trusted exactly as the user header is: hosted only, and only because the proxy overwrites it and is
  the only way to reach the container. A forged value could only change what the page shows, never what
  anyone may do.

## Change
- **Option.** `--display-name-header` / `SYNTHGEN_DISPLAY_NAME_HEADER`, allowed only with `--hosted`
  (same rule as `--groups-header`), validated as a header name different from the user and groups headers.
- **Parsing.** In the existing middleware, per request: percent-decode as UTF-8 (the proxy encodes it so
  it survives Latin-1 header reading), drop control characters, collapse whitespace, cut at 100
  characters; a value that does not decode, or is empty after cleaning, counts as no name. Held in a
  per-request variable beside the user and groups.
- **Session info.** `/api/session` gains `display_name` (string or null). `user` is unchanged.
- **Front end.** The top bar shows `display_name || user`, with the account name in the tooltip
  (`title`) when a name is shown. Text is set with `textContent` (no HTML).
- **Docs.** `docker.md` (new option in the proxy run command), user guide, and the assistant help
  `guide.md` (one line), keeping CRLF where the files use it.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Source of the name | A header from the proxy | Lookup in the app | App stays database-free; one secret holder |
| Where shown | Top bar only | Also approver and review lists | Owner's choice; those hold stored account names |
| Identity | Account name unchanged | Use the name for identity | Names are not unique or stable; folders and approvals need the account |
| Storage | Per request only | Remember per user | Nothing to leak or go stale |
| Encoding | Percent-encoded UTF-8 | Raw bytes | Server reads headers as Latin-1 |

## Risks and open questions
- **Confusion about who is signed in.** Showing a name instead of `adm-m020682` hides which account is
  in use, which matters for approvals. The tooltip shows the account; if that is not enough, show both
  in the top bar.
- **Forged value.** If a container port is exposed, someone could show a false name, as they could already
  claim any user. The same direct-access check covers it.
- **Assistant context.** A test must prove the name never reaches an assistant request.

## Success criteria
- With the option and a header, the top bar shows the name and the tooltip shows the account; without
  the header, or without the option, it shows the account name as today.
- A forged header on a non-hosted run is ignored; the option is rejected without `--hosted`.
- The name appears in no log, run record, session token, audit entry or assistant request (tests).
- Existing tests pass unchanged; approvals and folders still use the account name.
