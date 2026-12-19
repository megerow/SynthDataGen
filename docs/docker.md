# Running SynthDataGen in Docker

The image holds the tool, its web app, the SQL Server ODBC driver, the locked safety settings, and any
projects shipped with that release. It holds no credentials and no real data.

- **Analysts and developers:** [Install](#install-from-a-tar-file) and [Run](#run-the-web-app).
- **The owner:** [Releasing a new version](#releasing-a-new-version) and [Owner handover notes](#owner-handover-notes).
- **No Docker, or a Windows Server that must keep running with nobody signed in:** see
  [native-windows.md](native-windows.md).

> **Status of this document.** The Dockerfile and release script have been built and run end to end on a
> Windows machine with Docker Desktop and Trivy (`release.ps1 -Version 1.0.0 -CertsDir ... -SkipTests`, with no
> `-SafetyDir` or `-ProjectsDir`). That first run found and fixed three things: the smoke tests used a project's
> display name (`Example-Legal`) where the image has the folder name (`legal_schema`); the image carried fixable
> HIGH vulnerabilities (stale system packages, an old `urllib3`, and copies of libraries bundled inside `pip`),
> now fixed by upgrading packages at build time and removing `pip` (nothing needs it at run time); and `--pull`
> now fetches the newest base image. A release built with your own `-SafetyDir` and `-ProjectsDir` has not been
> run yet.

## Install from a tar file

You receive three files: `synthgen-<version>.tar`, `synthgen-<version>.tar.sha256`, and release notes.

1. Install Docker Desktop and start it.
2. Check the file is the one the owner built. In PowerShell, in the folder holding the files:

   ```powershell
   $expected = (Get-Content .\synthgen-1.0.0.tar.sha256).Split(" ")[0]
   $actual   = (Get-FileHash -Algorithm SHA256 .\synthgen-1.0.0.tar).Hash.ToLower()
   if ($expected -eq $actual) { "OK: checksum matches" } else { "STOP: checksum does not match" }
   ```

   If it does not match, do not load it. Ask the owner for the file again.
3. Load it: `docker load --input synthgen-1.0.0.tar`
4. Confirm: `docker run --rm synthgen:1.0.0 --version`

## Run the web app

```powershell
docker run --rm -it --name synthgen `
  -p 127.0.0.1:8765:8765 `
  -v "$HOME\SynthDataGen-workspace:/workspace" `
  synthgen:1.0.0
```

Then open <http://127.0.0.1:8765/>.

### Tell the app who you are

Inside a container there is no Windows account, so the app would take the container's own user name (`synth`). That name is not
in the approvers list, so approving and adopting are refused. Pass your Windows user name when you start the container:

```powershell
docker run --rm -it --name synthgen `
  -p 127.0.0.1:8765:8765 `
  -v "$HOME\SynthDataGen-workspace:/workspace" `
  -e USERNAME=$env:USERNAME `
  -e ANTHROPIC_API_KEY `
  synthgen:1.0.0
```

This is a name you claim, the same as on the local app, not a sign-in. The drafts and runs in the shared workspace are kept under
that name, so use the same name each time. `-e ANTHROPIC_API_KEY` (no value) takes the key from your own environment for pool
building, the model list and the AI assistant.

A shared copy hosted in Azure Container Apps, where people sign in with their firm identity, is described in
[azure-container-apps.md](azure-container-apps.md).

### Behind the Windows sign-in proxy (LocalAppProxy)

A shared copy on an internal host can sit behind LocalAppProxy, an IIS application that signs people in with their Windows
account and proxies `https://<host>/apps/<name>/` to the container (its own repo and guide describe the IIS side). The
container must be reachable **only** from the proxy, so publish its port on the loopback address, and tell the app where it
is served and which headers to trust:

```powershell
docker run -d --name synthgen `
  -p 127.0.0.1:8081:8765 `
  -v "$HOME\SynthDataGen-workspace:/workspace" `
  -e SYNTHGEN_HOSTED=1 -e SYNTHGEN_PUBLIC_HOST=azwd-sb4 `
  -e SYNTHGEN_USER_HEADER=X-Remote-User -e SYNTHGEN_USER_RULE=local-part `
  -e SYNTHGEN_GROUPS_HEADER=X-Remote-Groups `
  -e SYNTHGEN_DISPLAY_NAME_HEADER=X-Remote-Display-Name `
  -e SYNTHGEN_BASE_PATH=/apps/synthdatagen `
  synthgen:1.0.0 ui --host 0.0.0.0
```

- **`--base-path` / `SYNTHGEN_BASE_PATH`** is the public path prefix (`/apps/synthdatagen`). The proxy removes the prefix before
  the request arrives; the setting is only so the links in the page point back through the proxy. Leave it empty anywhere else.
- **`--groups-header` / `SYNTHGEN_GROUPS_HEADER`** (hosted only) names the header that carries the user's groups, comma-
  separated, as the proxy sends them (for example `WSGRDOM\SynthGen Approvers`). Members of a group listed under
  `approver_groups` in the locked safety settings count as approvers, in addition to the named `approvers`. In YAML write a
  Windows group in single quotes, `'WSGRDOM\SynthGen Approvers'`, or with a doubled backslash in double quotes.
- **`--display-name-header` / `SYNTHGEN_DISPLAY_NAME_HEADER`** (hosted only) names the header that carries the person's
  preferred name, percent-encoded UTF-8, as LocalAppProxy sends it when its `DisplayNameHeader` is set for this app. The top
  bar then shows the name, with the account name on hover. It is display only: drafts, approvals, run history and folders
  keep using the account name, and the name is never logged, stored or sent to the AI assistant. Without the option, or when
  the proxy sends no name, the top bar shows the account name.
- **Trust.** The app believes the user and groups headers, so anyone who can reach the container directly can claim to be anyone,
  including an approver. Keep the port on `127.0.0.1` and check from another machine that the container's port does not answer.
- **Leaving a group** takes effect when the person's Windows sign-in is next renewed, because the proxy reads the groups from
  the sign-in. The app itself follows whatever the proxy sends on each request.

- **`127.0.0.1:` in `-p` matters.** Without it Docker publishes the port to your whole network. With
  it only your own machine can reach the app. The app also refuses requests that are not addressed to
  `127.0.0.1`/`localhost` on its own port, and requires a per-session token for every change.
- **To use a different port,** change the app and the mapping together:
  `-p 127.0.0.1:9000:9000 ... synthgen:1.0.0 ui --host 0.0.0.0 --port 9000 --workspace /workspace`.
- **Your work lives in the workspace folder** (`-v` above), not in the container. Projects, drafts, and
  run output stay there when the container stops. The first start copies in the projects shipped with
  the image (the examples, plus any the owner added); it never overwrites yours.
- **A shared drive works too:** use a UNC path for the left side, e.g. `-v "\\server\share\synthgen:/workspace"`.
  Each user's drafts are kept in their own folder so two analysts never overwrite each other.
  (Docker Desktop must be allowed to share that drive; if it is not, run the tool locally instead.)
- **Windows paths:** use quotes, forward slash only on the container side, and a drive Docker Desktop is
  allowed to share (Settings > Resources > File sharing).

### Command-line use of the same image

```powershell
docker run --rm -v "$HOME\SynthDataGen-workspace:/workspace" synthgen:1.0.0 `
  generate /workspace/Billing/config.yaml --out /workspace/Billing/out --format csv,xlsx --force
```

Any `synthgen` command works after the image name. Run with no arguments for the list.

### Loading into the Azure sandbox from the container

Sign-in uses a **device code**: the run output shows a short code and a Microsoft page address; open the
page in your browser on the same laptop, enter the code, and sign in with your firm account. Nothing is
stored in the image or the workspace. Your laptop must be on the firm network (VPN), and the server must be
on the **permitted list** shown on the app's Safety screen. That list is baked into the image by the owner and
cannot be changed from the app, the config, or the command line.

To use a **SQL login** instead (only if the owner set `sql_authentication: true` in the image's safety settings),
pass the login when you start the container: `-e SYNTHGEN_SQL_UID=... -e SYNTHGEN_SQL_PWD=...`, then choose
*SQL login* on the Run screen. Never put them in a Dockerfile, a config, or the workspace.

### Using the Claude API or Azure OpenAI (building text pools only)

A container does not inherit your Windows environment variables. Pass the key when you start it, with no value on the
command line: `-e ANTHROPIC_API_KEY` (and `-e AZURE_OPENAI_ENDPOINT -e AZURE_OPENAI_API_KEY` for Azure). Docker takes the
value from your environment. Without it the Text pools page shows the service as *not ready*. The Model drop-down for the
Claude API is filled by a call to the Claude API with that key (only the key is sent); the container needs the firm's CA
certificates if your network inspects TLS (see above). From Git Bash, put `MSYS_NO_PATHCONV=1` in front of `docker run`.

### Using a local Llama model (building text pools only)

Only `synthgen pool build` ever calls an AI model, and only the owner or approved builders run it. To use
Ollama on your own machine from inside the container, point the pool spec at
`http://host.docker.internal:11434`. The safety settings allow loopback addresses by default and refuse
anything else unless the owner listed it in `ollama_extra_hosts`; `host.docker.internal` must be on that list
for container use, or run `pool build` from a local Python install instead. This path has not been tested live.

### Building on a network that inspects HTTPS

If the build stops with `CERTIFICATE_VERIFY_FAILED: self-signed certificate in certificate chain`, your network
re-signs HTTPS traffic with its own root certificate, which the Linux image does not trust. Export that root (and any
intermediate) certificate as PEM `.crt` files into a folder **outside** the repository (public certificates only, never
keys) and pass it:

```powershell
docker build -t synthgen:dev --build-arg IMAGE_VERSION=dev --build-context certs=$HOME\SynthDataGen-certs .
.\scripts
elease.ps1 -Version 1.0.0 -CertsDir $HOME\SynthDataGen-certs
```

The certificates are trusted during the build and in the finished image (so sign-in from the container works through the
same network). Windows sign-in is not available inside the container (use browser or device-code sign-in), even if the
locked settings allow it. To run the web app on another port, map the same port on both sides and pass `--port`, for
example `-p 127.0.0.1:9000:9000 ... synthgen:dev ui --host 0.0.0.0 --port 9000 --workspace /workspace`; the app refuses
requests whose host or port differs from the one it was started with.

## Releasing a new version

Prerequisites on the owner's machine: Docker Desktop (running), Python with the project's dev extras
(`pip install -e ".[dev,ui,excel,sqlserver]"`), PowerShell, and [Trivy](https://trivy.dev) for the scan (`winget install AquaSecurity.Trivy`, then reopen the terminal so it is on the PATH; the first scan downloads its vulnerability database, about 140 MB).
The build downloads packages from `pypi.org`, the Debian mirrors, and `packages.microsoft.com`; behind a
proxy, configure Docker Desktop's proxy first.

1. Update `version` in `pyproject.toml` if the package changed; make sure `master`/the release branch is
   what you intend to ship and the tests pass.
2. Keep the **safety folder** (leak-check denylist, permitted SQL Servers) in a controlled location
   **outside this repository**: it contains sensitive terms. The script refuses a folder inside the repo.
3. Keep any **projects to ship** (DDL, config, packs, and *approved* text pools with their `approved.yaml`
   registry) in another folder, one subfolder per project, each with a `project.yaml`.
4. Build and package:

   ```powershell
   .\scripts\release.ps1 -Version 1.0.0 -SafetyDir D:\controlled\safety -ProjectsDir D:\controlled\projects
   ```

   This runs the tests, builds `synthgen:1.0.0`, smoke-tests it (ODBC driver present, validate and generate
   work, the web app answers on localhost, the safety folder is read-only to the app user), scans it with
   Trivy, and writes `dist/synthgen-1.0.0.tar`, `dist/synthgen-1.0.0.tar.sha256`, and
   `dist/RELEASE-NOTES-1.0.0.md`.
5. Open the Safety screen of a container from the new image and confirm the denylist fingerprint and permitted
   servers are the ones you intended. Record them in the release notes.
6. Fill in the release notes, then send the three files to users by your normal secure file route (there is no
   registry). Send the checksum by a different route from the tar if you can, so a tampered tar is noticed.

Every run records the image version (`SYNTHGEN_IMAGE_VERSION`) in its audit manifest, so any dataset can be
traced to the release that made it.

## Owner handover notes

- **What is baked in, and where it comes from.** `Dockerfile` has two overridable stages: `safety`
  (default: the package's built-in defaults) and `projects` (default: `examples/`). The release script
  overrides them with your folders. The defaults are only for trials.
- **Safety settings are deployment settings.** They are not in the repo, the config, or the UI. To change
  them, release a new image.
- **Approving text pools.** Pools are built offline (`synthgen pool build`, with credentials from your
  environment, using fabricated seed files only), read and approved with `synthgen pool approve`, and the
  approved file plus `approved.yaml` go into the project folder you ship. An unapproved or altered pool is
  refused at generation time.
- **Adopting analysts' changes.** Analysts export a review bundle from the app. Review the patch, then run
  `synthgen workspace adopt <project> <config> --user <author>` against the shared workspace. The previous
  version is kept beside it.
- **Microsoft ODBC driver licence.** The Dockerfile passes `ACCEPT_EULA=Y` when installing `msodbcsql18`,
  which accepts Microsoft's terms for the driver on the firm's behalf. Confirm that is acceptable before the
  first release. The AI-provider retention agreements are recorded in `docs/ai-providers.md` (owner to fill in).
- **Not yet verified live** (do these once, record results in the release notes): the first image build; the
  Azure sandbox load over VPN with device-code sign-in, including the load-time benchmark; Ollama from the
  container; the loader integration test against a SQL Server container; an analyst trying the app.
- **Updating.** Releases replace the image; workspaces are untouched. Rollback is loading the previous tar.
