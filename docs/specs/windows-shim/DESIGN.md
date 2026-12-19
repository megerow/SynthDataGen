# DESIGN: Running SynthDataGen behind LocalAppProxy (base path and group approvers)

**PRD:** Pending — no formal PRD yet
**Branch:** feature/windows-shim-gateway
**Status:** Draft

This replaces the earlier one-app "Windows sign-in shim" design. The front end itself is now a
separate repo, **LocalAppProxy** (`C:\Users\m020682\source\repos\LocalAppProxy`, design in its
`docs/specs/local-app-proxy/DESIGN.md`): an ASP.NET Core and YARP app hosted in IIS at `/apps`, which
signs users in with Windows Authentication and proxies `/apps/<name>/...` to Docker containers on
AZWD-SB4. This spec covers only what SynthDataGen needs to work behind it. The slug `windows-shim`
is kept so history stays together.

## Problem and audience
Fewer than 10 developers will use one shared SynthDataGen container on AZWD-SB4 at
`https://azwd-sb4/apps/synthdatagen`. Two things in the app do not fit that setup:
1. The front end uses root-absolute URLs, so it breaks under a path prefix.
2. Approvers are named by user name only (`approvers` in the locked safety settings). The gateway can
   pass the user's AD group membership, and an administrator would rather name a group than a list
   of people.

## Goals
- A `--base-path` option so the app works at `/apps/synthdatagen` (or anywhere). Default empty:
  no change for existing deployments.
- Group-based approvers: members of a named AD group count as approvers, in addition to named users.
  Off unless the owner sets it up; no change for existing deployments.
- No other behavior change; hosted mode already reads the user from a header.

## Non-goals
- The gateway, sign-in, and which groups may use the app at all (LocalAppProxy's job).
- Group-based rules beyond approvers (no per-project or per-feature group permissions).
- Showing or storing group lists anywhere other than the current request. No groups on disk, in
  logs, in run records, or in anything sent to the AI assistant.
- Reading groups when not hosted (the local app and Docker Desktop single-user mode have no trusted
  source for them).

## Constraints
- CLAUDE.md hard rules stand. The approver settings are locked safety settings: only the owner
  changes them, and the AI assistant may never run, load, approve, adopt or change them. Group
  names and the groups header are identity data and are never sent to the assistant.
- A groups header is trusted exactly as the user header is: only when hosted, and only because the
  gateway overwrites it and is the only way to reach the container.

## Part 1: Base path

### What the app does today (checked on this branch)
- Routing in the browser is hash-based (`#/p/<name>/...`), so the page URL never changes. Good.
- The server has no redirects, no `root_path`, no sub-path handling; it serves the page at `/`, static
  files under `/static`, and the API under `/api`. The gateway removes the prefix, so no server route
  needs to change.
- The front end uses root-absolute URLs in these places, all of which break under a prefix:
  `index.html` (`/static/bootstrap.min.css`, `/static/app.css`, `/static/app.js`); `util.js` `api()`
  (`fetch(path)` for every `/api/...` call, about 30 call sites that all go through it); `util.js`
  `download()`; `run.js` result links (`/api/runs/.../files/...`); `preview.js` export links;
  `samples.js` download links; `drafts.js` direct `fetch(`${base}/export`)`. JS module imports are
  relative (`./util.js`) and are fine. `app.css` has not been checked for `url(/...)`.
- Assistant conversations are stored in `localStorage` under `synthgen.assist.v1:<user>:<project>`;
  all apps behind the gateway share one browser origin.

### Change
A `--base-path` option on `synthgen ui` (env `SYNTHGEN_BASE_PATH`, default empty), validated: empty or
`/segment[/segment]`, safe characters only, no trailing slash. The index page substitutes it into the
static links and a `<meta name="synthgen-base">`; one helper in `util.js` prefixes every API and
download URL; the sites above use the helper. The assistant `localStorage` key includes the base
path only when one is set (unchanged when empty, so nobody loses a conversation today).
Chosen over reading a forwarded-prefix header because it is static per container and needs no
trust decision about a header. A container started with a base path is only usable through the
gateway (its pages point at the prefixed URLs); that is expected.

## Part 2: Group approvers

### What the app does today
`approvers` in `safety.yaml` is a list of exact user names. `is_approver(user, settings)` is called
for the current user in three places (the session info in `app.py`, `review.py`, `samples.py`), and
the UI lists the approver names to everyone.

### Change
- **Settings.** New locked setting `approver_groups` in `safety.yaml` (default empty): exact group
  names, compared case-insensitively, no wildcards (validated the same way as `approvers`). A Windows
  group is written as the gateway sends it, for example `'WSGRDOM\SynthGen Approvers'` (single quotes,
  or a doubled backslash, in YAML; the guide shows both).
- **Header.** New option `--groups-header NAME` (env `SYNTHGEN_GROUPS_HEADER`; default none, meaning
  groups are ignored). Allowed only with `--hosted`. Value: comma-separated group names. Parsed per
  request in the existing middleware: trimmed, lower-cased, empty entries dropped, at most 50 groups
  of at most 256 characters (anything beyond is ignored). The result is held in a per-request
  variable next to the current user, and is not part of the session token.
- **Decision.** `is_approver(user, settings, groups=())` is true if the user is a named approver or
  any of the request's groups is in `approver_groups`. The three call sites pass the request's
  groups. With no groups header or no `approver_groups`, the result is exactly as today.
- **UI.** The "only approvers can..." messages and the session info also list the approver groups
  (names only; they are settings, not data).
- **Effect of leaving a group.** Groups are read on every request, so the app follows what the
  gateway sends. The gateway sees a change when the user's Windows token is next issued (a new
  sign-in); the guide notes this.
