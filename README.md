# SynthDataGen

Config-driven generator of **fully synthetic** test data for a legal-enterprise development
environment. It builds data from a schema (DDL), rules, and cleared aggregate figures; never from
production data. The core needs no AI model and no database connection. Runs are deterministic: the
same seed always produces the same data.

## What it does

- Reads SQL Server DDL (including SSMS scripts) and generates referentially correct data with
  row-level and cross-table rules, distributions, dates that depend on other dates, and totals
  computed from child rows.
- Validates every dataset (integrity, rules, cross-table, distributions, **leak check**, text pools)
  and refuses to write anything that fails.
- Writes CSV, Excel, JSON, SQL, a **SQLite** file, or loads an **Azure SQL / SQL Server sandbox**
  (allowlisted servers, TLS, Entra ID sign-in or, if the owner enables it, a SQL login from
  environment variables; only tables the tool created).
- Free text comes from templates, or from AI-built **pools** that are built offline from fabricated
  seeds, reviewed, and approved before use (Azure OpenAI GPT-5x, Claude API, or local Llama 3 via Ollama).
- A **local web app** for analysts (no code): schema import, settings forms, a rule builder with a test,
  preview and data browser, runs with live output, history, private drafts exported for review.
- Ships as a **Docker image** passed around as a `.tar` file.

## Data handling (hard rules)

- Never put real client, matter, or personnel data into prompts, code, tests, configs, or issues. Only DDL,
  table and column names, and cleared aggregate statistics.
- All generated names and identifiers come from reserved or clearly fictional ranges (`example.com`,
  `555-01xx`, ...).
- LLM calls happen only in `synthgen pool build`, only with approved providers and fabricated seed files.
  Credentials come from the environment, never from config, the repo, or the image.
- Safety settings (leak-check denylist, permitted SQL Servers, allowed local models) belong to the
  deployment. They cannot be changed from a config, the command line, or the web app.

See [CLAUDE.md](CLAUDE.md) for the same rules as they apply to development.

## Quick start

```
pip install -e ".[dev,ui,excel,sqlserver]"        # Python 3.12+
synthgen validate examples/legal_schema/config.yaml
synthgen generate examples/legal_schema/config.yaml --out out/try --format csv,xlsx
synthgen load examples/legal_schema/config.yaml --sqlite out/dev.db
synthgen ui                                       # the web app, http://127.0.0.1:8765/
```

With Docker, see [docs/docker.md](docs/docker.md).

## Documentation

| | |
|---|---|
| [docs/guide/USER-GUIDE.md](docs/guide/USER-GUIDE.md) | The complete illustrated guide: setup flowchart, every config setting, screenshots, command-line reference |
| [docs/user-guide.md](docs/user-guide.md) | Using the web app; adding rules, distributions, text columns |
| [docs/rules-authoring-guide.md](docs/rules-authoring-guide.md) | The config format, generators, and rules in depth |
| [docs/docker.md](docs/docker.md) | Install from a tar file, run, release a new version, owner handover |
| [docs/ai-providers.md](docs/ai-providers.md) | AI providers, pool building, and approval |
| [docs/specs/synthetic-data-generator/](docs/specs/synthetic-data-generator/) | Design and plan |

Examples (all fictional) are in `examples/`: a legal billing schema, an SSMS-style script, a deliberately
awkward schema, and a patents schema that shows a second, non-billing domain with its own domain pack.
A CashBot example (`examples/cashbot/`) has 39 tables for a finance chatbot's data, fixed lookup rows, and a reference query for each stored procedure the bot calls (see its README).

## Development

```
python -m pytest -q          # about two minutes
python -m ruff check .
```

Feature work starts with a spec (`docs/specs/<slug>/`) and branches from `master` as `feature/<slug>`;
commit per task.
