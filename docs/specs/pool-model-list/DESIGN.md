# DESIGN: Model drop-down for building text pools

**PRD:** Pending — no formal PRD yet
**Branch:** feature/pool-model-list
**Status:** Implemented

## Problem and audience
On the Text pools tab, *Build a new pool* asks for the model as free text. People must know the
exact Claude model ID, the exact Azure deployment name or the exact Ollama tag, and a typo only
shows up as a failed build. Analysts who build pools (anyone on a project) need to choose from the
models they can actually use.

## Goals
- The *Model* field becomes a drop-down for all three providers, ending with **Other…** (a text box)
  so a model not in the list can still be used.
- **Claude API:** the list comes live from the Claude API's model list, using the user's
  `ANTHROPIC_API_KEY`.
- **Local Ollama:** the list is the models installed on this machine (Ollama's local list), limited
  to the locked allowed-model patterns.
- **Azure OpenAI:** the list is the deployment names the owner puts in a new locked setting
  (`azure_openai_deployments`). The app cannot list Azure deployments itself (see below).
- If a list cannot be fetched (no key, no network, server down) the field falls back to the text box
  with a short reason. Building a pool is never blocked by the list.

## Non-goals
- No change to how a pool is built, reviewed or approved, and no change to the build limits.
- No locked allow-list for Claude models (decided: any model the key can use).
- No Azure sign-in, subscription or resource-group handling to list deployments automatically.
- No pricing, capability filtering or recommendations.
- No change to `pool build` on the command line (it still takes `--model`).

## Constraints
- CLAUDE.md data rules: no real data in prompts, code or tests. The model-list call sends **only the
  key in a header**: no seed text, no project data, no prompt. It is not an LLM call (no model is
  run), but it is an outbound call with the credential made outside `pool build`; the owner is asked
  to accept that when reviewing this design.
- Credentials come from the environment only; never logged, shown or stored. Only "ready or not" is
  ever reported (as today).
- Only approved providers and fixed hosts: `api.anthropic.com` for Claude (the same constant the
  provider uses); loopback only for Ollama (the same guard the provider uses); no network call at
  all for Azure.
- The core generator is untouched; only the pool UI and the pools package change.

## Architecture
- **New `synthgen/pools/models.py`:** `list_models(provider, safety, env, transport)` returns
  `ModelList(models=[{id, label}], source, note)`. It reuses `Transport.get_json` (so tests use a
  fake) and the loopback and pattern checks that already exist in `providers.py`.
  - `anthropic`: `GET https://api.anthropic.com/v1/models` with `limit=1000` and `lifecycle=active`,
    headers `x-api-key` and `anthropic-version` (the provider's constants), following `has_more` /
    `last_id` up to a small page cap. Each entry gives `id` and `display_name`; the API returns the
    newest first and that order is kept. Documented at
    <https://platform.claude.com/docs/en/api/models-list>.
  - `ollama`: `GET {base}/api/tags` on the loopback base URL; each `models[].name`, kept only if it
    matches `ollama_model_patterns`. Documented in the Ollama API docs (`/api/tags`).
  - `azure_openai`: no call; the names in `safety.azure_openai_deployments`.
- **Locked setting:** `azure_openai_deployments` (list of exact deployment names, default empty) in
  `safety.py` and the shipped `safety.yaml`, validated like the other locked lists; shown on the
  Safety page.
- **API:** `GET /api/projects/{name}/pools/models?provider=…` returns the list. Called by the page when
  the build form opens and when the provider changes, not when the Text pools page loads. Results are
  cached in memory for 10 minutes per provider, with a *Refresh* link that bypasses the cache. Errors
  return `{models: [], note: "…"}` (host and status only, never the key).
- **UI (`pools.js`):** the model field becomes a `select` of the returned models plus **Other…**; choosing
  Other… (or an empty list) shows the existing text box. The value sent to `start_build` is unchanged
  (`model`), so server-side checks (Ollama patterns, limits) are unchanged.
- **Docs:** user guide (Text pools, `safety.yaml`, environment variables), the Safety page text,
  `docs/docker.md` (pass `-e ANTHROPIC_API_KEY` to the container), glossary and help.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Source of Claude models | Live from the API | Fixed list in the app; live with a fixed fallback | Always current; no list to maintain. A fixed list goes stale. (The text-box fallback covers failures.) |
| Azure deployments | Owner-maintained locked list | Per-project list; stay a text box; call the Azure management API | The management API needs Azure sign-in, subscription and resource group; a key and endpoint cannot list deployments reliably. A locked list matches the other approved-provider limits |
| Custom model | **Other…** keeps a text box | List only | A new or aliased model must be usable the day it appears |
| Claude allow-list | None | Locked patterns like Ollama | Decided: any model the key can use |
| When to fetch | When the build form opens or the provider changes; cached 10 minutes | On every page load; on every keystroke | Keeps the number of outbound calls small and the page fast |
| Which models to show | `lifecycle=active` | Include deprecated | Deprecated models are closed to new adopters; hiding them avoids failed builds |

## Risks and open questions
- **Authentication header.** The provider sends `x-api-key`; the models page's current example uses
  `Authorization: Bearer`. Both may be accepted, but this is unconfirmed. One live call with the owner's
  key (with the owner's go-ahead) must confirm which works; the plan has an owner-run task for it, and
  the code will try `x-api-key` first and fall back to `Bearer` only if the first is refused with 401.
- The key is in the container's environment only if the container was started with
  `-e ANTHROPIC_API_KEY`; otherwise the list says "not ready" as the provider does today.
- Behind the firm's TLS inspection the call can fail without the firm CA in the image; the fallback
  text box and a plain message cover it.
- A model can be listed but not usable by this key or workspace; the build then fails with the
  provider's own message, as today.
- The Azure list is only as current as the owner's locked file; a new deployment can be typed with
  **Other…**.

## Success criteria
- With a valid key, the Claude drop-down lists the active models the API returns, newest first, and
  choosing one builds a pool as before.
- Ollama's drop-down lists only installed models matching the locked patterns; a model outside the
  patterns is not offered.
- Azure's drop-down lists the locked deployment names and makes no network call.
- With no key, no network or a failing server, the field is a text box with a one-line reason, and the
  user can still build.
- No key value appears in any response, log, error or test output.
- **Other…** works for all three providers and the value reaches `pool build` unchanged.
