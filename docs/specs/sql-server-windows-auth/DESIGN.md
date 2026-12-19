# DESIGN: Windows sign-in and a locked certificate exception for the SQL Server loader

**PRD:** Pending — no formal PRD yet (request from the owner, Mark Gerow)
**Branch:** feature/sql-server-login (continues the SQL login work; same loader code)
**Status:** Implemented

## Problem and audience
The sandbox server the owner needs to load into (`AZWD-SB4`) is an on-premises, domain-joined SQL Server. It (1) presents a self-signed certificate that no machine trusts, so the loader's strict certificate check fails, and (2) is reached in SSMS with Windows Authentication, which the tool does not offer (Entra ID will not work on it, and a SQL login may not exist).

## Goals
- **Windows sign-in:** the tool connects as the logged-on Windows user (`Trusted_Connection=yes`), the way SSMS does. No password is typed, stored or read.
- **Certificate exception:** a locked list of exact server names for which the server's certificate is not verified. The connection is still encrypted.
- Both are off by default and can be turned on only by the owner in the locked safety settings.

## Non-goals
- Any way to relax encryption itself (`Encrypt=yes` stays fixed and the post-connect encrypted-session check stays).
- Wildcards in either list, or enabling either from a config, the UI or the command line.
- Windows sign-in from the Linux Docker image (no Kerberos setup there); the tool says so.
- Fixing the server's certificate (the better long-term answer is a certificate from the internal CA, which makes the exception unnecessary).

## Constraints
- Both items relax rules recorded in DESIGN rev 7 (certificate always verified; no integrated auth). The owner approved this in chat. Security may want to confirm.
- Not verifying the certificate means the tool cannot prove the server is who it claims to be; on a firm network behind the VPN this is a modest risk, accepted by the owner for the named server only.

## Architecture
- **Locked settings** in `safety.yaml`: `windows_authentication: false` (boolean) and `trust_server_certificate_hosts: []` (exact host names, no wildcards, compared after the same normalisation as the allowlist). A host must also be on `sql_server_allowlist` to be loaded at all.
- **Auth mode `windows`** (`--auth windows`, and in the Run screen when allowed): `Trusted_Connection=yes`, no UID/PWD, no token. Refused unless `windows_authentication` is true. Refused with a clear message inside the Docker image.
- **Connection string:** `TrustServerCertificate=yes` only when the target host is on the trust list; otherwise `no` as today. `Encrypt=yes` always.
- **check-target** adds a result line saying the certificate was not verified, naming the locked list, whenever the exception is used; the run output shows the same note.
- **UI:** Run screen offers "Windows sign-in" when allowed; Safety page shows both settings and which servers have the certificate exception.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Certificate | Per-server locked exception | Global trust flag; install the cert on each laptop | A global flag weakens every server; per-laptop installs are impractical for a self-signed server certificate. |
| Where it is set | Locked safety settings | Config, UI, CLI | Same as the allowlist: only the owner. |
| Windows auth | `Trusted_Connection=yes` | Prompt for domain credentials | No secret handled; matches SSMS. |
| Default | Both off | On | Nothing changes for existing installs. |

## Risks and open questions
- Windows sign-in uses whichever account is logged on (for the owner, possibly an admin account). Use an account with only the rights the sandbox load needs.
- Not verifying the certificate allows a machine-in-the-middle on the network path; mitigated by VPN and the per-server list. A proper internal-CA certificate removes the need.
- Tested only with a fake driver until the owner runs it against `AZWD-SB4`.

## Success criteria
- With both settings off, behaviour is unchanged and `--auth windows` is refused.
- With `windows_authentication: true`, the connection string has `Trusted_Connection=yes` and no `UID`/`PWD`/token.
- `TrustServerCertificate=yes` appears only for hosts on the trust list; `Encrypt=yes` always; a wildcard entry fails to load.
- The run output and `check-target` state when the certificate is not verified.
