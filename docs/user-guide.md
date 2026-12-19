# SynthDataGen user guide

> The complete, illustrated guide (setup flowchart, every config setting, screenshots and the full
> command-line reference) is in [guide/USER-GUIDE.md](guide/USER-GUIDE.md). This page is the shorter task-oriented one.

SynthDataGen makes **fully fictional** test data that fits your database schema. It is built from
the table definitions (DDL), a config of rules and settings, and cleared aggregate figures. It never
reads production data, and its core needs no AI model.

> **Data rules (apply to everyone, always).**
> - Never paste real client, matter, or personnel data into a config, rule, test, prompt, issue, or
>   chat. Share only DDL, table and column names, and cleared aggregate figures.
> - Every generated name and identifier comes from fictional or reserved ranges (`example.com`,
>   `555-01xx`, and so on). A built-in **leak check** refuses to write data that matches the firm's
>   blocked list; you cannot turn it off or edit it.
> - AI is used only to build reviewed **text pools** (long free text), offline, from fabricated seed
>   files, with approved providers. Generating data never calls an AI.

Two ways to work: the **web app** (for analysts; no code) and **config files** (for developers).
Both change the same thing: a project's config.

## The web app

Start it (`synthgen ui`, or the Docker command in [docker.md](docker.md)) and open
<http://127.0.0.1:8765/>. The tool only answers your own machine.

| Screen | What it is for |
|---|---|
| **Projects** | One project per scenario (billing, patents...). Import a DDL file to start a new one. |
| **Overview** | What was read from the DDL, and anything that needs attention. |
| **Settings** | Row counts, how each column is filled, distributions, presets, seed, edge cases. |
| **Rules** | Business rules between columns and tables, with a test before you save. |
| **Preview** | Build a small set in memory, see the checks, samples, and settings-vs-result tables. Browse, sort, and search every row. |
| **Run** | Check only, generate files (CSV, Excel, JSON, SQL), load a local SQLite file, or load the Azure sandbox. |
| **History** | Past runs with their full output and files. |
| **My changes** | Your private draft: what changed, discard it, or export it for review. |
| **Safety** | Read-only view of the locked settings in force. |

### Start a new scenario

1. **Projects > Import a schema.** Choose a name and the `.sql` file (a script from SQL Server
   Management Studio works). Any common encoding is fine.
2. Read the **Schema check**. *Needs attention* items mean part of the schema was not understood
   (for example a table was left out); the advice says what to simplify.
3. Open the project and go to **Settings**. The importer already wrote a starter config, guessing
   how to fill each column from its name and type. Check the guesses, especially names and dates.

### Change how data is generated

All changes save automatically as **your draft**. Nothing shared changes until the owner adopts
your draft.

- **Add rows or a table's volume:** *Settings > Row counts*. Tables are the ones in the DDL; the
  app cannot add or change tables or columns (change the DDL by importing it as a new project).
- **Change how a column is filled:** *Settings > Columns*, open the table, pick a generator, and
  fill in its settings. `(automatic)` means the tool chooses from the column's type and name.
- **Add a distribution** (for example hours per entry): *Settings > Distributions*, give it a name
  and a shape, and enter cleared figures only (median and 90th percentile, or mean and spread).
  Then choose it in a numeric column's `distribution` setting.
