# DESIGN: AI assist (help, suggestions and a Claude-powered chat)

**PRD:** Pending — no formal PRD yet
**Branch:** feature/ai-assist
**Status:** Implemented

## Problem and audience
The app has many features (settings, rules, pools, samples, loading, review) and new users do not
know where to look or what to do next. The user guide and Help page exist but must be found and read.
Analysts (project users and approvers) need to find a feature, understand a message, and make a
correct change without leaving their work. Voice is out of scope (decided).

## Goals
Delivered in three phases; each ships on its own.

1. **Phase 1, no AI:** better search across the user guide, and rule-based "next step" hints that
   read the project's state (for example "no generator chosen for 3 columns", "no approved pool yet",
   "preview failed on check X").
2. **Phase 2, chat:** a side panel on every project page where the user asks questions in plain
   language. Answers come from our own documentation, cite the section, and include "Take me there"
   buttons that open the right tab. Uses the Claude API only.
3. **Phase 3, propose and explain:** the assistant can **propose config edits** as a draft change the
   user reviews and accepts, and can **explain a failed run** in plain language and suggest the fix.

## Non-goals
- No voice (speech in or out).
- The assistant never runs, loads, generates, approves, adopts or deletes anything, never changes
  locked/safety settings, the DDL, packs or the shared config, and never saves an edit by itself.
- It never sees generated rows, preview rows, sample-file contents, pool items, credentials or the
  contents of any locked file.
- No provider other than the Claude API in this version (Azure OpenAI and local Ollama can follow).
- Conversations are kept only in the user's own browser (see Amendment 1) and sent only to answer; nothing about them is
  stored on the server. No fine-tuning or training on user text. No streaming in version 1.
- No assistant for the command line.

## Constraints
- **Project data rules (CLAUDE.md).** Today they say LLM calls happen only in `pool build`. This
  feature is a second place, so the owner must approve that policy change in writing: the rule is
  amended (see the plan) to name the assistant, its approved provider, the data it may send, and that it
  is off unless enabled in the locked settings.
- Allowed to leave the machine: the user's question, our help text, and the **names** of tables and
  columns, config settings without data values, and validation or run messages (all chosen by the
  owner in discovery). Table and column names of a real schema do reach the Claude API, so enabling
  the assistant is the owner accepting that.
- No real client, matter or personnel data in prompts, code, tests or config. Tests use invented names
  and a canary value to prove nothing else is sent.
- Credentials from the environment only (`ANTHROPIC_API_KEY`); never in errors, logs, audit lines or
  responses. The Claude host is fixed. Locked settings control everything the user cannot change.
- The core generator stays free of any LLM and any database connection; the assistant lives in the UI
  layer and a new `synthgen/assist` package.
- Local-only app, strict CSP: chat text is drawn as text nodes (no `innerHTML`).

## Architecture
**Phase 1 (no AI)**
- `synthgen/assist/corpus.py`: the user guide is split into sections (id, title, text, the tab it
  describes) from a copy bundled in the package (`synthgen/assist/guide.md`); a test fails if the copy
  differs from `docs/guide/USER-GUIDE.md`. A small map ties sections to app routes.
- `synthgen/assist/search.py`: dependency-free keyword ranking (BM25 style) over section titles and
  text. `GET /api/assist/search?q=` returns the top sections with a snippet and a route.
- `synthgen/assist/hints.py`: about eight deterministic rules over the schema report, the config check,
  the pool list and the draft state; `GET /api/projects/{name}/hints?config=` returns
  `{id, severity, text, route}`. Shown as a "Suggestions" strip on Overview.
- Settings sub-tabs become deep-linkable so "Take me there" can land on Relationships, Loading, etc.

**Phase 2 (chat)**
- **Locked settings** in `safety.yaml`: `assistant_enabled` (default false), `assistant_model` (exact
  model ID; required when enabled), `assistant_max_output_tokens` (default 1024),
  `assistant_max_messages` per conversation (default 30) and `assistant_max_calls_per_day` per user
  (default 200). Shown on the Safety page.
