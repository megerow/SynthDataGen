# DESIGN: Multi-user hosting (Azure Container Apps)

**PRD:** Pending — no formal PRD yet
**Branch:** feature/multi-user-hosting
**Status:** Draft

## Problem and audience
The web app is a single-user local tool: one OS identity per process, one random session token,
and a Host/Origin check that accepts only `localhost` over `http`. We want one shared copy, hosted in
Azure Container Apps (resource group MG-RESOURCE-GROUP, US West), that fewer than 10 developers
use from their browsers. Concurrent use is unlikely but possible.

## Goals
- Each developer signs in with their firm (Microsoft Entra ID) identity; the app knows who they are
  on every request, so drafts, runs, approvals and audit manifests belong to the right person.
- Any developer can see any project (as today); drafts and run outputs stay per user.
- Runs load into an Azure SQL database reached over a private connection, using one shared SQL login.
- Local use (`synthgen ui` on a laptop, Docker Desktop) behaves exactly as today.

## Non-goals
- More than one replica, queues, autoscaling, or an external run store.
- Per-user SQL identity (a shared SQL login is accepted for this non-production database).
- A role model beyond the existing `approvers` list.
- Exposing the app on the internet.
- Changing what the AI assistant may send, or where conversations are kept.

## Constraints
- CLAUDE.md hard rules stand: no real client data, the generator needs no LLM and no production DB,
  the assistant sends nothing new, and server logs hold counts only.
- Credentials (SQL login, `ANTHROPIC_API_KEY`) come from the environment, supplied as platform
  secrets; never in config, the repo, or the image.
- The safety folder is baked into the image, so hosted approvers and the SQL allowlist need a
  hosted image built with its own `-SafetyDir`.
- Developers need a network path to an internal-only environment. Today only admin accounts have VPN
  access to the resource group (open question below).

## Architecture
- **Sign-in at the platform.** Container Apps built-in authentication (Entra ID), limited to a
  security group of developers. Unauthenticated requests never reach the app.
- **Hosted mode** (new, off by default; `synthgen ui --hosted --public-host <name>`):
  - The user is read per request from the platform's identity header (`X-MS-CLIENT-PRINCIPAL-NAME`,
    to be confirmed against Microsoft docs), reduced to its local part, lower-cased and passed
    through the existing unsafe-character filter. A request without the header gets 401.
  - `Service.user` becomes request-scoped (a context variable set by middleware), falling back to
    the process-wide user outside hosted mode. The ~40 call sites do not change.
  - The Host check also accepts the configured public hostname; Origin accepts `https://` for it.
  - The session token is derived per user (HMAC of the user name with a per-process secret) instead
    of one global token, so a page served to one user cannot make changes as another.
  - `RunManager.get` checks that the run belongs to the caller (today an in-memory run is returned for
    any valid id). The existing `MAX_CONCURRENT` cap stays, with a clear "busy" message.
- **Single replica**, min = max = 1, so in-memory runs and file locks stay valid. A restart ends
  running jobs (they are recorded as interrupted).
- **Storage:** `/workspace` on an Azure Files volume.
- **SQL:** Azure SQL, public access off, private endpoint and private DNS in the app's VNet. The
  hosted `safety.yaml` sets `sql_authentication: true`, lists the server in `sql_server_allowlist`,
  and names the hosted approvers. The SQL login is supplied as `SYNTHGEN_SQL_UID`/`SYNTHGEN_SQL_PWD`
  secrets.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Who signs people in | Platform (Container Apps Entra authentication) | App-side OIDC | Smaller attack surface; no auth code or secrets in the app |
| User name form | Local part of the UPN, lower-case | Full UPN; Windows name | Matches the existing exact-match `approvers` style; hosted approvers are listed as e.g. `mgerow` |
| Hosted behaviour | Opt-in `--hosted` mode | Always on | Local and Docker Desktop use stays unchanged and unaffected by a missing header |
| Token | Per-user HMAC | One global token | Cheap, stateless, closes cross-user CSRF |
| Scale | One replica | Several + run store | Audience under 10; not worth the complexity |
| Network | Internal-only environment | Public with auth | No sign-in was built in the app; keep it off the internet |
| SQL identity | Shared SQL login from secrets | Per-user Entra token; managed identity | Accepted for a non-production synthetic database; manifests still record the user |

## Risks and open questions
- **Network access.** Only admin accounts have VPN access to the resource group. Developers need a
  path to an internal-only environment (VPN group, jump host, or similar). Owner to decide.
- **Header trust.** Must confirm the platform overwrites client-supplied `X-MS-*` headers and that
  the app is reachable only through the authenticated ingress.
- **Identity change.** A person's hosted name (`mgerow`) differs from their Windows name
  (`m020682`), so local drafts do not appear in the hosted app. Approvers are listed by hosted name.
- **Okta federated with Entra.** The platform trusts Entra (which hands off to Okta), so the app is
  unchanged, but the value in the identity header may not be a plain address (federated or guest
  accounts, `#EXT#` forms, or a login that is not the email). The header name and the
  normalisation rule are therefore settings, tested against real forms from a developer account
  before the approver list is written. Going straight to Okta as a custom OpenID Connect provider is
  possible but not chosen: Conditional Access, group restriction and Azure RBAC already live in Entra.
- **User collisions.** Two UPNs with the same local part would share a name; unlikely in one tenant.
- **Azure Files.** File locking and speed under SMB are untested; `location_problems` must accept
  the mount.
- **Restart.** A restart or revision update ends running jobs.
- **Assistant.** It is on by default and billed to one shared key; the per-user daily limit stays.
- **Logs.** Confirm Log Analytics and ingress logs hold counts only, not message content.

## Success criteria
- Two simulated users cannot read, cancel, download or approve each other's drafts and runs.
- Approver actions succeed only for names in the hosted `approvers`.
- A request without the identity header is refused in hosted mode; local mode is unchanged.
- The full existing test suite passes, plus new hosted-mode tests.
- A developer on the network signs in, creates a draft, runs a generate, and loads into the
  private Azure SQL database.
