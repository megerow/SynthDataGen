# DESIGN: Build, review and approve AI text pools in the web app

**PRD:** Pending — no formal PRD yet (request from the owner, Mark Gerow)
**Branch:** feature/pools-in-ui (to be created from the current feature branch when the plan is approved)
**Status:** Implemented

## Problem and audience
Text pools (long free text such as message bodies) can only be built, read and approved on the command line, with files written by hand. Analysts using the web app cannot make a pool, and DESIGN kept this CLI-only because building needs credentials. The owner wants the whole flow in the app.

## Goals
- A **Text pools** tab per project: list pools and their status; build a new one; read samples; approve.
- Seeds can be **typed or pasted** into the page (with a "these are invented" confirmation) **or picked** from seed files already in the project.
- The app never handles an API key: it reads the provider key from the environment it was started with and only reports "ready: yes/no".
- Caps and a confirmation before any call that leaves the machine.
- A finished, approved pool appears in the Settings text-generator "pool" choice.

## Non-goals
- Typing or storing an API key in the page.
- Real data as seeds (still fabricated only, scanned by the leak check).
- Editing a pool's items by hand (it is rebuilt, not edited, so the approval hash stays meaningful).
- Changing how generation uses pools (still sampling only; generation never calls a model).

## Constraints
- CLAUDE.md: LLM calls only in `pool build`, only via approved providers (Azure OpenAI GPT-5x, Claude API, local Llama 3 on an allowlisted model and loopback endpoint), only with fabricated seed files; credentials from the environment, never config, repo or image.
- The core generator must not need an LLM; this feature adds none to it.
- The Claude/Azure paths have never run against the real services (existing limitation); the first live build is an owner-run check.

## Architecture
- **Runs as a subprocess**, like the existing Run screen: the app starts `synthgen pool build <spec>` and streams its output. The key is therefore only ever in the environment of the process that was started from the owner's session; the web layer never reads it. Reuses the run manager (one build at a time, cancel, history).
- **New API**, all behind the session token:
  - `GET /api/pools/providers`: per provider, `ready` (key variable present: yes/no), allowed model patterns, caps. Never values.
  - `GET /api/projects/{p}/pools`: pools with name, provider, model, items, built time, approved or not, hash prefix, approver.
  - `POST /api/projects/{p}/pools/seed`: save typed seed text as `pools/seeds/<name>.txt` (adds `# fabricated: true` only when the user ticked the confirmation), leak-check it, 64 KB limit, project-relative paths only.
  - `POST /api/projects/{p}/pools/build`: validates, writes `pools/<name>.pool.yaml`, starts the build subprocess.
  - `GET /api/projects/{p}/pools/{id}/samples`: paged samples for review (records that samples were viewed).
  - `POST /api/projects/{p}/pools/{id}/approve`: calls the existing approval code with `by` = the session user and the note.
- **Locked settings** (safety settings, owner only): `pool_ui_max_items` (default 500), `pool_ui_max_requests` (default 100); the provider list and Ollama model patterns already exist.
- **UI:** a Text pools tab with a "New pool" form (name, provider with a ready indicator, model, items defaulting to 5, seed from a box or a list, instruction), a confirmation naming provider, model and item count and stating that the seed text leaves this machine (not for Ollama), live build output, then a sample reader and an Approve step. Help text, glossary and tooltips explain each part.
- **Settings integration:** the text generator's `pool` field becomes a choice of approved pools in the project.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Credentials | Environment only; page shows ready yes/no | Typed into the page | Chosen by the owner; matches CLAUDE.md. |
| Seeds | Typed or picked | Typed only; picked only | Chosen by the owner; both are scanned by the leak check. |
| Who builds/approves | Anyone builds and approves | Approver-only approval | Chosen by the owner. It drops the second pair of eyes DESIGN relied on, so approval is made deliberate (below). |
| Limits | Locked caps, confirmation, one build at a time | CLI limits only | Chosen by the owner; limits cost and misuse. |
| Build execution | Subprocess of the existing CLI command | In-process call | Keeps the key out of the web layer; one tested code path. |

**Making approval deliberate** (since anyone may approve): the server refuses approval until the samples were viewed in this session (at least min(20, all) items paged through), requires a ticked statement "I read these samples and they contain nothing real", records the user and a note, and the audit manifest keeps recording who approved. If the approvals feature (`docs/specs/ui-approval/`) is later built, approval can move to the named-approver list with a one-line setting.

## Risks and open questions
- **Real data in the prompt:** a typed seed could contain real names. Mitigations: tick, leak check on the seed, denylist and identifier checks on the output, warning text. The owner accepted this for typed seeds.
- **Real data in the output:** the model could invent or reproduce a real-looking name that the denylist does not cover; only the human review catches this, hence the deliberate approval step.
- **Cost:** a mistaken item count costs money; defaults and locked caps limit it.
- **Untested providers:** first live use is the owner's check; expect adjustments (API version, temperature support, model IDs).
- Prompts for Claude/Azure leave the machine; retention agreement references in `docs/ai-providers.md` are still to be recorded.
- Open: should the app list available model IDs? Not in this version; the model is typed and validated against locked patterns where they exist (Ollama).

## Success criteria
- With the key in the environment, an analyst builds a 5-item pool from a typed seed, reads the samples, approves it, and uses it in a column, all in the browser.
- The page and API never contain or return a key; `GET /api/pools/providers` gives only yes/no.
- A seed that matches the denylist, an oversize seed, an unticked confirmation, a count above the locked cap, or an unready provider is refused with a clear message.
- Approval is refused until samples were viewed; the approver and note appear in the audit manifest.
- Existing CLI behaviour is unchanged.