- `synthgen/assist/claude.py`: a small client for the Claude Messages API with a system prompt,
  multi-turn messages and tool use, through the existing `Transport` (so tests use a fake). Fixed host,
  `x-api-key` header (confirmed working for the model list), errors name host and status only.
- `synthgen/assist/context.py` builds what is sent: (1) the top documentation sections for the question
  and current tab, (2) a **project snapshot**: table and column names with types, each column's chosen
  generator, volumes, rule text, preset names, current validation findings, (3) when relevant, the tail
  of the last run's output. A masker replaces file paths, user names and host names with placeholders,
  a size cap applies to each part, and every outgoing string, including the user's message, goes
  through the existing leak check; a hit refuses the message with a plain reason.
  The builder takes only the schema, the config text and message text: it has no access to a dataset,
  and a test proves a canary value placed in generated data, pool items or samples never appears.
- `POST /api/projects/{name}/assist/chat` (stateless: the page sends the conversation) returns
  `{reply, actions, usage}`. `GET /api/assist/status` reports enabled, ready (key set) and the model.
  The model has one read-only tool, `open_tab(tab)` (an enumerated list), which the page shows as a
  button; it never navigates by itself.
- **Limits and audit:** per-conversation and per-day limits, enforced server side. An append-only
  `assist.log` in the workspace records time, user, project, model, token counts and the kind of call,
  never any text. (Amendment 1: closing the panel hides it and keeps the conversation in the browser.)
- **UI (`assist.js`):** an "Ask" button in the project header opens a side panel with the messages, an
  input, "Clear", a **?** tooltip beside the title that says what is sent and that the conversation is kept in the browser (a
  banner was tried and removed as too noisy), and starter chips taken from the current hints. Hidden when the assistant is
  off; shows "not ready" with the reason when the key is missing.

**Phase 3 (propose and explain)**
- New tool `propose_edit(ops, why)` returns edit operations in the format the Settings screen already
  uses. The server does not save them: it dry-runs them on the user's current config text with the
  existing edit code (protected paths already refused), allows only these top-level keys: `volumes`,
  `tables`, `distributions`, `rules`, `edge_cases`, `presets`, `load` and `schema.declared_fks`, runs the
  config check on the result, and returns a before/after diff plus any problems.
- The panel shows the diff in a card with **Apply to my draft**, which calls the existing edit endpoint;
  the change lands in the user's own draft like any Settings edit and can be undone there.
- **Explain this failure:** on a failed run or a failed preview, a button sends the masked tail and the
  validation findings and asks the model for a plain explanation and, if it fits, a proposed edit.

## Designed for expansion
Version 1 delivers the three phases above with Claude only, but the pieces are built so more AI use
can be added later without redoing them. Each addition would still get its own spec and owner approval.

- **Provider interface.** `assist/providers.py` defines one small interface (`chat(system, messages,
  tools, max_tokens) -> reply`). Claude is the only implementation now. Azure OpenAI or a local model
  would be another implementation behind the locked `assistant_provider` setting (version 1 accepts only
  `anthropic`), with no change to the rest.
- **Tasks.** Each thing the assistant can do is a registered **task** with an id, its prompt, the context
  it needs, the tools it may use, and how its output is handled. Version 1 has `ask` (Phase 2),
  `propose_edit` and `explain_failure` (Phase 3). Later ideas fit the same shape: review a config,
  suggest rules, summarise a preview, help write a pool's seed examples. The locked `assistant_tasks`
  list lets the owner switch each task on or off.
- **Context providers.** What the model is shown is assembled from registered providers (guide sections,
  project snapshot, run tail, validation findings). Each declares a **data class** (`help`, `names`,
  `settings`, `messages`) and goes through the same masking and leak check. A locked
  `assistant_data_classes` list says which classes may be sent at all, so an owner can narrow it (for
  example, names off) and a new provider cannot send a new kind of data without that list being widened.
- **Tools.** Each tool is declared with whether it writes. The policy layer refuses any tool that would
  change shared state; a "write" is always a proposal the user applies. `open_tab` and `propose_edit` are
  the only tools in version 1.
