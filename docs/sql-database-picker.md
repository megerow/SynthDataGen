# The database drop-down: set-up for the owner

On the Run screen, **Load into a sandbox SQL Server** can show the databases on the server in a
drop-down. It is **off** until the owner sets a name prefix in the locked safety settings. The app
only **lists**: it never creates, changes or drops a database. (Creating from the app was designed
and then removed by the owner; see `docs/specs/sql-database-picker/DESIGN.md`.)

Works with **Azure SQL Database** and the **SQL login** sign-in only (the web app itself talks to the
server for the list; it cannot sign in interactively for a person).

## What it does

- Lists only databases whose name starts with the prefix. Nothing else on the server is shown.
- A load into a database outside the prefix is refused, in the web app and on the command line,
  whenever a prefix is set.
- If the list cannot be read (for example the login cannot connect to `master`), the screen says so
  and the person can still type a prefixed name.

## 1. The locked setting

In the safety folder's `safety.yaml` (baked into the image, so rebuild after changing it):

```yaml
sql_database_prefix: "synth-"      # empty = the whole feature is off
sql_authentication: true           # the drop-down uses the SQL login
```
Pick a prefix your test databases already match, since loads outside it are refused. Databases are
created by the owner (for example in the Azure portal), not by this app.

## 2. The SQL login

To list, the login must be able to connect to `master`. A contained database user (the kind that
lives inside one database) cannot, so `synthapp` must be a **server login** with a user in `master`
and a user in each database it loads into. Run these as the server admin, using the **same password**
the container already has in `SYNTHGEN_SQL_PWD`.

In the `master` database:

```sql
CREATE LOGIN synthapp WITH PASSWORD = '<the same long random password>';
CREATE USER synthapp FROM LOGIN synthapp;          -- lets the login connect to master to list
```

In each database it loads into, replace the contained user with one that belongs to the login:

```sql
DROP USER synthapp;                                -- only if the old contained user exists
CREATE USER synthapp FROM LOGIN synthapp;
ALTER ROLE db_datareader ADD MEMBER synthapp;
ALTER ROLE db_datawriter ADD MEMBER synthapp;
ALTER ROLE db_ddladmin  ADD MEMBER synthapp;
```

No server-level role is needed, because the app does not create databases.

## 3. Check it

1. Restart the app with the new image and open Run, then **Load into a sandbox SQL Server**, choose
   the server. SQL login is preselected when it is ready, and the drop-down lists your prefixed
   databases.
2. Choose one and load a small example into it.
3. Type a name outside the prefix in the Database box: it should be refused.

What only a manual run can prove, because Microsoft's documentation does not say: which databases
`sys.databases` shows to this login when it connects to `master`. If the list is empty or short,
the person can still type a prefixed name.

## Risks to know

- The prefix is enforced by this app, not by SQL. Anything that talks to the server directly with
  this login is not bound by it.
- The login now exists at server level (it can connect to `master`), so keep its password as a
  platform secret and the server's firewall narrow.
