# PLAN: Multi-user hosting (Azure Container Apps)

Design: docs/specs/multi-user-hosting/DESIGN.md

## Status
Approved

## Tasks
- [x] Confirm against Microsoft docs: identity header names, that the platform overwrites client-sent copies, and that built-in authentication works in an internal environment
  (Done: Microsoft Learn says external requests cannot set the identity headers and names `X-MS-CLIENT-PRINCIPAL-NAME`; it does not say whether built-in authentication works in an internal-only environment, so the walkthrough task must prove it)
- [ ] Capture the identity header a real developer account produces through Okta/Entra (plain, federated, guest); fix the header name and normalisation rule from that, and make both settings
- [x] Hosted settings object: `--hosted`, `--public-host`, env equivalents; refuse hosted mode without a public host
- [x] Request-scoped user: context variable set by middleware; `Service.user` reads it, falls back to the process user (tests first)
- [x] Hosted identity middleware: read and normalise the header; 401 without it; local mode untouched
- [x] Security layer: allow the public hostname; accept `https://` Origin for it; keep the localhost rules
- [x] Per-user session token (HMAC of user with per-process secret); page serves the caller's token
- [x] `RunManager.get`: a run is visible only to its owner (status, cancel, download, files); 404 otherwise
- [x] Runs: keep `MAX_CONCURRENT`; clear message when busy; a restart already shows unfinished runs as failed (found in `_load_from_disk`)
- [x] Two-user isolation tests: drafts, runs, run ids, approvals, forged-header rejection
- [ ] Test that the assistant's daily call count is kept per hosted user
- [x] Check `location_problems` against an Azure Files mount (it only rejects the source tree and warns on git repositories, so a mount passes; SMB locking and speed are proved in the walkthrough)
- [x] Hosted `safety.yaml` example: `approvers`, `sql_authentication: true`, `sql_server_allowlist`; docs on building a hosted image with `-SafetyDir`
- [x] Deployment guide `docs/azure-container-apps.md`: network, SQL private endpoint, ACR, Entra authentication and group, secrets, volume, verification steps
- [x] Update USER-GUIDE and docs/docker.md (hosted mode, user names, what a restart does); resync the bundled guide
- [x] Full test suite green (1654 passed)
- [ ] Manual walkthrough in a dev resource group with two developer accounts (the checklist is at the end of docs/azure-container-apps.md); also settles the header-capture task above