- **Defaults.** The shipped `safety_defaults/safety.yaml` gains `approver_groups: []` with a comment
  and a fictional example. Docs (`guide.md` assistant help, user guide, `docker.md`) are updated,
  keeping CRLF line endings where the files use them.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Base path source | `--base-path` option | Forwarded-prefix header; relative URLs everywhere | Static per container, no header trust; relative URLs need the page URL to end in `/` and touch every call site anyway |
| Server routing | Unchanged (gateway strips the prefix) | Mount the app under the prefix | Keeps direct and hosted modes identical; smaller change |
| Where groups come from | A header the gateway sets, hosted only | SID lookup in the app; LDAP query from the container | No domain access from the container; same trust model as the user header |
| Group matching | Exact name, case-insensitive | Wildcards; SIDs | Matches `approvers`; SIDs can be added later |
| Where groups live | Per request only | Stored with the user or in the token | No stale permissions, nothing to leak |
| Approver rule | User OR group | Group only | Existing named approvers keep working |

## Risks and open questions
- **Front end regressions.** The helper must reach every call site; the guard test (a scan for
  root-absolute URL literals) exists to catch a missed or new one. `app.css` needs a check.
- **Group name forms.** The proxy sends `WSGRDOM\Name` as Windows reports it (the group names in this spec are illustrative). A group renamed in AD
  needs the setting updated. Confirm the exact forms once on AZWD-SB4.
- **Header size.** The proxy forwards only groups matching its configured names or `*` patterns
  (for example `WSGRDOM\synth*`) and caps the count at 50, so the header stays small; the 50 and 256
  limits here are a backstop. Extra groups that arrive are ignored; only exact matches against
  `approver_groups` count, so a pattern in the proxy never makes someone an approver by itself.
- **Trust.** If a container port is exposed, a client could forge the groups header and become an
  approver. This is the same risk as the user header and is covered in the gateway's guide and its
  direct-access check; the docs here repeat it.
- **Locked settings.** `approver_groups` must not be settable from the UI or by the assistant; a test
  proves the assistant and the settings editor cannot change it.

## Success criteria
- With `--base-path /apps/x`, behind a prefix-stripping proxy, the page loads, API calls work,
  downloads and a large sample-file upload work, and assistant history is kept under the namespaced key.
- With no `--base-path`, the page and URLs are as before; existing tests pass unchanged.
- A user in a listed approver group, arriving with the groups header, can adopt a draft and approve a
  pool; a user in no listed group and not named cannot; a forged groups header on a non-hosted run is
  ignored; without `--groups-header` the header is ignored.
- Existing `approvers` behavior is unchanged.
- No group name appears in any log, run record, session token, or assistant request (tests).
