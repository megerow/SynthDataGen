# SynthDataGen user guide

SynthDataGen builds **fully synthetic, fictional test data** for a development database. It reads the
*structure* of your database (the DDL), applies the rules and settings you choose, and produces
data you can browse, export to files, or load into a sandbox database. It never reads production
data, and the part that generates data needs no AI model and no database connection.

> **Everything in this guide's screenshots is fictional.** The projects are the shipped examples
> (`Example-Legal`, `Example-Patents`, `Example-CashBot`), the user is `demo.analyst`, and the server is
> `sandbox-sql.example.net`.

**Who this guide is for**

| You are... | Read |
|---|---|
| An **analyst** who makes data | [Quick start](#2-quick-start-in-the-web-app), [Tour of the web app](#4-tour-of-the-web-app), [Troubleshooting](#10-troubleshooting) |
| A **developer** who edits configs or scripts runs | [Config reference](#5-config-reference-configyaml), [Command line](#9-command-line-reference) |
| An **approver** who reviews changes and text pools | [Review changes](#review-changes-approvers), [Text pools](#text-pools), [Samples](#samples) |
| The **owner / IT** who installs and locks it down | [Setup process](#1-setup-process), [Locked safety settings](#7-locked-safety-settings), [Environment variables](#8-environment-variables) |

## Contents

1. [Setup process](#1-setup-process)
2. [Quick start in the web app](#2-quick-start-in-the-web-app)
3. [Key ideas](#3-key-ideas)
4. [Tour of the web app](#4-tour-of-the-web-app)
5. [Config reference (`config.yaml`)](#5-config-reference-configyaml)
6. [Other project files](#6-other-project-files)
7. [Locked safety settings](#7-locked-safety-settings)
8. [Environment variables](#8-environment-variables)
9. [Command line reference](#9-command-line-reference)
10. [Troubleshooting](#10-troubleshooting)
11. [Glossary](#11-glossary)

---

## 1. Setup process

Setup has two parts: a **one-time part for the owner or IT** (install, lock down, choose a workspace)
and a **first-run part for each analyst** (create a project and produce data). The chart shows both.

```mermaid
flowchart TD
    subgraph OWNER["Owner or IT: once per installation"]
        direction TB
        O1["Choose how to run it:<br/>Python install or Docker image"] --> O2["Create the controlled safety folder<br/>denylist.txt and safety.yaml"]
        O2 --> O3["Point SYNTHGEN_SAFETY_DIR at it<br/>read-only for users"]
        O3 --> O4{"Will anyone load<br/>SQL Server?"}
        O4 -- yes --> O5["Install ODBC Driver 18 for SQL Server<br/>add the server to sql_server_allowlist<br/>choose sign-in: Windows, Entra or SQL login"]
        O4 -- no --> O6["Skip: files and SQLite need no driver"]
        O5 --> O7["Choose the workspace folder<br/>SYNTHGEN_WORKSPACE, local or a share"]
        O6 --> O7
        O7 --> O8["Name the approvers in safety.yaml"]
    end

    subgraph ANALYST["Each analyst: first run"]
        direction TB
        A1["Start the app: synthgen ui<br/>opens http://127.0.0.1:8765"] --> A2["Projects: Import a schema<br/>upload the DDL .sql file"]
        A2 --> A3["Read the schema check"]
        A3 --> A4{"Needs attention?"}
        A4 -- yes --> A5["Fix the DDL, or accept the notes"] --> A3
        A4 -- no --> A6["Settings: row counts, columns,<br/>distributions, rules"]
        A6 --> A7["Preview: build a small sample"]
        A7 --> A8{"All checks passed<br/>and data looks right?"}
        A8 -- no --> A6
        A8 -- yes --> A9["Run: files, SQLite or SQL Server"]
    end

    O8 --> A1
    A9 --> S1["Share a change: an approver<br/>adopts your draft into the shared settings"]
```

The same flow in words:

**Owner or IT (once)**

1. **Choose how to run it.** Either install the Python package (`pip install ".[sqlserver,excel,ui]"`, needs
   Python 3.12 or newer) on each machine, or use the Docker image (see [docker.md](../docker.md)).
2. **Create the controlled safety folder.** It holds `denylist.txt` (terms that must never appear in output) and
   `safety.yaml` (what the tool is allowed to do). Keep it **outside** the repository and read-only for users.
   Details: [Locked safety settings](#7-locked-safety-settings).
3. **Point `SYNTHGEN_SAFETY_DIR` at that folder.** Without it the tool uses built-in defaults, which are fine for a
   trial but have an empty blocked list and permit no SQL Server.
4. **If anyone will load SQL Server,** install *Microsoft ODBC Driver 18 for SQL Server* (version 17 is used as a fallback), add the
   server to `sql_server_allowlist`, and decide the sign-in method (Windows, Entra ID, or SQL login).
5. **Choose the workspace folder** (`SYNTHGEN_WORKSPACE`; default `~/SynthDataGen-workspace`). It holds projects, drafts
   and run history. It can live on a shared drive.
6. **Name the approvers** in `safety.yaml` so someone can adopt drafts and approve text pools.

**Each analyst (first run)**

1. Run `synthgen ui`. A browser tab opens at `http://127.0.0.1:8765/`. The app only answers your own machine.
2. **Projects > Import a schema:** give the project a name and upload your `.sql` script (an SSMS "Generate Scripts" file works).
3. Read the schema check, then work through Settings, Preview, and Run as described in [Quick start](#2-quick-start-in-the-web-app).

---

## 2. Quick start in the web app

Ten minutes from a `.sql` file to Excel output.

1. **Start the app.** In a terminal: `synthgen ui`. (From the Docker image, see [docker.md](../docker.md).)
2. **Create a project.** On **Projects**, fill in *Project name*, an optional *Description*, choose the DDL file, and
   click **Import and check**. You get a starter configuration and a plain-language report of what was understood.
3. **Open the project** and look at **Overview**. Anything under *Needs attention* is a part of the schema the tool
   skipped or guessed.
4. **Settings > Row counts:** set how many rows each table gets.
5. **Preview > Build preview.** Pick a small size (a *preset* such as `demo`) first. All six checks should show ✓.
6. **Browse** the sample rows. If something looks wrong, go back to **Settings** and change how that column is filled.
7. **Run > Create files**, tick **Excel workbook**, **Start**. When it finishes, download `dataset.xlsx` from the results.

Every change you make saves automatically as your own **draft**. Nothing shared changes until an approver adopts it
(see [Review changes](#review-changes-approvers)).

---

## 3. Key ideas

| Term | Meaning |
|---|---|
| **Project** | One scenario (billing, patents...): a schema, its settings, its rules, its run history. A folder in the workspace. |
| **Workspace** | The folder that holds all projects. Default `~/SynthDataGen-workspace`. |
| **Config** | `config.yaml`: the settings that say how to build the data. See [Config reference](#5-config-reference-configyaml). |
| **Draft** | Your private copy of a config. Settings changes in the app save here. Only you see it until it is adopted. |
| **Seed** | A number. The same seed with the same config always produces exactly the same data. |
| **Preset** | A named shortcut for a run, for example `demo` (about a tenth of the rows). |
| **Rule** | A condition every generated row must satisfy, for example "a matter cannot close before it opens". |
| **Distribution** | A named statistical shape (for example hours per entry) that generators can follow. |
| **Pool** | A set of AI-written text lines, reviewed and approved by a person, that a text column can draw from. |
| **Sample file** | A small fictional file (PDF, Word...) stored in a binary column. |
| **Locked settings** | Safety rules set by the owner in `safety.yaml` and `denylist.txt`. Nobody can change them from the app or a config. |
| **Leak check** | Every generated value is scanned against the blocked list and for real-looking identifiers. A match stops the run. |

**Fictional by design.** Names come from invented word lists, email addresses use reserved domains (`example.com`),
and phone numbers use the reserved `555-01xx` range. The only inputs are the DDL (structure, not data) and aggregate
figures you provide. Never type real client, matter or personnel data into a config, a rule, a pool seed, or a sample file.

---

## 4. Tour of the web app

The top bar has **Projects, Review, Samples, Safety, Help**. Inside a project the tabs are **Overview, Settings, Diagram, Documentation, Rules,
Text pools, Samples, Preview, Run, History, My changes**.

The right of the top bar shows who you are. Behind the Windows sign-in proxy it shows your preferred name when the
proxy provides one (hover to see your account name), otherwise your account name. The name is only for display:
drafts, approvals and run history are kept under your account name.

### Projects

![Projects page](images/01-projects.png)

Each card is a project. Below the list are three forms:

- **Import a schema:** start a new project from a `.sql` DDL file (up to 5 MB, any common encoding). Only table
  definitions are read: no data, and no database connection.
- **Start with no SQL:** an empty project; build its tables on the Settings tab, under *Schema*.
- **Import a project file:** create a new project from a `.zip` made by *Export this project*. See
  [Export and import](#export-and-import-a-project).

### Overview

![Project overview](images/02-overview.png)

What was read from the schema: tables, keys, and anything the parser skipped (for example database setup statements or
unsupported types). From here you can **edit the description** (shared with everyone on the project), **export** the
project, or **delete** it (it moves to a `.trash` folder, nothing is erased).

### Settings

Every change saves to your draft automatically. Nine sections:

**General** — the seed and the edge-case settings.

![Settings, General](images/03-settings-general.png)

**Schema** — add tables, and columns on existing tables, that the imported SQL lacks, or build a whole schema in a
project started blank. Set type, length, empty-or-not, default, key and links. The SQL file is unchanged; additions live
in your draft. **Download DDL** gives the script.

**Tables** — leave items out of the project: not generated, written, drawn or documented. Expand an entry to tick
columns; keys, unique or required columns, and columns a rule uses stay in. Kept settings return when you untick.

**Row counts** — how many rows each table gets. Leave a table blank to use the default.

![Settings, Row counts](images/04-settings-row-counts.png)

**Columns** — how each column is filled. Open a table, pick a generator for a column, then fill in its settings. Changing the
generator redraws the settings shown, and under the dropdown you see what the generator is for, an example, and a link to
its full entry. **Use this example** sets the column to the example in your draft (if the column already has settings of its own it
asks before replacing them; you can undo it from My changes). `(automatic)` means the tool chooses from the column type. See
[Generators](#generators) for what each one does.

![Settings, Columns](images/05-settings-columns.png)

**Distributions** — named shapes for numbers and dates (lognormal, normal, uniform). Use cleared aggregate figures only.

![Settings, Distributions](images/06-settings-distributions.png)

**Presets** — named run shortcuts: a seed, a row-count scale, exact counts, an edge-case rate.

![Settings, Presets](images/07-settings-presets.png)

**Relationships** — parent/child links the database does not state. Many real schemas have no `FOREIGN KEY` constraints, so a column such as `company_contact.company_id` is just a number to the generator. Pick the child table and column and the parent table and column (use *Add another column pair* for a link made of several columns), then *Add link*. From then on the parent table is generated first and every child row gets a real parent. Adding a link also sets each child column to the `foreign_key` generator with no empty values, replacing whatever it was set to (a message lists each column changed and what it held before); a table that points at itself keeps some empty values so its first rows have no parent. *Remove* on a link clears the setting of its child columns, so they are filled automatically again. The tab also lists the links the DDL already states. Declared links steer the generated data only: they are not added to the exported `schema.sqlserver.sql`, to SQLite tables, or to a database. The same links are also available in the Rules and Columns pickers. See [`schema.declared_fks`](#schema).

**Loading** — tables a database load leaves out (see [Skipping tables](#skipping-tables-and-emptying-tables-first)).

![Settings, Loading](images/08-settings-loading.png)

### Diagram

![Diagram tab](images/23-diagram.png)

The project's tables as an entity-relationship diagram, so you can see how they connect. The links come from the
schema's own keys and from the relationships in your settings, **including your unsaved changes**, so you can check a
link before you send it for review. A link the schema states is drawn as a solid line; a link you declared under
Settings > Relationships is dashed. The diagram uses table and column names only, never data.

- **Narrowing it down.** Pick one schema, or one table and the tables up to 1, 2 or 3 links away. A project with more
  than 30 tables opens on its first schema. Above 60 tables nothing is drawn until you filter it down, because the
  picture would be unreadable. *Key columns only* shows primary keys and linked columns; *All columns* shows every
  column. The zoom slider (10% to 400%) changes the size of the drawing, and Fit sizes the whole
  diagram to the panel. Drag the picture to move it; hold Ctrl and turn the wheel to zoom. Full screen
  fills the screen, and Esc goes back.
- **Reading the line ends.** The ends are worked out from the schema, not measured from data: the parent end is
  "exactly one" when the linking columns cannot be empty and "zero or one" when they can; the child end is "many",
  or "zero or one" when the linking columns are the child's whole key.
- **Taking it with you.** *Copy Mermaid text* and *Download .mmd* give the text, which you can paste into any
  Mermaid tool or a document. *Download SVG* and *Download PNG* give the picture. The same text and a list of the links
  are under *Text version*, which is also the version to use with a screen reader.
- **If the picture does not appear.** The drawing runs in a separate page (`/erd-view`) that has its own security
  policy. If a sign-in proxy keeps that page from loading, the tab says the viewer did not start and the text version
  still works; tell the tool owner.

*For whoever maintains the tool:* the drawing library (Mermaid, pinned to one version, MIT licence) is bundled in
`src/synthgen/ui/static/` and nothing is fetched from the internet. To upgrade it, replace `mermaid.min.js` and
`mermaid.LICENSE.txt`, run `python scripts/check_erd_render.py` (it opens the Diagram tab in headless Edge or Chrome
and fails if the relationship lines are not painted or a download is wrong), and then update the hash in
`tests/test_ui_static.py`. The viewer page is the only page that allows inline style attributes
(`style-src-attr`), because Mermaid colours its drawing that way; scripts stay limited to the tool's own files.

### Documentation

![Documentation tab](images/24-documentation.png)

Documents made from names, types, keys, the values the DDL allows, and the descriptions you write. No data is used.
Descriptions are saved to your own draft and follow the usual review steps. Use **fictional wording only**: text that
looks like a real identifier or matches the blocked-terms list is refused.

The top of the tab shows how much is documented: tables and columns described (with the share of columns), tables
reviewed, and the example queries in view. Describe the keys, links and coded columns first. An LLM writing SQL
guesses least when those are described, and the Suggestions panel names the ones still blank.

- **Data dictionary.** Open an entry to label and describe it in wide boxes. Each column shows its type, links and
  generator (never the listed values) and a one-line preview. Click a column, or **Edit**, for a dialog with **Label**
  and **Description** fields; **Previous** and **Next** move along. *CSV* and *Excel* give one row per column, with the
  values a DDL CHECK allows, and the Excel file opens already formatted with filters.
- **Mark reviewed.** Each table has a **Mark reviewed** button: use it once a person has checked the table's label,
  description and columns. The mark is saved to your draft and counts only once it is **adopted** into the shared
  settings; until then the table shows *marked reviewed, not yet adopted*. Reviewed tables are shown as reviewed in the
  LLM pack and the ontology, and everything else as a draft. If a reviewed table's structure changes after an export
  for MCP, the Suggestions panel says so: check it again, then keep or clear the mark.
- **Data model document.** Columns, links with their inferred cardinality, and the diagram, as *Markdown*, a *Web page*
  (one file with the drawn diagram) or a *PDF* (opens the print window: choose "Save as PDF").
- **Draft ontology.** A Turtle (OWL) file made by fixed rules: classes, properties, a flag on a join-only entry, a
  sub-kind hint, and each CHECK's allowed values as a SKOS concept scheme. **Every inferred item is marked as a draft**
  for a person to review.
- **Suggest names and definitions (AI)** and **Suggest column descriptions (AI).** Shown only when the owner has allowed
  the `ontology_labels` task. The first asks for a label and a short definition of up to five tables that lack one. The
  second, on each table, asks for short descriptions of up to ten of its columns that have none. The assistant sees table
  and column names and the descriptions written here. It never sees data, allowed values or example queries. Each
  suggestion is a before/after card you apply to your own draft, or dismiss. The assistant never marks a table reviewed
  and never pins an ID.
- **For an LLM.** *Prompt text* and *JSON* describe the schema for a model that writes SQL: table definitions with keys,
  links, allowed values and descriptions, rough row counts, join paths, a glossary, the example queries and the
  dialect. The tab shows the approximate token count. Descriptions are marked as data, not instructions. Tick *also say
  how each column is generated* only when the model will query this synthetic data. Once pasted into another tool,
  the text is outside this tool's controls.
- **Example queries.** Question-and-SQL pairs that show a model how this schema is queried, kept in the project's
  `queries/` folder and shared with everyone who opens the project. **Add an example query** opens a dialog: a name, the
  question, the dialect (T-SQL or SQLite), one read-only query, and an optional note. **Check** tests it without saving.
  **Save** needs the box confirming the pair is fictional. A pair is saved only if it is one `SELECT` (or `WITH`) query
  that parses and names only tables in the schema. **Edit** changes a pair. If someone else changed it after you opened
  it, nothing is saved and you are asked to open it again. **Delete** asks first and keeps the old file in
  `queries/.removed`. A pair goes in the pack and the export only when every table it reads is in view. Pair text is never
  sent to the AI assistant, and `queries-audit.log` records names and sizes only.
- **Download for MCP.** One `<source ID>.sdgdocs.zip` with every document above, the example queries in view, the JSON
  Schemas and a `manifest.json` listing each file with its hash. It is for an MCP server or another tool, and it is the
  same file as `synthgen docs --zip`. The file is refused if an example query is not valid or anything matches the leak
  check. The **source ID** (project Overview, *Source ID for documentation exports*) is the name tools keep the export
  under. Set it before the first export: a tool sees a new ID as a new source, and the app warns if you change it after
  one. What the file holds, and how a tool should check it, is in
  [the export contract](../export-contract.md). A `.sdgdocs.zip` is not a project file and cannot be imported as one.

Maintainers: run `python scripts/check_docs_render.py` (headless Edge or Chrome) after changing the security headers or
the print page.

### Rules tab

![Rules](images/09-rules.png)

A rule is a T-SQL-style condition every row must meet. Build one, **test it** against a sample before saving. Rules can
also read a parent row (for example "a matter opens after its client"). See [Rules](#rules) in the config reference.

### Text pools

![Text pools](images/13-pools.png)

Free-text columns can draw from **approved pools** of AI-written lines. The AI is used only to *build* a pool, once,
from fabricated seed text; generating data never calls an AI. You:

1. **Build** a pool with an approved service (Claude API, Azure OpenAI, or a local Llama via Ollama). Start with about 5
   items. The service's key is read from your environment, never typed here. The **Model** field is a drop-down:
   for the Claude API it is the list of models your key can use (asked from the Claude API when you open the form;
   only the key is sent, no text), for Ollama the allowed models installed on your machine, and for Azure OpenAI the
   deployment names the owner lists in the locked settings. Choose **Other…** to type a model that is not listed.
   If a list cannot be fetched (no key, no network) the field is a text box with a one-line reason. *Refresh list*
   asks again; a successful list is reused for ten minutes. Inside Docker, start the container with
   `-e ANTHROPIC_API_KEY` so the app can see your key.
2. **Read** the samples. You must page through at least 20 items (all of them for a small pool) and tick *I read these
   samples and found nothing real*.
3. **Approve** it. An approver is the person named in the locked settings. Until approved, a column using the pool will
   not validate.

Pools built or approved elsewhere come in as **Imported, needs approval here**.

### Samples

![Samples](images/14-samples.png)

Fictional files for **binary (VARBINARY) columns**. The built-in set covers PDF, Word, Excel, text, CSV, RTF, email and
images. The project tab lists everything this project can use (built-in, shared library, and the project's own files) with
**tags**. Anyone on the project can add a file for this project only; adding to the shared library is for approvers.
Every file is checked for its real type, size and text (blocked-list scan) and must be ticked as fictional.

Use the `sample_file` generator on a binary column, choose file **types** or **tags**, and set **follow** to a file-name
column so a `.pdf` name always holds PDF bytes.

### Preview

![Preview](images/10-preview.png)

A preview builds the data **in memory** and runs the six checks:

| Check | What it tests |
|---|---|
| **integrity** | Keys, foreign keys, uniqueness, NOT NULL, lengths, and column types hold. |
| **rules** | Every [rule](#rules) is satisfied. |
| **cross-table** | Rules that span tables, and aggregates, hold on the finished data. |
| **distribution** | Generated values match the shapes and NULL shares you configured (warnings, not errors). |
| **leak** | No generated value matches the blocked list or a real-looking identifier. |
| **pools** | Every pool used still matches its approval. |

Under the results: a **table** tab for each table, then **Samples** (first rows and a random sample; *Show a different
sample* re-samples), **Browse all rows** (sort and search every row), and **Settings vs. result** (how closely the data
matches what you configured). **Download as Excel** or **CSV** takes the preview with you.

### Run

![Run, SQL Server](images/11-run-sql-server.png)

Run starts the same command a terminal would and streams its output. Choose **what to do**:

| Choice | Result |
|---|---|
| **Check only** | Generates in memory and validates. Nothing is written. |
| **Create files** | CSV (one file per table), an Excel workbook, JSON, or a SQL INSERT script. Always plus the schema files and a `manifest.json`. |
| **Load into a local SQLite file** | A `dev.db` you can open in any SQLite tool. |
| **Load into a sandbox SQL Server** | Into a server on the locked allowed list, after you sign in. |

**Size** picks a preset (or full size). **Include my unsaved draft** runs with your draft instead of the shared settings.

When you load into a SQL Server and the owner has turned the database list on, an **Existing databases** drop-down shows the
databases on that server whose names start with the owner's prefix (it needs the **SQL login** sign-in). Pick one to fill in
the Database box. You can always type a name instead. A name outside the prefix is refused. The app never creates a database:
ask the owner to create one.

![Run finished](images/12-run-finished.png)

When a run finishes, its files are listed under **Results** with download links (and kept under **History**). If a run
fails, the output below the red banner says why.

#### SQL Server options

| Option | Meaning |
|---|---|
| **Server / Database** | Only servers on the allowed list are offered. |
| **Sign-in** | Browser sign-in (default), device code, service principal, managed identity, and, if the owner allows them, **Windows sign-in** and **SQL login**. In Docker only device code and SQL login work. |
| **Replace tables this tool created earlier** | Drops and recreates tables this tool made (it never drops anything it did not create). |
| **The tables already exist; load rows only** | Load into existing tables. They must be empty unless you also choose *Empty first*. |
| **Empty these tables first** | Deletes the rows of the tables about to be filled, then loads, in one transaction. Off unless the owner allows it. |
| **Tables to skip** | Leaves tables out of this load entirely. |

#### Skipping tables, and emptying tables first

- **Skip:** a ticked table is not created, not emptied, not loaded. Skipping a table also skips the tables that point to
  it (their rows would refer to parents that never get loaded). Tables skipped in **Settings > Loading** show as ticked
  and fixed.
- **Empty first** is deliberately hard to turn on:
  1. The owner enables `allow_empty_tables: true` in the locked settings.
  2. Tick *The tables already exist*, then *Empty these tables first*.
  3. Click **Show the plan** to see which tables and how many rows would be deleted, then **type the database name** to
     enable **Start**.
  - Only tables the load fills are touched, children first. `__EFMigrationsHistory` and anything in `protected_tables` are
    never emptied, and the load stops if a table outside the data set holds rows that point at a table being emptied.
  - Deleting fires any delete triggers and cascades the database has; the tool does not look inside them. Use it on a
    development database only.

### History

Past runs with their full output, files, and download links.

### My changes

![My changes](images/16-my-changes.png)

Your private draft: what differs from the shared settings, whether the draft still starts from the current shared
version, **discard** it, or **export for review**.

### Review changes (approvers)

![Review changes](images/17-review.png)

An **approver** (named in `safety.yaml`) opens a draft, reads the difference, checks it passes validation, and **adopts**
it into the shared settings by typing the project name. The previous version is kept as a backup, and the adoption is
logged with who adopted whose draft. If the shared settings changed since the draft began, an extra tick is needed.
Everyone else can see drafts waiting and who the approvers are. The user name is the operating-system name, so this is a
guardrail and an audit record, not a login. (In a shared copy hosted behind a firm sign-in, the name is taken from the sign-in
instead, as the part of your address before the `@`.)

### Safety page

![Safety](images/15-safety.png)

A read-only view of the [locked settings](#7-locked-safety-settings) in force: how many blocked entries (never the terms),
which SQL Servers may be loaded, which sign-in methods are allowed, whether emptying is allowed, and which AI providers
may build pools. Use it to check an installation is set up the way you expect.

### Export and import a project

![Export panel](images/18-export.png)

**Export this project** (Overview tab) downloads one `.zip` holding the project's *definition*: the schema, the shared
config and its pack files, its lists, its example queries, the project's own sample files, and its **approved** text
pools with their seed files. It never holds drafts, run output, backups, the adoption log, or denylist files. Exporting
twice gives identical files.

**Import a project file** (Projects page) always creates a **new** project; it never overwrites one. The whole file is
checked first (names and sizes inside the zip, every checksum, the schema, every setting, sample files, and the leak
check on all text), and if anything is wrong nothing is created. Imported **pools arrive unapproved** and must be
approved again where they land. The project keeps the **source ID** from the file unless you give another in the form;
an ID another project here already uses is refused, and you are asked for a new one. Command line:
[`workspace export-project` / `import-project`](#workspace).

### Help

![Help](images/19-help.png)

Short answers to common questions, and a glossary on hover (the **?** icons). It also links to the **Generator reference**, a page
that lists every generator with what it is for, its settings and an example, filterable by column type and by text. The same
entries are in this guide (under [Generators](#generators)), so the search finds them.

### Getting help in the app

Three kinds of help, from simplest to most capable. The first two always work and use no AI.

**Search the guide.** The box at the top of every page, and the box on the Help page, search this guide. Press Enter.
Each result shows where it sits in the guide, marks your words, and offers **Open** (the screen it describes, when a
project is open) and **Read the section** (the text, right there). Searching works the same way every time and never
leaves your computer.

**Suggestions.** The Overview tab starts with a **Suggestions** panel worked out from your project by fixed rules: settings
that have problems, columns with no way to be filled, a text pool that is missing or not approved, columns that look like
links to another table (with a button to the Relationships section), a draft you have not shared, and a preview you have not
built yet. Each suggestion has an **Open** button for the screen that fixes it.

![Suggestions on the Overview tab](images/20-suggestions.png)

**Ask (the AI assistant).** On in the settings shipped with the 1.0.0 image; the owner can turn it off in the locked settings (`assistant_enabled`), and with no setting at all it is off. When it is on, an
**Ask** button appears at the top right of a project page and opens a side panel where you ask in plain words, such as "how do
I skip a table when loading?". It stays open while you change tabs, so you can follow an answer, and **the conversation is kept** (see *What is kept* below):
**Close** (or Esc) only hides the panel, and **Clear** deletes the conversation.

- **Answers come from this guide.** They cite the sections they used (the *Guide ·* chips) and say "That is not covered in the
  guide" when it is not, rather than guessing. An **Open** button takes you to the screen an answer describes.
- **It can suggest from your schema and settings.** Ask things like "Can you suggest relationships based on the schema?" or
  "what should I do next?". It starts from what the tool's own rules found (columns that look like links to another table,
  with the reason, and the other items in the Suggestions panel), says each link is a guess for you to confirm, and offers to
  propose the change.
- **It can propose a change** (when the owner allows `propose_edit`). Ask for one, for example "make IsLeadInvestor a Yes or No
  choice". It shows the change as before and after and says whether your settings still pass the check. **Nothing is saved
  until you click Apply to my draft**, which makes the same edit the Settings screen would, in your own draft. **Dismiss**
  discards it. It never proposes changes to the locked safety settings, packs or the DDL.
- **It can explain a failure** (when the owner allows `explain_failure`). On a failed run, **Explain this failure** sends the
  end of the run's output and gets a plain explanation and, where it fits, a proposed change.
- **It cannot** run, load, approve, adopt or delete anything, or change anything by itself.

![The assistant panel](images/21-assistant-chat.png)

![Explaining a failed run, with a proposed change](images/22-assistant-explain.png)

**What is sent, and what is not.** To answer, the page sends the Claude API your question and the conversation, the guide
sections that match, the **names** of your tables and columns, your settings (without the locked safety part and packs), and
the tool's own findings about the project (such as candidate links), the settings check's messages (and, for *Explain this
failure*, the end of that run's output). File paths, server names, IP
addresses, e-mail addresses and your user name are replaced with placeholders such as `<path>` and `<server>` first. It is
**never** sent generated rows, preview rows, sample-file contents, text pool items or credentials. A message or project text
containing a term from the locked denylist is refused, not sent. **Do not paste real client, matter or personnel data into the
panel.**

**What is kept.** The conversation is kept in **this browser, on this computer** (its `localStorage`), for you and that
project, so it is still there after you close the panel, change page or reload. Only the 40 most recent messages are kept,
for seven days. **Clear** deletes it. It is not stored on the server, and another person or browser does not see it. Because
anything you type stays in the browser until you clear it, do not paste real client data. The workspace keeps one line per call
in `assist.log` (time, user, project, model, kind of request, token counts), never any text, and it is also how the owner's
per-person daily limit is counted. Other locked limits: the number of messages in one conversation, and how many recent
messages are sent with each question.

**Needs.** `ANTHROPIC_API_KEY` set where the app runs (in Docker, start the container with `-e ANTHROPIC_API_KEY`), and the owner's
locked settings: `assistant_enabled: true` and an `assistant_model`. See [`safety.yaml`](#safetyyaml).

---

## 5. Config reference (`config.yaml`)

A config is a YAML file next to the DDL in the project folder. The app edits it for you, but you can edit it by hand.
It is validated against a published schema, so an editor that supports `# yaml-language-server: $schema=...` (such as
VS Code) shows errors and offers completion. Refresh the schema with `synthgen config-schema --write`.

Here is a small, complete example (the shipped `Example-Legal` project is larger):

```yaml
# yaml-language-server: $schema=../../schema/config.schema.json
version: 1
seed: 20261112

schema:
  ddl: schema.sql

default_volume: 100
volumes:
  clients: 200
  matters: 600

distributions:
  matters_per_client: {type: lognormal, median: 2, p90: 9}

tables:
  clients:
    columns:
      client_number: {generator: pattern, pattern: "C-{n:06d}"}
      name:          {generator: company_name}
      status:        {generator: choice, values: {active: 0.7, inactive: 0.2, archived: 0.1}}
      opened_on:     {generator: date_range, start: "2005-01-01", end: "2024-12-31"}
  matters:
    columns:
      client_id:     {generator: foreign_key, distribution: matters_per_client}

rules:
  - name: matter_closed_after_opened
    table: matters
    expression: closed_on IS NULL OR closed_on >= opened_on

edge_cases:
  rate: 0.01
  kinds: [null_value, long_string, unicode]

presets:
  demo: {description: A small set for demos, volume_scale: 0.1}
```

Quote anything YAML might misread: dates (`"2005-01-01"`) and patterns containing `{`. A config lists only what you want
to change; every other column gets a sensible default (see [Defaults](#defaults-for-columns-you-do-not-mention)).

### Top-level settings

| Setting | Required | Purpose and use |
|---|---|---|
| `version` | yes | The config format version. Always `1` for now. A different value is refused. |
| `seed` | yes | An integer. **Same seed + same config = the same dataset, byte for byte.** Change it for different but equally valid data. A preset can override it. |
| `schema` | yes | Where the database structure comes from. See [`schema`](#schema). |
| `default_volume` | no | Rows for any table not listed in `volumes`. Whole number, 0 or more. |
| `exclude_tables` | no | Names (`Name` or `schema.Name`) to leave out of the project, together with whatever points to them. Also under **Settings > Tables**. |
| `volumes` | yes | Rows to create per table (table name → count). Every table in the DDL needs a count here or via `default_volume`. `0` leaves a table empty. Child tables reuse parent rows, so very different counts between linked tables are fine. |
| `load` | no | Settings for database loads. See [`load`](#load). |
| `packs` | no | Domain pack files with your project's own fictional vocabulary, text templates and identifier formats. See [Packs](#packs). |
| `presets` | no | Named run shortcuts. See [`presets`](#presets). |
| `tables` | no | How individual columns are filled. See [`tables`](#tables). |
| `distributions` | no | Named statistical shapes that generators can reference. See [`distributions`](#distributions). |
| `rules` | no | Row-level business rules every generated row must satisfy. See [Rules](#rules). |
| `edge_cases` | no | Deliberately awkward values injected into a share of rows. See [`edge_cases`](#edge_cases). |
| `safety` | no | **Additive only.** Extra blocked-term files. See [`safety`](#safety). |

### `schema`

| Setting | Purpose and use |
|---|---|
| `schema.ddl` | **Required.** The T-SQL DDL file, a path relative to the config. In a project it is `schema.sql`. SSMS "Generate Scripts" output is accepted in any common encoding; statements the tool does not need (database setup, users, views, procedures) are skipped with a note. |
| `schema.break_fks` | Optional list of foreign-key *names*. Use it to break a **cycle** between tables (A references B and B references A): pick a key whose columns allow NULL and list its name; that key is filled in a second pass. The validator names the keys involved when it finds a cycle. The key must have a name in the DDL (`CONSTRAINT fk_x FOREIGN KEY ...`). |
| `schema.added` | Tables and columns added on top of the DDL (`tables`, and `columns` for existing tables), or the only tables of a blank project. Set under **Settings > Schema**. |
| `schema.declared_fks` | Optional list of parent/child links the DDL does not state. Use it when the DDL has no `FOREIGN KEY` constraints (the relationship exists only in the application). Each entry has `table` (the child), `columns` (the child's columns), `references: {table, columns}` (the parent and its columns, in the same order) and an optional `name` (needed only to use the link in `break_fks`, `via` or `aggregate`; one is generated when absent). A declared link behaves like a DDL key during generation: the parent is generated first and each child row picks an existing parent, so `foreign_key` options such as `distribution` and `match` work on it. It is **not** written to any `CREATE TABLE`, the exported `schema.sqlserver.sql` or a database, and a database load does not treat it as a constraint. Checked when the config loads: an unknown table or column, different column counts, a name already in use, or a cycle is an error; different column types, a parent column that is not a primary or unique key, or a link the DDL already states is a warning. A self-referencing link needs nullable columns (it is filled in a second pass). Also settable under **Settings > Relationships**. Example: `declared_fks: [{table: company_contact, columns: [company_id], references: {table: company, columns: [company_id]}}]`. |

### `load`

| Setting | Purpose and use |
|---|---|
| `load.skip_tables` | Tables a database load leaves out entirely: not created, not emptied, not loaded. Use `Name` or `schema.Name`. A table that other loaded tables point to can only be skipped together with those tables; an unknown name or that rule being broken is a config error. Also settable under **Settings > Loading**, per run on the Run tab, or with `--skip-table` on the command line (the lists combine). Skipping affects only what is loaded, not what is generated or validated. |

### `tables`

```yaml
tables:
  <table name>:
    columns:
      <column name>: {generator: <name>, <settings>...}
```

A table entry may also hold `exclude_columns: [<column>, ...]`: columns to leave out of the project (not generated,
written, drawn or documented). Only columns the database can fill itself are allowed: not a key, not required without
a default, not unique, and not used by a rule, a CHECK constraint or another column's setting. Settings kept for a
left-out column are ignored. Also settable under **Settings > Tables**.

Each column entry **must** have `generator` and may have the settings that generator accepts, plus two settings common to
all generators:

| Common setting | Purpose and use |
|---|---|
| `null_rate` | A number from 0 to 1: the share of rows set to NULL. Only meaningful for nullable columns. Default 0. |
| `via` | Parent rows this generator can read: *alias → name of a foreign key on this table*. Used by `match` and parent-relative dates. |

The generator must suit the column type (for example `int_range` fills integer columns, `date_range` date columns). The
validator tells you when they do not match. Column types fall into these groups: `integer`, `decimal`, `float`, `text`,
`date`, `datetime`, `bool`, `guid`, `binary`.

#### Defaults for columns you do not mention

Foreign keys pick an existing parent row; an integer primary key counts up; a column with a `CHECK (col IN (...))` list
picks from that list; anything else gets a type-appropriate placeholder you will probably want to replace. The starter
config the app writes guesses a generator from each column's name and type, and marks every guess with a comment.

#### Fixed rows for lookup tables (`rows`)

A lookup table (statuses, keyword lists, template names) needs exact values, not random ones. Give the table a `rows` list:

```yaml
tables:
  statuses:
    rows:
      - {code: NEW,    label: New,    is_open: true}
      - {code: ACTIVE, label: Active, since: "2021-06-30", is_open: true}
      - {code: CLOSED, label: Closed, is_open: false}
```

- The table gets exactly these rows, in this order. The row count is the length of the list, so the table needs no entry
  under `volumes` (if you give one it must match).
- Columns you leave out are filled as usual (a key counts up, for example). A column left out of one row but named in
  another is NULL for that row, so it must be nullable.
- A fixed table ignores `volume_scale` and presets, so a small `demo` run keeps every row. Edge-case injection leaves it
  alone too.
- Do not set a column in both `rows` and `columns`. Foreign-key columns cannot be set in `rows`.
- Dates are written `"YYYY-MM-DD"` (in quotes). The values are authored text in your config, so keep them fictional or
  generic, like everything else in a config.
- For a single column, the [`listed`](#listed) generator does the same job.

#### Generators

<!-- generators:start (written by scripts/build_generator_reference.py from the code; do not edit by hand) -->

There are 29 generators. Every generator also accepts `null_rate` (Share of rows set to NULL. Only for nullable columns); `via` (Parent rows this generator can read: alias -> name of a foreign key on this table (used by `match` and parent-relative dates)). In Settings > Columns each one shows when to use it and an example you can apply with **Use this example**; the same text is on the **Generator reference** page (Help).

| Generator | Fills | What it does |
|---|---|---|
| [`sequence`](#sequence) | integer | Increasing integers: start, start+step, ... |
| [`constant`](#constant) | any | The same value in every row. |
| [`int_range`](#int_range) | integer | Random integer between min and max (inclusive). |
| [`decimal_range`](#decimal_range) | decimal, float | Random decimal between min and max. |
| [`date_range`](#date_range) | date, datetime | Random date between start and end (YYYY-MM-DD). |
| [`date_offset`](#date_offset) | date, datetime | A date some days after (or before) another date: a column of this table, or a parent's column through a `via` alias. |
| [`aggregate`](#aggregate) | decimal, float, integer | A value computed from this row's child rows once they exist, e.g. an invoice total equal to the sum of its lines. |
| [`choice`](#choice) | decimal, integer, text | Pick from a list of values, or from a map of value to weight. |
| [`listed`](#listed) | bool, date, datetime, decimal, float, guid, integer, text | Fixed values: row 1 gets the first value, row 2 the second, and so on. |
| [`boolean`](#boolean) | bool, integer | True/false (1/0) with a given probability of true. |
| [`pattern`](#pattern) | text | Identifier from a format (`pattern`) or a pack's named format (`ref`); {n} or {n:06d} is a row counter. |
| [`foreign_key`](#foreign_key) | any | Pick an existing parent row (default for FK columns). |
| [`uuid`](#uuid) | guid, text | Random-looking GUID (deterministic for a given seed). |
| [`filename`](#filename) | text | Fictional file name with an extension, e.g. Corvan-Biologics_Agreement_000012.pdf (every name is different). |
| [`sample_file`](#sample_file) | binary | Bytes of a fictional sample file (PDF, Word, Excel, image...) for a binary column. With `follow`, the type matches the file name in another column of the same row. |
| [`person_name`](#person_name) | text | Fictional person name. |
| [`gender`](#gender) | text | Male or Female (labels settable). A given_name column can follow it, so a row's name matches its gender. |
| [`given_name`](#given_name) | text | One fictional given name, for a first-name or middle-name column. |
| [`last_name`](#last_name) | text | One fictional surname. |
| [`company_name`](#company_name) | text | Fictional organization name. |
| [`email`](#email) | text | Email address in a reserved domain, optionally built from the row's first and last name columns. |
| [`phone`](#phone) | text | Phone number in the reserved 555-01xx range. |
| [`matter_title`](#matter_title) | text | Fictional matter title. |
| [`billing_code`](#billing_code) | text | Task/activity billing code. |
| [`city_name`](#city_name) | text | Fictional city name. |
| [`country_code`](#country_code) | text | Two-letter country code. |
| [`office_name`](#office_name) | text | Fictional office name, e.g. '<city> Office'. |
| [`practice_area`](#practice_area) | text | Practice area name (a fixed list; use with UNIQUE columns only up to the list size). |
| [`text`](#text) | text | Free text from a template or an AI text pool. |

##### `sequence`

Fills: **integer**. Increasing integers: start, start+step, ...

**Use it for:** Numbers that count up from a start (1, 2, 3, ...), such as an ID you want to be in order.

**Settings:**

- `start` (default 1): The first number.
- `step` (default 1): How much each row adds to the one before.

**Example:**

```yaml
generator: sequence
start: 1000
step: 1
```

##### `constant`

Fills: **any**. The same value in every row.

**Use it for:** A column that is the same in every row, such as a status or a currency code.

**Settings:**

- `value` (required): The constant value.

**Example:**

```yaml
generator: constant
value: USD
```

##### `int_range`

Fills: **integer**. Random integer between min and max (inclusive).

**Use it for:** Whole numbers that vary between limits: quantities, counts, scores, ages.

**Settings:**

- `min` (required): Lowest value.
- `max` (required): Highest value (included).
- `distribution`: Name of an entry under `distributions`.

**Example:**

```yaml
generator: int_range
min: 1
max: 100
```

##### `decimal_range`

Fills: **decimal, float**. Random decimal between min and max.

**Use it for:** Amounts, rates and measurements between limits. `scale` sets the decimal places.

**Settings:**

- `min` (required): Lowest value.
- `max` (required): Highest value.
- `scale` (default 2): Digits after the decimal point.
- `distribution`: Name of an entry under `distributions`.

**Example:**

```yaml
generator: decimal_range
min: 50
max: 900
scale: 2
```

##### `date_range`

Fills: **date, datetime**. Random date between start and end (YYYY-MM-DD).

**Use it for:** Dates that are not tied to another date: opened, created, signed or received dates.

**Settings:**

- `start` (required): The earliest date (YYYY-MM-DD).
- `end` (required): The latest date (YYYY-MM-DD).

**Example:**

```yaml
generator: date_range
start: '2020-01-01'
end: '2025-12-31'
```

##### `date_offset`

Fills: **date, datetime**. A date some days after (or before) another date: a column of this table, or a parent's column through a `via` alias.

**Use it for:** A date that must follow (or precede) another: a closing date after an opening date, or a date that must not come before its parent's.

**Settings:**

- `from` (required): Source date: a column name, or alias.column.
- `min_days` (default 0): Fewest days after the source date (negative for before).
- `max_days` (default 365): Most days after the source date.
- `not_after`: Latest allowed date (e.g. today).
- `distribution`: Name of an entry under `distributions`.

**Needs:** The date it is measured from: another date column of this table, or `alias.column` of a parent through `via`.

**Example:**

```yaml
generator: date_offset
from: opened_on
min_days: 30
max_days: 900
```

##### `aggregate`

Fills: **decimal, float, integer**. A value computed from this row's child rows once they exist, e.g. an invoice total equal to the sum of its lines.

**Use it for:** A total, count, smallest, largest or average worked out from a row's child rows, such as an invoice total equal to the sum of its lines.

**Settings:**

- `function` (required; one of `sum`, `count`, `min`, `max`, `avg`): How to combine the child rows.
- `table` (required): The child table.
- `fk` (required): Name of the foreign key on the child table that points at this table.
- `expression`: What to aggregate, over the child's columns (e.g. hours * rate). Not needed for count.
- `empty` (default zero; one of `zero`, `null_value`): Value for a row with no children.

**Needs:** A child table with a named foreign key that points at this table.

**Example:**

```yaml
generator: aggregate
function: sum
table: invoice_lines
fk: fk_lines_invoice
expression: amount
```

##### `choice`

Fills: **decimal, integer, text**. Pick from a list of values, or from a map of value to weight.

**Use it for:** A column with a short list of allowed values: statuses, categories, types, Yes/No. Give a list for equal odds, or a map of value to weight.

**Settings:**

- `values`: A list of values (equal odds) or a map of value to positive weight. Give this or `values_file`.
- `values_file`: A text file in the project's lists folder, one value per line (a trailing number after a tab or comma is a weight). For a text column. Give this or `values`.

**Example:**

```yaml
generator: choice
values: [Open, Pending, Closed]
```

##### `listed`

Fills: **bool, date, datetime, decimal, float, guid, integer, text**. Fixed values: row 1 gets the first value, row 2 the second, and so on.

**Use it for:** Exact values in a fixed order, one per row, for a column of a lookup table: the allowed statuses, a list of categories, template names. The table must have no more rows than there are values. To fix whole rows at once, use `rows` on the table instead.

**Settings:**

- `values` (required): The values, one per row, in order. The table needs no more rows than there are values. Dates are written YYYY-MM-DD.

**Example:**

```yaml
generator: listed
values: [Open, Pending, Closed, On hold, Archived]
```

##### `boolean`

Fills: **bool, integer**. True/false (1/0) with a given probability of true.

**Use it for:** A true/false (1/0) flag, with the chance of true you choose.

**Settings:**

- `true_probability` (default 0.5): The chance of true, from 0 to 1.

**Example:**

```yaml
generator: boolean
true_probability: 0.2
```

##### `pattern`

Fills: **text**. Identifier from a format (`pattern`) or a pack's named format (`ref`); {n} or {n:06d} is a row counter.

**Use it for:** Identifiers that follow a format: client numbers, matter numbers, reference codes. `{n}` or `{n:06d}` is a row counter.

**Settings:**

- `pattern`
- `ref`: Name of an identifier pattern defined by a pack.

**Example:**

```yaml
generator: pattern
pattern: C-{n:06d}
```

##### `foreign_key`

Fills: **any**. Pick an existing parent row (default for FK columns).

**Use it for:** A column that points at a row of another table (the default for foreign-key columns). `distribution` makes some parents get many children and others few; `match` limits which parents can be chosen.

**Settings:**

- `distribution`: Name of an entry under `distributions`.
- `match`: Only pick parents satisfying this condition. The candidate parent is `candidate`; other parents come from `via` aliases; bare names are this table's columns.

**Needs:** A foreign key on this column (in the DDL, or declared under Settings > Relationships), and a distribution of that name under Settings > Distributions if you use one.

**Example:**

```yaml
generator: foreign_key
distribution: matters_per_client
```

##### `uuid`

Fills: **guid, text**. Random-looking GUID (deterministic for a given seed).

**Use it for:** A GUID or unique identifier column. The same seed always gives the same values.

**Settings:**

- None.

**Example:**

```yaml
generator: uuid
```

##### `filename`

Fills: **text**. Fictional file name with an extension, e.g. Corvan-Biologics_Agreement_000012.pdf (every name is different).

**Use it for:** File names with an extension, for a document or attachment table. Every name is different.

**Settings:**

- `extension`: Use this one file type for every name, e.g. pdf (no dot).
- `extensions`: Several file types, picked at random, without the dot. Default: pdf, docx, xlsx, txt.

**Example:**

```yaml
generator: filename
extensions: [pdf, docx]
```

##### `sample_file`

Fills: **binary**. Bytes of a fictional sample file (PDF, Word, Excel, image...) for a binary column. With `follow`, the type matches the file name in another column of the same row.

**Use it for:** The bytes of a fictional file (PDF, Word, Excel, image, ...) for a binary column. With `follow`, the file type matches the file name in another column of the same row.

**Settings:**

- `types`: File types to use, picked at random (for example ["pdf", "xlsx"]). Default: every sample.
- `samples`: Use these named samples instead of choosing by type.
- `tags`: Use only samples that have at least one of these tags (for example ["memo"], or ["project"] for this project's own files). Tags are set when a sample is added; built-in, shared and project also work as tags.
- `follow`: A text column of the same table holding a file name. Each row gets a sample of the type its extension names, so a .pdf name always gets PDF bytes.

**Needs:** A text column holding the file name (when you use `follow`), and sample files: the built-in ones, or your own on the Samples tab.

**Example:**

```yaml
generator: sample_file
follow: file_name
types: [pdf, docx]
```

##### `person_name`

Fills: **text**. Fictional person name.

**Use it for:** A person's name. The names are invented.

**Settings:**

- None.

**Example:**

```yaml
generator: person_name
```

##### `gender`

Fills: **text**. Male or Female (labels settable). A given_name column can follow it, so a row's name matches its gender.

**Use it for:** A gender column holding Male or Female (rename them with `male` and `female`, for example M and F; `male_share` sets the mix). Point a `given_name` column at it so each row's name matches. Names do not determine gender; this only keeps the fictional rows consistent. The `edge_cases` setting can still overwrite a value, so a row may rarely not match.

**Settings:**

- `male` (default Male): Label for male rows, for example M.
- `female` (default Female): Label for female rows, for example F.
- `male_share` (default 0.5): Share of rows that are male (0 to 1).

**Example:**

```yaml
generator: gender
male_share: 0.5
```

##### `given_name`

Fills: **text**. One fictional given name, for a first-name or middle-name column.

**Use it for:** A first or middle name in its own column. Use `initial: true` for a middle-initial column (one capital letter), and `null_rate` if the column can be empty. Add `gender: <column>` (a column that uses the `gender` generator) to match each name to that row's gender.

**Settings:**

- `gender`: A column of this table that uses the `gender` generator. The name then matches that column's value in the same row.
- `initial` (default false): Return only the first letter, as one capital letter (for a middle-initial column).

**Example:**

```yaml
generator: given_name
```

##### `last_name`

Fills: **text**. One fictional surname.

**Use it for:** A surname in its own column. The names are invented.

**Settings:**

- None.

**Example:**

```yaml
generator: last_name
```

##### `company_name`

Fills: **text**. Fictional organization name.

**Use it for:** An organization's name. The names are invented.

**Settings:**

- None.

**Example:**

```yaml
generator: company_name
```

##### `email`

Fills: **text**. Email address in a reserved domain, optionally built from the row's first and last name columns.

**Use it for:** An email address in a reserved domain, so it can never reach a real person. Add `first_name` and `last_name` (columns of the same table) to build it from the row's own names: `first_chars` and `last_chars` keep only the first N characters (jdoe), `format` sets the order and separator, and a repeated address gets 2, 3 and so on. The `edge_cases` setting can still overwrite a value, so a row may rarely not match.

**Settings:**

- `domain` (default example.com): The domain after the @. Keep it a reserved one.
- `first_name`: A text column of this table holding the first name. Give this and `last_name` to build the address from the row's own names.
- `last_name`: A text column of this table holding the last name. Give this and `first_name` together.
- `first_chars`: Use only the first N characters of the first name (1 gives j). Default: all of it.
- `last_chars`: Use only the first N characters of the last name. Default: all of it.
- `format` (default first.last; one of `first.last`, `first_last`, `first-last`, `firstlast`, `last.first`, `last_first`, `lastfirst`): The order and separator of the two name parts.

**Example:**

```yaml
generator: email
domain: example.com
```

##### `phone`

Fills: **text**. Phone number in the reserved 555-01xx range.

**Use it for:** A phone number in the reserved 555-01xx range, so it can never ring a real phone.

**Settings:**

- None.

**Example:**

```yaml
generator: phone
```

##### `matter_title`

Fills: **text**. Fictional matter title.

**Use it for:** The title of a legal matter. The titles are invented.

**Settings:**

- None.

**Example:**

```yaml
generator: matter_title
```

##### `billing_code`

Fills: **text**. Task/activity billing code.

**Use it for:** A task or activity billing code, as on a time entry.

**Settings:**

- None.

**Example:**

```yaml
generator: billing_code
```

##### `city_name`

Fills: **text**. Fictional city name.

**Use it for:** A city name. The cities are invented.

**Settings:**

- None.

**Example:**

```yaml
generator: city_name
```

##### `country_code`

Fills: **text**. Two-letter country code.

**Use it for:** A two-letter country code.

**Settings:**

- None.

**Example:**

```yaml
generator: country_code
```

##### `office_name`

Fills: **text**. Fictional office name, e.g. '<city> Office'.

**Use it for:** The name of an office, such as a firm's location.

**Settings:**

- None.

**Example:**

```yaml
generator: office_name
```

##### `practice_area`

Fills: **text**. Practice area name (a fixed list; use with UNIQUE columns only up to the list size).

**Use it for:** A practice area name. It comes from a fixed list, so on a UNIQUE column use it only for as many rows as the list has.

**Settings:**

- None.

**Example:**

```yaml
generator: practice_area
```

##### `text`

Fills: **text**. Free text from a template or an AI text pool.

**Use it for:** Longer free text. In `template` mode (the default) it is filled from a template; the built-in templates are `generic`, `matter_description`, `time_narrative`, `conflict_note` and `invoice_line_description`, and packs add more. In `pool` mode it draws from an approved AI text pool.

**Settings:**

- `mode` (default template; one of `template`, `pool`): template (the default) or pool (an approved AI text pool).
- `template`: Template name (mode: template).
- `pool`: Text pool name (mode: pool).

**Example:**

```yaml
generator: text
mode: template
template: matter_description
```

<!-- generators:end -->

Examples:

```yaml
# totals computed from child rows
total_amount: {generator: aggregate, function: sum, table: invoice_lines, fk: fk_lines_invoice, expression: amount}

# a date that depends on another date
closed_on: {generator: date_offset, from: opened_on, min_days: 30, max_days: 900, null_rate: 0.3}

# AI-written text from an approved pool
narrative: {generator: text, mode: pool, pool: time_narratives}

# a file column whose bytes match the file name beside it
content:   {generator: sample_file, follow: file_name, types: [pdf, docx]}
file_name: {generator: filename, extensions: [pdf, docx]}
```

### `distributions`

Name a shape once, then reference it from generators (`distribution: matters_per_client`). Use **cleared aggregate
figures only** (ranges, medians, percentiles).

| `type` | Settings | Use |
|---|---|---|
| `lognormal` | `median`, `p90` (both above 0; `p90` must exceed `median`) | Most values small with a long tail of large ones. Typical for hours, amounts, and "how many children per parent". |
| `normal` | `mean`, `stddev` (above 0) | A bell curve around an average. |
| `uniform` | `min`, `max` | Every value between them equally likely. |

### Rules

A rule is a condition every generated row must satisfy, written as a T-SQL predicate over one table's columns, in the
same style as a `CHECK` constraint.

| Setting | Purpose and use |
|---|---|
| `name` | **Required.** A unique rule name. |
| `table` | **Required.** The table the rule applies to. |
| `expression` | **Required.** A T-SQL predicate, for example `closed_on IS NULL OR closed_on >= opened_on`. The validator parses it and rejects unknown columns. |
| `description` | Optional plain-language explanation. |
| `via` | Optional. Parent rows the rule can read: *alias → a named foreign key on `table`*. The expression then uses `alias.column`, for example `opened_on >= client.opened_on`. If the foreign key is NULL the rule passes (as in SQL). |

Rules that restate a `CHECK` constraint in the DDL are harmless but redundant; use rules for conditions the database does
not enforce. A value derived from other columns (a `date_offset`, an `aggregate`) that breaks a rule stops the run with
the table and row.

### `edge_cases`

Edge cases deliberately inject awkward values, so application code is tested against nulls, maximum lengths, Unicode and
boundary values. **Off by default** (`rate` 0).

| Setting | Purpose and use |
|---|---|
| `rate` | 0 to 1: the share of eligible values replaced. `0.01` is 1%. A preset can override it with `edge_rate`. |
| `kinds` | Which kinds to inject (default: all). Write `null_value`, not `null`. |

| Kind | What it injects |
|---|---|
| `null_value` | An empty value (only where the column allows it). |
| `long_string` | Text filled to the column's maximum length. |
| `unicode` | Accented and non-Latin characters. |
| `boundary_date` | Very early or very late dates. |
| `boundary_number` | The smallest, largest, or zero values a column can hold. |

An edge case is applied only if the row still satisfies every rule and `CHECK`. Columns another value is derived from
(the source of a `date_offset`, the columns an aggregate reads, parent columns read by a rule or `match`) and the derived
columns themselves are **protected** and never touched. Run `Settings vs. result` or the manifest to see how many were
injected.

### `presets`

A preset is a named set of run settings. Choose one with `--preset NAME` or in the app's *Size* box. Nothing else in the
config changes.

| Setting | Purpose and use |
|---|---|
| `description` | What the preset is for. |
| `seed` | Use this seed instead of the config's. |
| `volume_scale` | Multiply every table's row count (must be above 0). `0.1` is a tenth; `5` is five times. Tables with rows never scale below 1. |
| `volumes` | Exact row counts for some tables, applied **after** `volume_scale` (use this to keep small lookup tables small in a large preset). |
| `edge_rate` | Use this edge-case rate. |

### Packs

`packs:` lists YAML files (under the project's `packs/` folder) that add **your project's own fictional vocabulary**:
`templates` (grammars used with `{generator: text, template: <name>}`), and `patterns` (identifier formats used with
`{generator: pattern, ref: <name>}`). Everything in a pack goes through the same checks as built-in data: every word is
checked against the blocked list, every `<reference>` must exist, and a template that never ends is rejected. A pack cannot
replace a built-in template, and two packs cannot define the same name.

```yaml
name: patents
templates:
  claim_text:
    start: "<claim>"
    rules:
      claim: ["A <device> comprising <part>."]
      device: [adapter, regulator]
      part: [a housing, a sensor]
patterns:
  application_number: "FX-{n:07d}"
```

### Value files (`values_file`)

A **value file** is a text file of values, such as a few hundred job titles, kept in the project's `lists/` folder. Add
one on the project's **Lists** tab (upload, view, download, remove), then point a text field at it, or pick it from the
drop-down in **Settings**:

```yaml
tables:
  people:
    columns:
      title: {generator: choice, values_file: lists/job_titles.txt}
```

Give `values_file` or `values`, not both. A value file is UTF-8 text:

```text
# one value per line; blank lines and lines starting with # are ignored
Managing Partner, 5
Associate, 30
Vice President, Sales
Paralegal
```

- A line ends with a **weight** when the text after its last tab or comma is a positive number (`Associate, 30`);
  otherwise the whole line is the value, so `Vice President, Sales` stays whole. A line with no weight counts as 1.
  With no weights anywhere, every value has equal odds.
- A value can be up to 200 characters (and must fit the database field), a file up to 5,000 values and 256 KB, a project up to
  50 files. A repeated value (ignoring case) is an error that names both lines.
- **A value file must be fictional.** The upload asks you to confirm it, and every value is checked against the blocked
  terms when the config loads. The tool cannot know that a value is real, so look at a file yourself before adding it.
- Uploading a file with an existing name replaces it (the old one is kept aside in `lists/.removed`). A file that a
  config or draft uses cannot be removed until it is taken out of those settings.
- Value files travel with the project when you export and import it, and each run's manifest records the file's checksum.
- The AI assistant never sees a file's contents, only the `values_file` setting.

### `safety`

| Setting | Purpose and use |
|---|---|
| `safety.extra_denylist_files` | A list of extra term files (relative to the config) whose entries must never appear in output. **Additive only:** the built-in safety settings cannot be changed here. Denylist files are never included in an export. |

---

## 6. Other project files

A project is a folder in the workspace:

```text
<workspace>/
  transfers.log                           who exported or imported which project, and when
  samples/                                the shared sample library (optional)
  <Project>/
    project.yaml                          name, description, DDL file name, list of configs
    schema.sql                            the DDL (stored as UTF-8)
    config.yaml                           the shared settings
    packs/*.yaml                          domain packs
    lists/*.txt                           lists of values for choice columns (values_file)
    pools/                                text pools: specs, built pools, approvals, seeds
    samples/                              this project's own sample files
    drafts/<user>/config.yaml             a person's private draft (+ a .base-sha256 sidecar)
    runs/<user>/<id>/                     each run's output.log, files, manifest
    config.yaml.bak-<time>                a backup, made each time a draft is adopted
    adoptions.log                         who adopted whose draft, and when
```

**`project.yaml`** — `name`, `description` (up to 500 characters, shared), `ddl` (file name), `configs` (list of config
files), `created_utc`, `created_with`, and, for an imported project, an `imported` record (who, when, source checksum, the
pools that need approval).

**Pool spec** (`pools/<name>.pool.yaml`) — what to ask the AI for. Used by `synthgen pool build`:

| Setting | Purpose and use |
|---|---|
| `name` | The pool name (letters, digits, `-`, `_`). |
| `provider` | `azure_openai`, `anthropic`, or `ollama`. |
| `model` | The model or deployment name (for Ollama it must match an allowed pattern). |
| `items` | How many items to build (1 to 100000). Start with about 5. |
| `per_request` | Items asked for per call (default 10). |
| `max_requests` | A hard cap on calls (default 200). |
| `temperature`, `max_tokens` | Sampling temperature (0 to 2) and maximum reply length (default 1500). |
| `min_length`, `max_length` | Accepted item length in characters (defaults 15 and 600). |
| `seed_file` | A fabricated `.txt` of example lines, inside the project (under `pools/seeds/`). **It must declare `# fabricated: true` near the top**, be under 64 KB, and pass the leak check. These are the only text that ever reaches an AI. |
| `seed_examples_per_request` | How many seed lines to include per call (default 6). |
| `instruction` | What to write (at least 10 characters). |
| `provider_options` | Provider-specific extras (for example `api_version` for Azure). |

A built pool is stored as `<name>.<id>.pool.json`; approval is recorded in `pools/approved.yaml` against the pool's
content hash, so an edited or swapped file is refused.

**Sample library manifest** (`samples/manifest.json`) — one entry per file: `name`, `type`, `file`, `sha256` (a changed
file is refused), optional `tags`, and, when added in the app, `added_by`/`added_utc`. Tags are 1 to 8 lower-case words
(`built-in`, `shared`, `project` are set automatically). A project may hold at most 50 sample files and 50 MB.

**Run output** — each run folder holds `output.log` and the files it made. Generated data folders contain:

| File | What it is |
|---|---|
| `csv/<table>.csv`, `json/<table>.json` | One file per table. Binary values appear as placeholders such as `<pdf, 1,042 bytes>`. |
| `data.sql` | A T-SQL script of `INSERT`s (batches of 500 rows, `IDENTITY_INSERT` handled, `UPDATE`s for deferred keys) in load order. Binary values appear as hex, up to 20 MB in total. No `USE`, no transaction. |
| `dataset.xlsx` | One sheet per table plus an About sheet. Data sheets are Excel Tables. |
| `schema.sqlserver.sql` | Your schema's tables, keys and indexes only, with a `GO` after each statement and no database name (database and user setup, views, procedures and triggers are left out). Run it first in the database you load into. |
| `schema.sqlite.sql` | The same schema converted for SQLite. |
| `manifest.json` | The audit record: tool and image version, config and DDL checksums, seed, preset, row counts, safety-settings fingerprint, pools used, edge-case counts, schema warnings, and the validation result. `dataset_sha256` is the identity to compare two runs. |

---

## 7. Locked safety settings

These are **deployment settings**, not user settings. They come from a fixed location (the safety folder: built-in defaults,
or the folder named by `SYNTHGEN_SAFETY_DIR`), never from a config or a command-line flag. If the folder is missing or
unreadable the tool refuses to run (it fails closed). Change them only by editing the controlled folder and restarting.

The folder holds two files.

### `denylist.txt`

One entry per line; `#` starts a comment.

- A **plain term** matches on whole words, ignoring case, accents and punctuation (`O'Neil & Sons` matches `o neil sons`).
- `re:<regex>` is a case-insensitive regular expression.

The file holds real client, matter and personnel names, so **keep it outside any repository**. Reports never print a
matched term or the cell that matched; they name the table, column and row and the denylist entry's file and line. Built-in
checks also reject email addresses outside reserved domains, phone numbers outside `555-0100` to `555-0199`, and
SSN-shaped values.

### `safety.yaml`

| Setting | Default | Purpose and use |
|---|---|---|
| `sql_server_allowlist` | `[]` | Exact SQL Server host names that loads may write to. No wildcards. **Empty means nothing can be loaded.** |
| `sql_authentication` | `false` | May the loader sign in with a SQL login (user name and password read from `SYNTHGEN_SQL_UID` / `SYNTHGEN_SQL_PWD`)? |
| `windows_authentication` | `false` | May the loader sign in as the logged-on Windows user (like SSMS Windows Authentication)? Not available inside Docker. |
| `sql_database_prefix` | `""` | Turns on the database drop-down on the Run screen: only databases whose name starts with this are listed, and a load into any other database is refused. Empty means off. |
| `trust_server_certificate_hosts` | `[]` | Exact servers whose TLS certificate is **not verified** (for example a self-signed certificate). The connection is still encrypted. |
| `ollama_model_patterns` | `["llama3*", "llama3.*"]` (shipped file) | Local models the Ollama provider may use when building pools. |
| `azure_openai_deployments` | `[]` | Azure OpenAI deployment names offered in the pool form's Model drop-down. The app cannot list Azure deployments from a key and endpoint, so the owner lists them here. Other names can still be typed. Names use letters, digits, `.`, `_` and `-`. |
| `assistant_enabled` | `false` | Turns the in-app AI assistant on. Off when the setting is absent, but the `safety.yaml` shipped with the image sets it to `true`. With it off there is no Ask button and no call to any AI service is possible. When on, the user's question, help text, table and column names, settings and messages (never generated data) go to the Claude API. |
| `assistant_provider` | `anthropic` | The AI service. Only `anthropic` (the Claude API) is accepted today. |
| `assistant_model` | `""` | The exact Claude model ID the assistant uses. Required when it is enabled. Choose one from the model list the Text pools form shows. |
| `assistant_tasks` | `[ask]` | What it may do: `ask` (answers), `propose_edit` (proposes changes to the user's own draft) `explain_failure` (explains a failed run) and `ontology_labels` (suggests labels and definitions on the Documentation tab). Leave out any you do not want. |
| `assistant_data_classes` | `[help, names, settings, messages]` | What it may be shown. Remove `names` to stop table and column names being sent, `settings` to stop the config being sent, `messages` to stop check findings and run output being sent. Add `descriptions` to let the `ontology_labels` task see the descriptions and labels people wrote; it is off unless listed. |
| `assistant_max_output_tokens` | `1024` | The longest answer, in tokens (64 to 8192). |
| `assistant_max_messages` | `30` | Messages a person can send in one conversation. |
| `assistant_history_messages` | `12` | How many of the most recent messages are sent with each question. |
| `assistant_max_calls_per_day` | `200` | Calls per person per day (UTC). |
| `ollama_extra_hosts` | `[]` | Hosts other than loopback that Ollama may use. Empty keeps prompts on the machine. |
| `pool_ui_max_items` | `500` | The most items one pool build started from the app may request. |
| `pool_ui_max_requests` | `100` | The most provider calls one pool build from the app may make. |
| `approvers` | `[]` | User names (exact; Windows names in the local app and Docker Desktop, the part of your sign-in address before the `@` in a hosted shared copy) who may adopt drafts into shared settings, approve pools, and add to the shared sample library from the app. Empty means nobody (the command-line `adopt` still works). |
| `approver_groups` | `[]` | Group names (exact, no wildcards) whose members count as approvers, in addition to `approvers`. Used only in a shared copy behind the Windows sign-in proxy, where the proxy sends the user's groups; ignored everywhere else. |
| `allow_empty_tables` | `false` | May a load delete the rows of the tables it fills first ("Empty these tables first")? Even when on, the person types the target name to confirm. |
| `protected_tables` | `[]` | Exact table names a load never empties. `__EFMigrationsHistory` is always protected. No wildcards. |

Example (all names fictional):

```yaml
sql_server_allowlist: ["sandbox-sql.example.net"]
windows_authentication: true
trust_server_certificate_hosts: ["sandbox-sql.example.net"]
approvers: ["demo.analyst"]
allow_empty_tables: true
protected_tables: ["dbo.AuditLog"]
```

---

## 8. Environment variables

| Variable | Used for |
|---|---|
| `SYNTHGEN_WORKSPACE` | The workspace folder (default `~/SynthDataGen-workspace`). `--workspace` overrides it for one command. |
| `SYNTHGEN_SAFETY_DIR` | The controlled folder with `safety.yaml` and `denylist.txt`. |
| `SYNTHGEN_SQL_UID`, `SYNTHGEN_SQL_PWD` | A SQL login for `--auth sql` (needs `sql_authentication: true`). Never typed into the app, never saved, never shown. |
| `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET` | `--auth serviceprincipal` (`AZURE_CLIENT_ID` is also used by `managedidentity`; `AZURE_TENANT_ID` can narrow browser sign-in). |
| `ANTHROPIC_API_KEY` | Building pools with the Claude API, the Model list on the Text pools form, and the AI assistant (when the owner turns it on). |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY` | Building pools with Azure OpenAI. |
| `OLLAMA_HOST_URL` | Building pools with a local Ollama (default `http://127.0.0.1:11434`; non-loopback hosts must be allowed in `safety.yaml`). |
| `SYNTHGEN_IN_DOCKER` | Set by the Docker image: sign-in defaults to device code, Windows sign-in is refused. |
| `SYNTHGEN_IMAGE_VERSION`, `SYNTHGEN_SEED_PROJECTS` | Set by the Docker image: the version recorded in every run's manifest, and the starter projects copied into a new workspace. |

**Credentials only ever come from the environment.** They are never in a config, the repository, or the Docker image, and
the app only reports whether a variable is set (yes/no), never its value. On Windows, set a user-level variable through
*Edit environment variables*, then restart the app so it picks it up.

---

## 9. Command line reference

Everything the app does can be run from a terminal. `synthgen` is installed with the package (`synthgen --help`).
Exit codes: **0** success, **1** the run failed or was refused (validation errors, bad input, a blocked load), **2** a
usage error (missing or conflicting arguments).

| Command | What it does |
|---|---|
| [`ui`](#ui) | Start the local web app. |
| [`workspace`](#workspace) | Create and list projects, export/import them, adopt drafts. |
| [`init`](#init) | Write a starter config for a DDL file. |
| [`check-schema`](#check-schema) | Plain-language report on a DDL file. |
| [`validate-config`](#validate-config) | Check a config's structure, references and rules without generating. |
| [`validate`](#validate) | Generate in memory and run every check. |
| [`summarize`](#summarize) | Generate in memory and print a review summary. |
| [`generate`](#generate) | Generate a dataset and write the files. |
| [`load`](#load-command) | Generate, validate, and load into SQLite or SQL Server. |
| [`check-target`](#check-target) | Test a SQL Server target without writing. |
| [`introspect`](#introspect) | Read a database's structure (never its data) into a DDL file. |
| [`drift`](#drift) | Compare a config's DDL with a live database. |
| [`pool`](#pool) | Build, review and approve AI text pools. |
| [`docs`](#docs) | Write the documentation export (folder or `.sdgdocs.zip` for MCP). |
| [`config-schema`](#config-schema) | Print or refresh the published config schema. |

### `ui`

```text
synthgen ui [--workspace DIR] [--port 8765] [--host 127.0.0.1] [--no-browser]
```

Starts the web app and opens your browser. The app only answers on its own host and port and requires a per-session token
for every change. `--host` should stay `127.0.0.1` (the Docker image uses `0.0.0.0` with a port published to localhost
only). If you change `--port`, use the same port everywhere you reach it.

### `workspace`

```text
synthgen workspace [--workspace DIR] <command>
```

| Command | Purpose |
|---|---|
| `create-project NAME (--ddl FILE \| --blank) [--description TEXT]` | Create a project from a DDL file with a starter config, or an empty one whose tables are added in settings. |
| `list` | List projects and their configs. |
| `export NAME --out FILE [--user USER]` | Export a person's **drafts** as a review bundle (zip with a patch and validation results). |
| `export-project NAME --out FILE.zip` | Export the project's **definition** (schema, config, packs, own samples, approved pools). |
| `import-project FILE.zip [--name NAME] [--source-id ID]` | Create a **new** project from an exported zip; refuses a taken name or source ID, and checks everything first. |
| `adopt NAME CONFIG --user USER` | The owner's step: replace a config with a reviewed draft (the old one is kept as a backup). |

```powershell
synthgen workspace create-project Billing --ddl schema.sql --description "Billing scenario"
synthgen workspace export-project Billing --out Billing.synthproject.zip
synthgen workspace import-project Billing.synthproject.zip --name Billing-copy
```

### `init`

```text
synthgen init --ddl FILE [--out FILE] [--seed N] [--force]
```

Writes a starter config next to the DDL, guessing generators from column names and types. Every guess is commented so you
can review it. Refuses to overwrite an existing config without `--force`.

### `check-schema`

```text
synthgen check-schema PATH [--azure] [--json]
```

`PATH` is a `.sql` file or a config. Prints what was read, skipped, and needs your attention. `--azure` also flags
constructs Azure SQL Database rejects. `--json` prints the report as JSON. Exit code 1 if there are problems.

### `validate-config`

```text
synthgen validate-config CONFIG [--strict]
```

Checks structure, references (tables, columns, foreign keys), rules and generator settings. `--strict` treats warnings as
errors. Generates nothing.

### `validate`

```text
synthgen validate CONFIG [--preset NAME]
```

Generates the dataset in memory and runs all six checks (integrity, rules, cross-table, distribution, leak, pools). Exit
code 0 only if they pass.

### `summarize`

```text
synthgen summarize CONFIG [--rows N] [--sample-seed N] [--json] [--preset NAME]
```

Generates in memory and prints sample rows, distributions, and text samples. `--sample-seed` picks a different random
sample (the data itself does not change).

### `generate`

```text
synthgen generate CONFIG [--out DIR] [--format csv,json,sql,xlsx] [--force] [--preset NAME]
```

Generates, validates, and writes files plus the schema files and a `manifest.json`. `--out` defaults to
`out/<config>-seed<N>`; `--force` allows a non-empty output folder. A failed validation writes nothing.

```powershell
synthgen generate config.yaml --preset demo --format csv,xlsx --out out\demo
```

### `load` command

```text
synthgen load CONFIG (--sqlite FILE | --sqlserver HOST --database NAME) [options]
```

Generates, validates, then loads. **All-or-nothing:** it runs in one transaction and rolls back on any failure.

| Option | Meaning |
|---|---|
| `--sqlite FILE` | Load into a local SQLite file (foreign keys enforced). |
| `--sqlserver HOST --database NAME [--port N]` | Load into SQL Server. The host must be on the locked allowlist; the connection is always encrypted. |
| `--auth MODE` | `interactive` (browser, default), `devicecode` (default in Docker), `serviceprincipal`, `managedidentity`, `sql`, `windows`. `sql` and `windows` need the owner's permission in `safety.yaml`. |
| `--replace` | Drop and recreate the tables this tool created earlier (and nothing else). |
| `--existing-schema` | Load into tables that already exist (SQL Server and SQLite). They must be empty unless `--empty-first`. |
| `--skip-table NAME` | Leave a table out entirely (repeatable; adds to `load.skip_tables`). |
| `--empty-first` | With `--existing-schema`, delete the rows of the tables about to be filled, first, in the same transaction. Needs `allow_empty_tables: true` and `--confirm-database`. |
| `--confirm-database NAME` | Repeat the database name (or the SQLite file name) to confirm the deletion. |
| `--plan` | Show what would be emptied and skipped, with current row counts, and stop without changing anything. |
| `--preset NAME` | Apply a preset. |

```powershell
# SQLite
synthgen load config.yaml --sqlite dev.db --replace

# SQL Server with Windows sign-in, skip two tables
synthgen load config.yaml --sqlserver sandbox-sql.example.net --database devdb --auth windows `
    --skip-table AuditLog --skip-table dbo.Archive

# Reload into tables that already hold rows: look first, then do it
synthgen load config.yaml --sqlserver sandbox-sql.example.net --database devdb --auth windows `
    --existing-schema --empty-first --plan
synthgen load config.yaml --sqlserver sandbox-sql.example.net --database devdb --auth windows `
    --existing-schema --empty-first --confirm-database devdb
```

A successful load writes a manifest (SQL Server: `out/<config>-seed<N>.sqlserver.manifest.json`; SQLite: next to the file)
recording the target, the tables created, the rows loaded, and any rows emptied or tables skipped.

### `check-target`

```text
synthgen check-target --sqlserver HOST --database NAME [--auth MODE] [--existing-schema] [--config CONFIG]
```

Verifies the allowlist, sign-in, encryption and permissions **without writing anything**. `--existing-schema` skips the
permission to create tables. `--config` also checks that config's DDL against Azure SQL Database restrictions.

### `introspect`

```text
synthgen introspect (--sqlserver HOST --database NAME | --sqlite FILE) --out DDL [--auth MODE] [--force]
```

Reads a database's *structure* (never its data) and writes it as a DDL file you can start a project from.

### `drift`

```text
synthgen drift CONFIG (--sqlserver HOST --database NAME | --sqlite FILE) [--auth MODE]
```

Compares the config's DDL with the live database and reports tables, columns or types that differ, so you know when a
project needs a refreshed schema.

### `pool`

```text
synthgen pool build SPEC [--out DIR]        build a pool from a spec (calls the provider)
synthgen pool list [DIRECTORY]              list pools and their approval status
synthgen pool show POOL_FILE [-n N]         print sample items for review
synthgen pool approve POOL_FILE --by NAME [--note TEXT]   record a reviewer's approval
synthgen pool delete POOL_FILE [--yes] [--project-dir DIR]   delete a pool and its approval
```

Building is the **only** time an AI is called, and only with fabricated seed files; credentials come from the
environment. Read at least a good sample with `pool show` before `pool approve`.

`pool delete` permanently removes the pool file and, if it is the approved version, its approval; the pool can be
rebuilt from its seed examples. It asks first (use `--yes` to skip, which is required when there is no terminal). It
refuses while a config still uses the pool, and names the configs; it looks at the config files in the folder above
the pool's, or in `--project-dir`. Other versions of the same pool keep their approval. On the **Text pools** tab,
use **Delete** on the pool's row. The web app checks the project's shared configs and your own drafts, not other
people's drafts, which will fail validation until repointed.

### `docs`

```text
synthgen docs CONFIG (--out DIR | --zip FILE.sdgdocs.zip) [--format all|llm-json,llm-md,csv,xlsx,md,html,ttl]
              [--schema S | --around TABLE [--depth N]] [--include-generation] [--min-coverage SHARE] [--force]
```

Writes the documentation export for a config (a shared one or a person's draft, whose reviewed marks count only once
adopted). It uses no AI and no database, and the same inputs always give the same bytes, so it can run in CI. `--out`
writes the files into a folder, `--zip` writes them as one `.sdgdocs.zip` for an MCP server, and both can be given. It
prints the description coverage and the manifest's SHA-256. It exits **1**, writing nothing, when an example query is not
valid, when anything matches the leak check, or when fewer than `--min-coverage` (0 to 1) of the columns have a
description. A non-empty folder or an existing zip needs `--force`. See [the export contract](../export-contract.md).

```powershell
synthgen docs examples/legal_schema/config.yaml --zip example-legal.sdgdocs.zip
synthgen docs examples/legal_schema/config.yaml --out docs-out --format llm-json,ttl --min-coverage 0.8
```

### `config-schema`

```text
synthgen config-schema [--write]
```

Prints the JSON Schema for configs, or with `--write` refreshes `schema/config.schema.json` in the repository (used by
editors for completion and validation), together with `schema/llm-context.schema.json` and `schema/docs-manifest.schema.json`.

---

## 10. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| **There is no Ask button** | The AI assistant is off. Only the owner can change `assistant_enabled` in the locked settings. Search and Suggestions still work. |
| **The assistant says it is not ready** | `ANTHROPIC_API_KEY` is not set where the app runs. In Docker, start the container with `-e ANTHROPIC_API_KEY`; on Windows set it as a user variable and restart the app. |
| **The assistant refused my message or project** | It contains a term on the locked denylist, so it was not sent. Remove it, or ask the owner. Search and Suggestions still work. |
| **Run says "table X is not empty; refusing to load"** | An earlier load left rows. With existing tables the tool deletes nothing unless you choose *Empty these tables first* (needs `allow_empty_tables` and a typed confirmation), or empty the tables yourself. |
| **"emptying tables before a load is not enabled"** | `allow_empty_tables` is `false` in the locked settings. Ask the owner. |
| **Load refused: server is not on the allowlist** | Add the exact host to `sql_server_allowlist` and restart. |
| **Certificate not trusted** | The server uses a certificate the machine does not trust. Ask the owner to add the host to `trust_server_certificate_hosts` (the connection stays encrypted). |
| **Permission denied creating or inserting** | Your login lacks rights on that database. Use *The tables already exist* if you cannot create tables, and ask for insert (and, for emptying, delete) permission. |
| **Duplicate-key errors on load** | The target already has rows, or a filtered unique index; empty the tables first or use an empty database. |
| **"Windows sign-in is not available in the Docker image"** | Windows sign-in needs a domain-joined Windows machine. Use the local app, or device code / a SQL login in Docker. |
| **"Windows sign-in is not enabled" / "SQL login is not enabled"** | The owner has not switched it on in `safety.yaml`. |
| **A run stops with a blocked-list or identifier match** | Generated or supplied text matched the leak check. The report names the table, column, row and entry (never the term). Remove the term from your config, pool seed, or sample. |
| **"pool X is not approved"** | Approve it on the **Text pools** tab (or `synthgen pool approve`). Imported pools must be approved again. |
| **"This page is out of date: the tool was restarted"** | Press F5; the per-session token changed. |
| **Schema warnings about `ALTER DATABASE`, users, views** | Normal for an SSMS script. They are skipped; the Overview lists how many. |
| **"column ... can produce .docx files, but no sample of that type is chosen"** | A file-name column lists types that the `sample_file` generator does not offer. Limit its `extensions` or add the types. |
| **`unknown sample 'pdf'`** | `samples:` takes the names of individual sample files; file types go under `types:`. |
| **Import says "a project named X already exists"** | Choose another name; an import never overwrites. |
| **The app cannot be reached in Docker on another port** | Publish the same port on both sides and start with `--port`; the app refuses requests whose host or port differs. |

---

## 11. Glossary

| Term | Meaning |
|---|---|
| **Adopt** | An approver replaces the shared config with a reviewed draft. The old version is kept. |
| **Aggregate** | A column computed from child rows (a sum, count, min, max or average). |
| **Allowlist** | The exact SQL Server hosts a load may write to (`sql_server_allowlist`). |
| **Assistant** | The optional AI help in a side panel (the Ask button). It answers from this guide, can propose changes you apply to your own draft, and never changes anything itself. Off unless the owner turns it on. |
| **Approver** | A user named in `safety.yaml` who may adopt drafts, approve pools and add shared samples. |
| **Blocked list / denylist** | Terms that must never appear in generated output. |
| **DDL** | The T-SQL `CREATE TABLE` statements that describe a database's structure. |
| **Draft** | Your private copy of a config; changes in the app save here. |
| **Edge case** | A deliberately awkward value injected to stress the application. |
| **Fingerprint** | A short hash of the blocked list, shown on the Safety page, that changes whenever the list does. |
| **Generator** | The method that fills a column (for example `company_name`, `date_range`). |
| **Leak check** | The scan of every generated value against the blocked list and real-identifier patterns. |
| **Locked settings** | The safety rules in `safety.yaml` and `denylist.txt`, outside any user's control. |
| **Manifest** | The audit record (`manifest.json`) written with every run. |
| **Pack** | A project's own fictional vocabulary, templates and identifier formats. |
| **Pool** | Approved, AI-written text lines a text column draws from. |
| **Preset** | A named run shortcut: seed, row-count scale, exact counts, edge rate. |
| **Protected table** | A table a load never empties. |
| **Rule** | A condition every generated row must satisfy. |
| **Seed** | The number that makes a run repeatable. |
| **Skip list** | Tables a database load leaves out entirely. |
| **Workspace** | The folder holding all projects. |
| **Suggestions** | The panel at the top of Overview with what to do next, worked out from your project by fixed rules (no AI). |
