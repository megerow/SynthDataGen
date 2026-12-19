# DESIGN: SQL database drop-down and create-on-the-fly

**PRD:** Pending — no formal PRD yet
**Branch:** feature/sql-database-picker
**Status:** Draft

## Problem and audience
When loading into SQL Server from the web app, the person types the server and database names by
hand. They would rather pick from the databases that exist and, when none fits, create a new one in
the same screen. Audience: the same developers who use the Run screen today (fewer than 10),
against the Azure SQL server in this environment.

## Goals
- On the Run screen, after the server is chosen, the database field becomes a list of existing
  databases plus a "New database…" choice.
- Choosing "New database…" asks for a name and creates it, then selects it.
- The list and any creation are limited to a locked name prefix, so real databases on the server are
  never shown, chosen or created by this tool.
- Everything is off unless the owner sets the locked prefix; with no prefix the screen behaves as today.

> **Scope change (owner, during the manual check):** creating a database from the app was dropped as
> too cumbersome (it needed a server login, a server role and extra set-up). The app now only lists.
> The create code, endpoint, screen panel, log and the settings `sql_database_create`,
> `sql_database_service_objective` and `sql_database_max_count` were removed. The sections below
> keep the original reasoning for the record; where they describe creating, they no longer apply.

## Non-goals
- Dropping, renaming or resizing databases from the app.
- The on-prem sandbox server (Azure SQL Database only; the create statement and permissions differ).
- Creating logins or users, granting permissions, or changing the server.
- Choosing a size or service tier per database (one locked tier).
- Using Azure's management API.

## Constraints
- CLAUDE.md hard rules stand: no real data; the generator needs no production DB; credentials only from
  the environment. The tool refuses `CREATE DATABASE` in a DDL script today (`plan_ddl`); this feature
  adds one deliberate, narrow, app-issued statement and nothing more.
- Servers must be on the locked `sql_server_allowlist`; the new settings are locked too.
- Listing databases and creating one need server-level rights. A contained database user (today's
  `synthapp`) cannot do either.
- Decisions already made by the owner: Azure SQL only; any signed-in user may create; prefix-scoped
  list; the existing `synthapp` login is widened rather than adding a second login.

## Architecture
- **Locked settings** (new, in `safety.yaml`): `sql_database_prefix` (empty = feature off),
  `sql_database_create` (true/false, default false), `sql_database_service_objective` (one tier, for
  example `S0`), `sql_database_max_count` (most prefixed databases that may exist, default 10).
- **Listing:** connect to `master` on the chosen server with the same login and read `sys.databases`,
  returning only names that start with the prefix. If the login cannot read `master`, the screen says so
  and falls back to typing a name (as today), also limited to the prefix.
- **Creating:** the app checks the name (letters, digits, `_`, `-`; starts with the prefix; not
  already present; the count is below the maximum), then issues one `CREATE DATABASE` with the locked
  service objective. Azure creates it asynchronously, so the app waits until it is online, then selects it.
  Nothing else is run; no drop, alter or grant.
- **Permissions:** `synthapp` becomes a server login (a login in `master`, not a contained user) that is
  a member of the `##MS_DatabaseManager##` server role, with a user mapped in each database it loads.
  The creator of a database becomes its owner, so new databases need no extra grants. Only the server
  admin or the Entra admin can add the login to the role. The set-up SQL goes in the deployment guide.
- **Web app:** one new endpoint to list and one to create, both requiring the allowlist check, the
  prefix and the per-user session token. The Run form's database field becomes a combobox.
- **Audit:** the create action is logged with who, server and database name (no secrets), and shows in
  the run history.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Servers | Azure SQL Database only | Also the on-prem sandbox | One syntax and permission model; the sandbox can follow later |
| Who may create | Any signed-in user | Approvers only; admin-only | Owner's choice for a small trusted team; limited by prefix, count and tier |
| What is listed | Only names with the locked prefix | Tool-created only; everything | Real databases stay out of sight and out of reach |
| Permission | Widen `synthapp` (login in `master`, `dbmanager`) | Second privileged login; Azure management API | Owner's choice: fewer secrets. Larger blast radius, see risks |
| Statements | One `CREATE DATABASE`, nothing else | Allow drop/alter | Keeps the app's reach as small as the feature needs |
| Cost control | Locked tier and maximum count | Per-user choice | Prevents accidental cost and clutter |

## Risks and open questions
- **Widening `synthapp` is the largest risk, but smaller than first thought.** Per Microsoft Learn, a
  member of `##MS_DatabaseManager##` can create databases and delete databases it owns (the ones it
  created), and is not given access to databases it does not own. A leaked login could therefore delete
  the databases this tool created, not the others. The prefix and the app's own limits do not stop
  someone who has the credentials. Mitigations: a long
  random password held as a platform secret, firewall and private-endpoint limits on the server, and a
  later move to a managed identity. Owner has accepted this; revisit if more databases than test ones
  live on this server.
- **Prefix is enforced by the app, not by SQL.** The server will not stop `synthapp` touching other
  databases it is mapped into; only the app's checks and the prefix keep it away.
- **Existing database.** `mgsynth-sql-7k3q` fits a prefix of `mgsynth-`; the prefix must be chosen so
  existing test databases stay usable.
- **Contained user.** Today's `synthapp` is a contained database user; it has to be dropped and
  re-created as a login-backed user, or two logins of the same name will confuse people.
- **Asynchronous creation.** A new database can take tens of seconds to be usable; the screen must wait
  and handle a timeout.
- **Cost.** Each database bills at its tier; the maximum count and tier are the only brake.
- **Findings from Microsoft Learn (create-database syntax and server roles):** the statement runs while
  connected to `master`; `EDITION` and `SERVICE_OBJECTIVE` are given together; creators are the server
  admin, the Entra admin, or a login in the database-manager role; the older `dbmanager` database role
  in `master` cannot be used by contained users. **Not settled:** which databases `sys.databases` shows to
  a member of this role. To be proved in the manual check; if the list is too short, the app falls back
  to typing a prefixed name.

## Success criteria
- With no prefix set, the Run screen is unchanged.
- With the prefix set, the drop-down lists only prefixed databases, and a typed name outside the prefix
  is refused by the server side, not only by the screen.
- A new database can be created from the screen, appears in the list, and a load into it succeeds.
- A name that is invalid, already exists, is outside the prefix, or would exceed the maximum is refused
  with a clear message and nothing is created.
- No SQL other than the one statement is ever issued by this feature (a test asserts it).
- The full suite passes, plus tests for each of the above using a fake connection.
