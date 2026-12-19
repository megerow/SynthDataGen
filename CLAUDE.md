# CLAUDE.md

## Data handling (hard rules)
- Never paste real client, matter, or personnel data into prompts, code, tests, or config. Only DDL, table/column names, and cleared aggregate statistics.
- All generated names/identifiers must come from reserved or clearly fictional ranges (example.com, 555-01xx, etc.).
- The core generator must not require an LLM and must have no production database connection.
- LLM calls happen only in `pool build`, only via approved providers (Azure OpenAI GPT-5x, Claude API, local Llama 3 via Ollama on an allowlisted model and loopback endpoint), only with fabricated repo seed files, with one other exception: the web app's AI assistant (see next rule). Credentials come from the environment, never from config, the repo, or the Docker image.
- The AI assistant is the only other place an LLM may be called. It is off unless the owner sets `assistant_enabled` in the locked safety settings, and it uses the Claude API only. It may be sent only: the user's question, help text, table and column names, user-written table and column descriptions and labels (only for the ontology-labels task, only when the owner's `assistant_data_classes` allows `descriptions`), config settings without data values, and validation or run messages (masked and leak-checked). It must never be sent generated or preview rows, sample-file contents, pool items, credentials, or real client, matter or personnel data. It must never run, load, approve, adopt or change shared or locked settings; any change it proposes is applied only by the user, to their own draft. Conversations are kept only in the user's own browser (`localStorage`, deletable with Clear) and never stored on the server; the server logs only counts.

## Workflow: spec before code
- New feature work starts with the `spec-discovery` skill. No implementation code until `docs/specs/<slug>/PLAN.md` has Status `Approved`.
- Templates: `docs/specs/TEMPLATE-DESIGN.md`, `docs/specs/TEMPLATE-PLAN.md`.

## Branching
- Feature work on `feature/<slug>`, branched from `development`, and merged back to `development`.
- Commit per task. Do not push without explicit go-ahead.
