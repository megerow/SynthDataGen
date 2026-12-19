# AI text pools: providers, credentials, and review

AI is used **only** to build text pools (`synthgen pool build`). Normal generation never calls a
model: it samples from pools that a person has reviewed and approved. See the design for why.

## Approved providers

| Provider | `provider:` in a pool spec | `model:` means | Credentials (environment only) |
|---|---|---|---|
| Azure OpenAI (GPT-5x) | `azure_openai` | the Azure **deployment name** | `AZURE_OPENAI_ENDPOINT` (an `https://*.azure.com` address), `AZURE_OPENAI_API_KEY` |
| Claude API | `anthropic` | the model ID | `ANTHROPIC_API_KEY` |
| Local Llama 3 via Ollama | `ollama` | the Ollama model tag, e.g. `llama3.1:8b` | none; `OLLAMA_HOST_URL` optional |

Rules the tool enforces (not just conventions):

- Keys are read from environment variables only. There is no flag, config setting, or file for
  them, and they never appear in logs, errors, pool files, or manifests.
- Endpoints are fixed or validated: the Claude endpoint is fixed; an Azure endpoint must be
  `https` and end in `.azure.com`; Ollama must be a loopback address (`127.0.0.1`, `localhost`,
  `::1`, or `host.docker.internal`). Another Ollama host is refused unless the locked safety
  settings list it under `ollama_extra_hosts`.
- Ollama models must match the locked allowlist (`ollama_model_patterns`, default the Llama 3
  family). Anything else is refused.
- The web app's Model drop-down asks the service which models exist: the Claude API's model list (the key only,
  no prompt or seed text; no model is run), Ollama's installed models on loopback (filtered by the same allowlist),
  and, for Azure, the deployment names in the locked `azure_openai_deployments` (no call at all). A list that cannot be
  fetched leaves a text box.
- Prompts contain the spec's instruction, fixed rules, and a few **fabricated** seed examples.
  The seed file must sit inside the project directory, declare `# fabricated: true`, and pass
  the leak check. Nothing else is ever sent.

> **Not yet verified live.** The three adapters follow each service's documented REST API and are
> tested with fakes. They have not been run against the real services from the development
> environment. Before relying on them, run one small build per provider you intend to use
> (use a spec with `items: 5`), and check in particular: the Azure `api-version` your GPT-5x
> deployment accepts (set `provider_options: {api_version: "..."}` in the spec; the default is
> only a starting point), and whether the model accepts the `temperature` you set (some models
> only support their default; leave `temperature` out of the spec if so).

## In the web app

The **Text pools** tab does the same build, review and approve steps as the commands below. It runs `synthgen pool build`
as a subprocess of the app, so the key is read from the environment the app was started from and the page only shows
whether each service is *ready*; a key is never typed into the page or returned by it. Seeds can be typed into the page
(saved to `pools/seeds/` with the `# fabricated: true` line, after a confirmation and the same leak check) or picked from
existing seed files. Builds are capped by the locked settings `pool_ui_max_items` (default 500) and
`pool_ui_max_requests` (default 100), run one at a time, and start with a confirmation. Approval in the page requires
reading at least 20 samples (all, for a smaller pool) and a ticked statement, and records the signed-in user.

## Building, reviewing, approving

```
synthgen pool build  pools/matter_descriptions.pool.yaml     # calls the provider
synthgen pool show   pools/matter_descriptions.<id>.pool.json -n 40
synthgen pool approve pools/matter_descriptions.<id>.pool.json --by "Your Name" --note "read 40 samples"
```

- The build **fails**, saving nothing, if any item matches the denylist or looks like a real
  identifier (non-example email domain, real-looking phone number, SSN pattern). The error names
  the denylist entry, never the text.
- To remove a pool, run `synthgen pool delete pools/<name>.<id>.pool.json` (or use **Delete** on the Text
  pools tab). It deletes the file and its approval, and refuses while a config still uses the pool.
- A pool is not usable until approved. Reading a sample is the point of approval: automated checks
  catch only what the denylist contains, so a person must judge realism and spot anything real.
- Using a pool re-verifies its hash against the approval and re-runs the leak check against the
  current denylist. An edited file, or an item the denylist now matches, stops generation.
- Each dataset's audit manifest records the pool name, hash, provider, model, model digest, and
  who approved it.

## Retention and data handling

Prompts leave the machine for Azure OpenAI and the Claude API (not for local Ollama), so seed
text must stay fabricated.

| Provider | Agreement / reference | Owner-confirmed |
|---|---|---|
| Azure OpenAI | _to be recorded by the owner_ | reported signed off |
| Anthropic | _to be recorded by the owner_ | reported signed off |

The owner has reported that data-retention agreements with Microsoft and Anthropic are in place.
The agreement references are not stored in this repository and should be added above by the owner.

## Ollama in Docker

A container reaches an Ollama server running on the host through `host.docker.internal`, for
example `OLLAMA_HOST_URL=http://host.docker.internal:11434`. Whether Ollama accepts that
connection depends on how it is bound: by default it listens on the host's loopback address
only, and on some Docker Desktop configurations that is not reachable from a container. **This
has not been tested here.** If the container cannot connect, either run `synthgen pool build`
from a local Python install (recommended for pool building), or configure Ollama to listen on an
address the container can reach (this changes what else on the network can reach Ollama, so
check with Security first).

## The web app's assistant (a second place a model is called)

The in-app assistant is the only other place an AI service is called, apart from `pool build`. It is off unless the owner sets
`assistant_enabled` in the locked settings, and it uses the Claude API only (`api.anthropic.com`, fixed; the key from
`ANTHROPIC_API_KEY`).

- **Sent:** the user's question and conversation, matching sections of the user guide, the names of tables and columns, the
  tool's own findings about the project (candidate links between tables, and, when `settings` is allowed, the other
  Suggestions), the config settings (without `safety` and `packs`), and the settings check's messages; for *Explain this failure*, the masked
  end of that run's output. File paths, server names from the allow-list, IP addresses, e-mail addresses and the user's name
  are replaced with placeholders first. The locked `assistant_data_classes` setting can switch off `names`, `settings` or
  `messages`. For the `ontology_labels` task (Documentation tab) only, the table and column descriptions and labels people wrote
  are sent too (the `descriptions` class: off unless the owner lists it); they are masked and leak-checked like the rest, and the
  ordinary settings part leaves them out.
- **Never sent:** generated or preview rows, sample-file contents, text pool items, credentials, or anything from the locked
  files. Every part except our own guide text is leak-checked against the denylist; a hit refuses the message.
- **Cannot do:** run, load, approve, adopt, delete, or change shared or locked settings. A proposed change is only shown; the
  user applies it to their own draft.
- **Kept:** the conversation is kept only in the user's own browser (`localStorage`: the 40 most recent messages, seven days,
  deleted by Clear) and never on the server. `assist.log` in the workspace has one line per call (time, user, project, model, task,
  prompt version, token counts) and is used for the per-user daily limit.
- **Limits (locked):** messages per conversation, recent messages sent, output tokens and calls per user per day.