- **Prompts as files.** System prompts live in versioned files (`assist/prompts/`), not in code. The prompt
  version and task id go into the audit line, so a change in behaviour can be traced and compared.
- **One test harness.** The fake provider, canary tests and the question-set check are written once and
  reused by every task, so a new task inherits the safety tests.
- **Conversation length.** A conversation sends only the most recent messages (default the last 12) and
  tells the user to start a new one for a new topic; the number is a locked setting
  (`assistant_history_messages`).

## Mockups
Illustrations of the intent, drawn in the app's own styling with invented data. The final screens may
differ in detail. The editable pages are in `mockups/*.html` (open them in a browser).

**1. Overview with suggestions (Phase 1, no AI).** A "Suggestions" panel worked out from the project's
state, a search box in the header, and each suggestion opens the right tab. The **Ask** button (top
right) appears only from Phase 2 and only when the owner has enabled the assistant.

![Overview with suggestions](mockups/01-overview-suggestions.png)

**2. Help search (Phase 1, no AI).** Search the user guide; each result names where it is in the guide,
highlights the matching words and offers **Open** (the tab) and **Read the section**.

![Help search](mockups/02-help-search.png)

**3. Chat panel (Phase 2).** A side panel beside the page the user is on. The answer cites guide
sections and ends with buttons: one opens the right tab, one asks the assistant to suggest the edit. A
notice at the top states what is sent. Starter chips come from the current suggestions.

![Chat panel](mockups/03-chat-panel.png)

**4. Proposing an edit (Phase 3).** The assistant shows the change as a before/after diff for the user's
own draft, says whether the config still passes the check, and changes nothing until **Apply to my
draft** is clicked.

![Proposed edit](mockups/04-propose-edit.png)

**5. Explaining a failure (Phase 3).** On a failed run, **Explain this failure** sends only the masked
output and gets a plain explanation with options and the matching tabs.

![Explain a failure](mockups/05-explain-failure.png)

**6. States.** Off by default (no button, no possible call), on but not ready (with the reason; search
and suggestions still work), and the plain refusals for a denylisted term or a reached limit.

![States](mockups/06-states.png)

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Provider | Claude API only | Local Ollama; either by owner setting | Decided: best answers; the key and fixed host already exist; others can be added behind the same client |
| What is sent | Question, docs, names, config without data values, validation and run messages (masked) | Only docs; add generated rows | Decided; rows are never needed to explain features and stay excluded by construction |
| Grounding | Retrieve doc sections, require citations, say "not in the docs" when unsure | Free answers from the model's knowledge | Avoids invented features; every answer can be checked against a section |
| Retrieval | Dependency-free keyword ranking | Embeddings or a vector store | The guide is about 1,000 lines; keyword search is enough, deterministic and testable, with no extra service or data sent |
| Actions | Propose an edit; the user applies it to their own draft | Let the assistant save edits; read-only only | Reuses the draft, review and undo path; a model never changes anything unseen |
| Tools | `open_tab`, then `propose_edit`; none that run or load | General tools | Small, enumerated, and none can change shared state |
| Records | Audit line (counts, no text); conversation not stored | Store conversations; store nothing | Decided; the owner can see use and cost without keeping anything a user pasted |
| On/off | Locked setting, off by default | Per-user opt-in | Decided; matches how other provider limits work |
| Placement | Side panel on project pages | Own page | Decided; context-aware and one click away |
| Streaming | Not in version 1 | Stream replies | Simpler to test and secure; a "thinking" indicator covers the wait; add later if slow |
| Phasing | Three phases, each shippable | One release | Phase 1 has value without AI or approval; later phases wait for what use shows |

## Risks and open questions
- **Policy and data:** names of tables and columns, rule expressions and run text go to an external API.
  The owner must accept this when enabling; rule text can carry business logic, and the plan removes
  paths, hosts and user names but cannot know every sensitive word. Mitigations: masking, the leak check,
  size caps, the notice, and the option to leave the assistant off.
- **Wrong or invented answers.** Mitigated by grounding, citations, the "not in the docs" rule, and a fixed
  question set whose retrieval is tested automatically. Answer quality itself needs an owner-run review.