- **Fill a file-name column** (such as an attachment's `FileName`): choose the `filename` generator. It makes
  names like `Corvan-Biologics_Agreement_000012.pdf`, all different. Set `extension` to `pdf` to use one file
  type, or `extensions` to a list such as `["pdf", "docx"]` to mix them. Left blank, it mixes pdf, docx, xlsx,
  and txt. A name that must be shortened to fit the column keeps its extension. The `pattern` generator can
  also do it (`pattern` = `Doc-{n:06d}.pdf`, where `{n}` is the row number), but every name then looks alike.
  The importer picks `filename` on its own for columns called `FileName`.
- **Add a text column** (free text such as a matter description): choose the `text` generator.
  `mode: template` builds sentences from a template (`matter_description`, `time_narrative`,
  `conflict_note`, `invoice_line_description`, or a template a domain pack adds); `mode: pool`
  draws from an approved AI-built pool, chosen from a list in Settings. Build and approve pools on the
  **Text pools** tab (next section). An unapproved pool is refused.
- **Add a rule:** *Rules > New rule* (next section).
- **Make a smaller or bigger set:** *Settings > Presets* (for example `demo` is a tenth of the full
  size). Choose the preset on the Preview and Run screens.

### Files in binary columns (sample files)

A column that holds a file (`VARBINARY`, for example an attachment) can be filled with a small **fictional sample file**
instead of being left empty.

1. In *Settings > Columns*, pick the **`sample_file`** generator. A starter config already does this for `VARBINARY(MAX)`
   columns, matching each to the file-name column beside it (`FileName` for `OriginalBinary`, `ProcessedName` for
   `ProcessedBinary`).
2. **Tick the file types** you want (pdf, docx, xlsx, txt, csv, rtf, eml, png, bmp; none ticked means every type), or list
   them in the config as `types: [pdf, xlsx]`.
3. **Match the file name:** set *follow* to the text column holding the name. Each row then gets a file of the type its
   extension names, so `Agreement_000012.pdf` always holds PDF bytes. For the match to work the name column should use the
   `filename` generator, limited to types that have a sample (`extensions: [pdf, xlsx]`). The settings are checked when
   the config loads: a name type with no sample, or a missing column, is reported before anything is generated.

The **Samples** page lists the files that are available and lets you open one to see it. Built-in samples ship with the tool
(two PDFs, two Word documents, two spreadsheets, text, CSV, RTF, an email, and two images). A **named approver** can add files
to the shared library (the `samples` folder in the workspace); everyone else asks one of them. A file must be fictional:
it is checked for size (up to 5 MB), real type, and, for text inside it, the blocked list, but images and scanned
pages cannot be read automatically, so look at it first. Samples are named in a manifest with their SHA-256; a changed file is
refused.

**Your project's own files.** Open the project's **Samples** tab to see every sample the project can use and to **add a
file for this project only**. Anyone who can open the project can add or remove its files; they are checked the same way
(type, up to 5 MB, blocked-text scan, and you tick that the file is fictional), at most 50 files and 50 MB per project, and each
addition or removal is recorded in `samples/audit.log` in the project folder with the user name. A file cannot take the name
of a built-in or shared sample. A file that a settings file or a draft names under `samples:` cannot be removed until it is
taken out of those settings.

**Tags.** Give a file one or more **tags** when you add it (words such as `memo`, `notice`). In *Settings > Columns*, tick
tags beside the file types, or write `tags: [memo]`: the column then uses only samples with one of those tags (combined with
`types` or `samples` if you set them). Where a sample lives is also a tag, set automatically: `built-in`, `shared`, `project`,
so `tags: [project]` means only this project's own files. A tag no sample has is reported when the config loads. If you
use `tags` together with `follow`, keep the file-name column's `extensions` to the types that have a tagged sample.

What you see: a **preview** and **Excel/CSV/JSON** show `<pdf, 1,042 bytes>` instead of the bytes (`<text, 36 bytes>` for a text file). A **SQLite or SQL Server load**
stores the real file. A `.sql` script carries it as hex, up to 20 MB of files (more is refused; load directly instead). Rows share
the bytes in memory, but a database receives every copy, so thousands of rows of large files make a large load; the
preview warns when the files total more than 500 MB. Types needing a sample that does not exist (a `.msg` name, say) stop
with a message listing the available types.

### Text pools (AI-written text)

For long free text such as message bodies, the **Text pools** tab builds a *pool* of fictional examples with an
approved AI service, then you read and approve it. Generating data never calls an AI; it only picks from approved pools.

1. **Services:** the tab shows which services are *ready*. A service is ready when its key is set in the environment the
   app was started from (for the Claude API, `ANTHROPIC_API_KEY`). The key is **never typed into the page**; set it in
   Windows and restart the app. A local Llama 3 (Ollama) needs no key and keeps everything on your computer.
2. **Build a new pool:** give it a name, the service and model, how many items (start with 5), and what to write. Add seed
   examples: pick a seed file already in the project, or type **a few invented examples**, one per line, and tick that
   they are invented. The seed is the only text sent to the service, and it is checked against the blocked list first.
   A confirmation says what will be sent before anything leaves your computer.
3. **Read and approve:** when the build finishes, open *Read samples and approve*, page through at least 20 items
   (all of them for a small pool), tick *I read these samples and found nothing real*, and approve. Look for anything that
   could be a real person, client, company or matter: the automatic checks only catch what is on the blocked list.
   Your name and note are recorded with the approval.
4. **Use it:** in *Settings > Columns*, pick the `text` generator for the column, set `mode` to `pool`, and choose the pool.

The owner sets the largest build allowed (`pool_ui_max_items`, `pool_ui_max_requests` in the locked safety settings).

### Rules

A rule is something every row must satisfy, for example "a matter cannot close before it opens".

1. *Rules > New rule.* Pick the table and write the condition like a SQL CHECK constraint:
   `closed_on IS NULL OR closed_on >= opened_on`. The **Start from a pattern** list helps.
2. To compare against a **parent row** (a matter reading its client), tick the parent under *Read a
   parent row*. Give it a short name, then use `name.column` in the condition:
   `opened_on >= client.opened_on`.
3. Click **Test against a preview.** It checks the condition on a small generated set and shows
   how many rows break it, with examples. A rule that most rows break means the generators need
   to change, not just the rule; see the [rules guide](rules-authoring-guide.md) for `match`,
   `date_offset`, and `aggregate`, which make data satisfy rules instead of retrying.
4. **Save rule.** Empty values (`NULL`) pass unless the condition says otherwise, as in a database CHECK.

### Preview and check

*Preview > Build preview.* It generates in memory, runs every check, and shows:
- the checks (integrity, rules, cross-table, distribution, leak, pools),
- **Samples** (first rows and a random sample; *Show a different sample* re-samples),
- **Browse all rows** (sort by clicking a heading, search every column, page through),
- **Settings vs. result** (how closely empty-rates, choices, and distributions match what you set).

Large configs are refused for preview; choose a smaller preset.

### Produce data

*Run*, then choose what to do. The output is the same as running the command line, shown as it
happens. Files land in your project folder, listed under the run with download links.

- **Check only:** generates in memory and validates. Nothing is written.
- **Generate files:** CSV (one file per table), an Excel workbook, JSON, or a SQL script.
  Every export also writes `schema.sqlserver.sql`: your schema's tables, keys and indexes only, with a `GO` after
  each statement and no `USE` or database name, so it runs in whichever database you load into. Database and user
  setup, views, procedures and triggers from the original script are left out (the file's header says how many).
  Text is always written as text in Excel, never as a formula.
- **Local SQLite:** a `dev.db` file you can open with any SQLite tool.
- **Sandbox SQL Server:** pick a server from the permitted list, enter the database name, and start.
  Sign-in opens in your browser (or shows a device code in the output). The list of permitted servers is locked.
  Use *Replace tables this tool created earlier* to reload; the tool never drops anything it did not create.
  If the server only accepts a **SQL login** (user name and password), the owner must first allow it (see
  *SQL login* below); then choose *SQL login* as the sign-in.

### Skipping tables, and emptying tables before a load

**Skip tables.** A ticked table is left out of a database load entirely: not created, not emptied, not loaded. Tick them
on the Run tab for one run (*Tables to skip*, SQL Server and SQLite), or save the choice with the project under
*Settings > Loading* (`load: {skip_tables: [...]}` in the config); on the command line use `--skip-table NAME`
(repeatable). The two lists combine. Names are `Name` or `schema.Name`, ignoring case. A table that other loaded tables
point to can only be skipped together with those tables (their generated rows would refer to parents that never get
loaded); the app ticks them for you and the command line lists them in the message.

**Empty these tables first.** When the tables already exist and an earlier load left rows in them, the load stops with
"table X is not empty". *Empty these tables first* deletes those rows, then loads, in one transaction: if the load fails,
the rows are put back. It is deliberately hard to turn on:

- The owner enables it in the **locked** safety settings (`allow_empty_tables: true`, off by default). Until then the
  tick is greyed out and says why. `protected_tables: [name, ...]` lists tables that are never emptied;
  `__EFMigrationsHistory` is always protected.
- It only works with *The tables already exist* (SQL Server) or `--existing-schema` (SQLite).
- Click **Show the plan** to see which tables would be emptied and how many rows each holds, then **type the database
  name** to enable Start. On the command line: `--empty-first --confirm-database NAME` (for a SQLite file, the file name);
  `--plan` shows the plan and stops.
- Only tables the load fills are touched (a table with no rows to load is left alone), children before parents, never a
  protected table (a protected table that holds rows stops the load: skip it), and never when a table outside the data set
  holds rows that point at a table being emptied.
- Deleting fires any delete triggers and cascades the database has; the tool does not look inside them. Use it on a
  development database only. The manifest records the rows deleted per table.

SQLite also gets `--existing-schema` (load into a file whose tables are already there; refused together with `--replace`).
`--replace` itself is unchanged.

### Moving a project: export and import

**Export** (Overview tab, *Export this project*, or `synthgen workspace export-project NAME --out FILE.zip`) writes one
file holding the project's *definition*: the schema, the shared settings (and any pack files they use), the project's own
sample files, and its approved text pools with their seed files. It never holds drafts, run output, backups, the adoption
log, or denylist files. Exporting the same project twice gives identical files. The app shows what is in the file and what
was left out (for example an unapproved pool). Check it before you share it: it must hold fictional data only.

**Import** (Projects page, *Import a project file*, or `synthgen workspace import-project FILE.zip [--name NAME]`) always
creates a **new** project; it never overwrites one. If the name is taken it asks for another. The whole file is checked
before anything is created, and if anything is wrong nothing is: names and sizes inside the zip, every file's checksum,
the schema, every setting (the normal checks), sample files (as for an upload), and the safety checks on all text. A match
is reported by file and entry, never by the text itself. Any user can import.

Things to know:

- **Text pools come in unapproved.** An approval inside a file proves nothing, and approval belongs to each environment
  (its own safety settings and approvers). The Text pools tab shows *Imported, needs approval here*; an approver reads and
  approves each pool again. Until then a config that uses it does not validate.
- **Denylist files are never exported.** If a config named an extra denylist file, the import drops that reference and
  says so; the locked denylist still applies. Add the file back if the project needs it.
- **Versions.** The file records the tool version and a format number. A file in a newer format is refused with advice to
  export it again from a matching version.
- Each export and import adds a line to `transfers.log` in the workspace (who, when, the file's checksum).

### Documentation, and the export for MCP

The **Documentation** tab makes a data dictionary, a data model document, a draft ontology and an *LLM pack* that helps a
model write SQL. They are made from names, types, keys, the values the DDL's CHECKs allow, and the descriptions people
write, never from data. Three things make the pack more accurate:

- **Descriptions.** Describe the keys, links and coded columns first; the tab shows how many columns are described, and
  the Suggestions panel names the ones still blank. When the owner allows it, the assistant can suggest descriptions (it
  sees only names and the descriptions already written).
- **Example queries.** *Add an example query* saves a question and one read-only SQL query that answers it. It is saved
  only when it parses and names tables that exist, and only after you confirm it is fictional. Pairs live in the
  project's `queries/` folder and travel with an exported project.
- **Review marks.** *Mark reviewed* says a person has checked a table. It counts once the draft holding it is adopted.

**Download for MCP** (or `synthgen docs CONFIG --zip FILE.sdgdocs.zip`) writes everything as one file for an MCP server
or another tool. The file holds the documents, the example queries, their JSON Schemas, and a manifest with each file's
hash. The same project always gives the same bytes. Tools keep it under the project's **source ID** (set on the
Overview tab). Set that before the first export, because a tool sees a new ID as a new source. The file is described for
tool builders in [the export contract](export-contract.md). It is not a project file, and *Import a project file*
refuses it.

### SQL login (user name and password)

By default the tool signs in with your Microsoft account (Entra ID) and never uses a password. A server that only
accepts SQL logins needs two things:

1. **The owner switches it on** in the locked safety settings: `sql_authentication: true` in `safety.yaml`. It cannot be
   turned on from the app, a config, or the command line. The server must also be on the permitted list.
2. **The login is supplied through the environment**, in the window or container that starts the app or the command:
   `SYNTHGEN_SQL_UID` and `SYNTHGEN_SQL_PWD`. They are never typed into the page, never saved, and never shown or logged
   (the Safety and Run screens only say whether they are set). Use a low-privilege sandbox login: other programs
   running as you can read your environment.

```
$env:SYNTHGEN_SQL_UID = "sandbox_loader"      # PowerShell
$env:SYNTHGEN_SQL_PWD = "<password>"
synthgen load config.yaml --sqlserver HOST --database NAME --auth sql
```

The connection is always encrypted with a valid certificate; there is no way to relax that, and a pasted connection
string is not accepted.

### Windows sign-in and servers with a self-signed certificate

A domain SQL Server is usually reached with your Windows account (SSMS *Windows Authentication*) and may present a
certificate nobody trusts. Both are handled in the locked safety settings, so only the owner can switch them on:

- `windows_authentication: true` lets the Run screen offer **Windows sign-in** (`--auth windows` on the command line). The
  tool connects as the account you are logged in with; no password is typed or stored. It needs a Windows machine joined
  to the domain, and is not available in the Docker image.
- `trust_server_certificate_hosts: [SERVERNAME]` names servers whose certificate is **not verified**. The connection is
  still encrypted, but the tool cannot prove the server is who it claims to be, so use it only for a known sandbox on the
  firm network. The run output and `check-target` say when this applies. A certificate from the internal authority
  makes it unnecessary.

Both lists are exact names (no wildcards) and the server must also be on the permitted list.

### Share a change

*My changes* shows your draft as a diff. **Export for review** downloads a zip to send to an approver. If
you do not want the change, **Discard my changes**. Your draft never affects other analysts.

### Approve changes (approvers)

Changes only reach the shared settings when a **named approver** adopts them. The approvers are listed by the owner in the
locked safety settings (`approvers: [name1, name2]` in `safety.yaml`; the names are Windows user names). In a shared copy
behind the Windows sign-in proxy, the owner can also name groups (`approver_groups`), and members of those groups are
approvers too. Until some are listed, nobody can adopt from the app (the command `synthgen workspace adopt` still works).

- Open **Review** in the top bar. An approver sees every waiting draft; everyone else sees only their own and who the
  approvers are.
- **Review** a draft: it shows the difference from the shared settings, whether the draft passes its checks (it is generated
  in memory), and a warning if the shared settings changed after the draft was started.
- **Adopt**: type the project name to confirm. If the shared settings changed since the draft began, tick *adopt anyway*
  after reading the difference. The previous version is kept next to the config as `config.yaml.bak-<time>`, the draft is
  removed, and a line is added to the project's `adoptions.log` (who adopted whose draft, and when).
- A draft with problems cannot be adopted. The server refuses anyone who is not an approver, not only the buttons.

The user name is your Windows account. This is a safeguard and an audit record, not a login: it does not stop someone who
deliberately runs the app under another account.

### Delete a project

On a project's **Overview**, scroll to **Delete this project**. You type the project's name to confirm, and the app
lists whose drafts and runs go with it (on a shared drive that can include other people's). Nothing is erased: the
project moves to a `.trash` folder inside the workspace, with a `DELETED.txt` saying who deleted it and when. To
restore one, the owner moves its folder back to the workspace and renames it to the project name; to empty the
trash for good, delete the folder by hand. A project cannot be deleted while one of its runs is in progress.

### Schemas from other databases

If the DDL uses type names SQL Server does not have (`UTINYINT`, `USMALLINT`, `UINT`, `UBIGINT`, `MEDIUMINT`,
`BOOLEAN`), they are read as the SQL Server type that holds the same values (`TINYINT`, `INT`, `BIGINT`, `BIGINT`,
`INT`, `BIT`) and the schema check says so. Data generates and previews normally; to *load into SQL Server*, the DDL
itself must use types SQL Server accepts. To limit a column to particular values (for example a status that is 0 to 4
or 9), set its generator to `choice` with the values `[0, 1, 2, 3, 4, 9]`.

## Config files (developers)

Everything above is a view of a YAML config. See the [rules guide](rules-authoring-guide.md) for the
full format and the editor setup (autocomplete and error squiggles from `schema/config.schema.json`).

```
synthgen init --ddl schema.sql                      # starter config from a DDL file
synthgen validate-config config.yaml                # structure and references
synthgen validate config.yaml [--preset NAME]       # generate in memory + every check
synthgen summarize config.yaml                      # samples and settings-vs-result
synthgen generate config.yaml --out out --format csv,xlsx
synthgen load config.yaml --sqlite dev.db           # or --sqlserver HOST --database NAME
synthgen check-schema schema.sql [--azure]          # plain-language DDL report
synthgen workspace create-project Billing --ddl schema.sql
synthgen ui                                         # the web app
```

Add a table to a scenario by changing the DDL and re-importing it (a new project, or a new config
for the same project); then list the table under `volumes:` and, if needed, `tables:`. Add a
rule, distribution, or text column by editing the config as in the rules guide; its snippets are
checked against the real schema by the test suite, so they stay accurate.

## When something goes wrong

- **A check fails:** the message names the table, column, and rule. A *leak* failure means a
  generated value matched a blocked pattern; the data was not written. Change the generator, never
  the safety list.
- **"no valid row after 50 attempts":** the generators cannot satisfy a rule or a unique key. The
  message says which; lower a row count, widen a range, or use `match` / `date_offset`.
- **"not on the list of permitted SQL Servers":** loading is limited by the deployment. Ask the owner.
- **The app says it cannot reach the tool:** it stopped; start it again.
