# DESIGN: SQL Server login (user name and password) for the sandbox loader

**PRD:** Pending — no formal PRD yet (request from the owner, Mark Gerow)
**Branch:** feature/sql-server-login (to be created from feature/synthetic-data-generator when the plan is approved)
**Status:** Implemented

## Problem and audience
The SQL Server loader signs in only with a Microsoft Entra ID token. Some sandbox servers (on-premises SQL Server, or Azure SQL with SQL authentication enabled) only accept a SQL login (`UID`/`PWD`). Developers and analysts who load into those servers cannot use the tool today.

## Goals
- Allow loading with a SQL login, switched on only by the locked safety settings.
- Keep every other protection: host allowlist, required encryption with a valid certificate, existing-table check, tool-created marker, one rolled-back transaction.
- Keep secrets out of config, the repo, the image, the UI, logs, run records and error messages.

## Non-goals
- Accepting a free-form connection string (it could relax encryption or name an unlisted server).
- Storing passwords anywhere (no config, no workspace, no keychain).
- Windows integrated authentication.
- Changing the Entra ID path, which stays the default.

## Constraints
- This relaxes DESIGN rev 7/10 ("no passwords are used"). The owner approved the change in principle; the firm's Security team may need to confirm, and some servers disable SQL logins entirely.
- CLAUDE.md: credentials come from the environment only.

## Architecture
- **Locked setting** `sql_authentication: false` in `safety.yaml` (default off). Only an owner-controlled safety directory can turn it on, so a user config or the UI cannot.
- **Choosing the method:** `auth: entra` (default) or `auth: sql` on the CLI (`--auth`), in the Run screen, and in the run request. `sql` is refused unless the locked setting allows it.
- **Credentials:** read from `SYNTHGEN_SQL_UID` and `SYNTHGEN_SQL_PWD` in the environment of the process that does the load (for the web app, the environment of the app itself). Missing values give a clear message naming the variables. The Run screen shows whether they are set (yes/no) and never their values.
- **Connection string:** built by the tool from allowlisted host, port and database, plus `UID` and `PWD` with braces and escaping for special characters. `Encrypt=yes;TrustServerCertificate=no` stays fixed, and the post-connect encryption check stays.
- **Never logged:** the password is never written to logs, run records, audit manifests, errors or the browser. The audit manifest records the method (`sql`), not the user name.
- **check-target** works for both methods.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Where credentials live | Environment variables | Config file, UI form, keychain | Matches CLAUDE.md; nothing stored or typed into a browser. |
| Enablement | Locked safety setting, default off | A user option | Only the owner or security should be able to allow passwords. |
| Connection string | Built by the tool | Accept a pasted string | A pasted string could drop encryption or point elsewhere. |
| Allowlist | Same host list | Separate list for SQL logins | One list of permitted servers is easier to audit. |

## Risks and open questions
- A password in an environment variable is visible to other processes of the same user. Acceptable for a local developer tool; use a low-privilege sandbox login. Document it.
- SQL logins are weaker than Entra ID and bypass conditional access; Security should confirm acceptance.
- Special characters in passwords (`;`, `}`, `{`) need correct escaping; covered by tests.
- Like the existing loader, this can only be tested here with a fake driver; a real-server test is an owner-run task.
- Open: should the web app let a user type the password into the page for the session? Not in this version.

## Success criteria
- With the setting off, `auth: sql` is refused on every surface with a message saying how it is enabled.
- With it on and credentials set, the built connection string contains the escaped credentials, encryption stays required, and the host must be allowlisted.
- The password never appears in any log, record, error text or API response (tests search for it).
- The Entra ID path behaves exactly as before.