- **Prompt injection:** text in the guide is ours, but config comments, rule text, column names and run
  output are user-controlled and are sent to the model. Bounded by the tool set (no tool changes shared
  state), by the user seeing and applying every edit, and by the allowed-keys list.
- **Run output may carry sensitive text** (server and database names, file paths, SQL error text). The
  masker covers paths, user names and the allow-listed server names; error text from a real server could
  still contain something unexpected, so run text is cut to a short tail and only sent on the explicit
  "Explain this failure" action.
- **Keeping the bundled guide current:** a copy is needed inside the package; a test enforces equality.
- **Cost and speed:** the guide is large, so only a few retrieved sections are sent each time; prompt
  caching can be added later. Per-user daily limits cap spend. The model ID is set by the owner; which
  model gives the best balance is for the owner to choose after trying.
- **Inside Docker** the key must be passed with `-e ANTHROPIC_API_KEY`; behind TLS inspection the firm CA
  must be in the image (already supported).
- **Deep links** to Settings sub-tabs need a small routing change; if it proves awkward, links land on
  the tab only.
- The corpus covers the user guide only in version 1; the Help page and glossary text live in the
  page's scripts and are searched on the page, not by the assistant.

## Success criteria
- Phase 1: a question such as "how do I skip a table when loading" returns the Loading and Run sections as
  the top results for a fixed set of at least 20 test questions; the hints strip shows the right hint for
  each rule's test project; both work with the assistant off.
- With the assistant off (the default) no call to the Claude API is possible, and the button is hidden.
- With it on, a question about a feature gets an answer that names a guide section, and an
  "Open <tab>" button that opens that tab; a question the guide does not cover is answered "not in the
  guide", not invented.
- A canary placed in generated data, a pool item or a sample file never appears in any request sent to
  the API, and a pasted denylisted term is refused before sending.
- No key, no path, no user name and no host name appears in an outgoing request, a response, a log line or an
  audit line; the audit line holds no message text.
- A proposed edit is shown as a diff, is rejected if it touches a protected setting or a key outside the
  allowed list, and changes nothing until the user clicks Apply, after which it appears in their draft and
  passes the config check.
- A failed run's "Explain this failure" gives a plain explanation using only masked text.
- Per-conversation and per-day limits stop further calls with a clear message.
- Existing tests keep passing; new behaviour is covered by tests with a fake Claude transport, and one
  owner-run check with a real key confirms the live answer, citation and tool use.

## Amendment 1: grounded suggestions, and a conversation that lasts the session
Requested after trying the assistant: "Can you suggest relationships based on the schema?" got a general answer, and closing
the panel lost the conversation.

- **Suggestions from the schema and settings.** The model is now also given **what the tool itself noticed** about the
  project: the same facts as the Suggestions panel (columns with no generator, missing or unapproved pools, settings problems
  and **candidate links** between tables, each with the reason). They are computed by the fixed rules, not by the model, so
  an answer such as "which links should I declare?" starts from them, says why each is a guess, and offers a proposed change
  to `schema.declared_fks` the person can apply. The candidate-link rule also now recognises names that end in another
  table's key name (for example `ParentCompanyID` for `CompanyID`). The new context part declares the data class `names`
  (it holds table and column names), and the settings-derived facts in it are left out when the owner has not allowed
  `settings`.
- **The conversation is kept.** Closing the panel (or leaving the project, or pressing Esc) hides it and keeps the
  conversation; **Clear** deletes it. Each person and project has its own conversation. It is kept in the browser's
  `localStorage` (the owner agreed to this exception to the app's no-browser-storage rule; the rule still applies to
  everything else, and a test now allows `localStorage` in the assistant's script only). So it survives closing the panel,
  changing tab, visiting another page and reloading, on that browser on that computer. Limits: the most recent 40 messages,
  about 200 KB, and 7 days; older ones are dropped. Nothing about it is stored on the server (the audit line still has counts
  only). Because a pasted value would stay in the browser until Clear, the panel's notice says so. If the browser blocks
  storage the assistant still works for the open page.
