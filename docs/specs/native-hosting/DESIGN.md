# DESIGN: Native Windows hosting (no Docker)

**PRD:** Pending — no formal PRD yet
**Branch:** feature/native-hosting
**Status:** Draft (scope reduced by the owner: documentation and sample scripts only; API key decided)

## Problem and audience
SynthDataGen can run in a container under Docker Desktop, which only works while someone is
signed in to the server. On a Windows Server VM (the owner's AZWD-SB4) that means the app is down
after a reboot. The owner set up a native Python install that starts at boot, runs as a
low-privilege account and sits behind LocalAppProxy; it works and survives a reboot. This
feature records that setup so it can be repeated or handed over.

The audience is whoever administers a Windows host for SynthDataGen. They read one guide and
copy, edit and run a few sample scripts. Nothing is built or packaged by this feature.

## Goals
- A guide, `docs/native-windows.md`, covering prerequisites, install, verify, reboot test,
  update, rollback, uninstall, the proxy entry, and the problems met on the first install.
- Sample scripts the administrator edits (settings at the top) and runs, elevated:
  install, start (the Scheduled Task runs it), update, uninstall.
- Settings live in one block at the top of each sample; no secrets in any file in the repo.

## Non-goals
- No packaging or build script, no release folder, no manifest. The guide shows the few commands
  that build the offline wheelhouse by hand.
- No change to the app or to LocalAppProxy.
- Scripts never run a Python installer or an MSI.
- Not a replacement for the Docker image or `release.ps1`.
- No Windows Service wrapper (NSSM, WinSW) and no TLS in the app (the proxy terminates TLS).
- No vulnerability scan of the wheelhouse.

## Constraints
- CLAUDE.md data rules: no real client, matter or personnel data, and no real host, user or group
  names in the guide or scripts; use placeholders (`your-host`, `example.com`).
- The generator needs no LLM and no production database connection; unchanged.
- Credentials come from the environment, never from the repo or a config file. The Anthropic key
  is a machine-wide environment variable, `ANTHROPIC_API_KEY`, set by the administrator (decided
  by the owner). No script writes, stores or prints the key; the guide shows how to set it.
- Locked safety settings come from a folder outside the repo, set with `SYNTHGEN_SAFETY_DIR`.
- The first install showed that on a locked-down server the Windows Installer may be blocked by
  policy, and that running Python's installer over an existing per-user install of the same
  version re-points and damages it. The guide says so, and says what to use instead.
- LocalAppProxy forwards only to loopback, so the app binds `127.0.0.1`.

## Architecture
Layout on the host (root and workspace are edited at the top of each script):

```
<root>\
  py\          copy of a complete 64-bit Python home (no site-packages)
  .venv\       virtual environment created from py\, packages installed offline
  wheelhouse\  wheels for the app and its dependencies (built by hand, see the guide)
  safety\      locked safety settings (from outside the repo)
  projects\    shipped example projects (optional)
  run\         start-synthdatagen.ps1
  logs\        the app log, rotated by size
<workspace>\   separate folder, writable by the app
```

Sample scripts in `docs/native-windows/`:
- `install.sample.ps1`: checks, copies the Python home, creates the venv, installs offline,
  sets permissions, writes the start script, registers the Scheduled Task (at startup, as
  LOCAL SERVICE, restart on failure), starts it and checks `/api/session` on loopback.
- `start.sample.ps1`: sets the `SYNTHGEN_*` variables, reads the machine-wide
  `ANTHROPIC_API_KEY` (read from the registry at start, because Task Scheduler can hold an older
  copy of the environment until it restarts), runs `synthgen ui --hosted ...`, appends to the log.
- `update.sample.ps1`: stop, `pip install --force-reinstall --no-deps synthgen` from the new
  wheelhouse, reset permissions, start, verify.
- `uninstall.sample.ps1`: remove the task and the app folders; never the workspace.

Proxy: the existing LocalAppProxy app entry, pointing at `http://127.0.0.1:<port>`, is unchanged.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Deliverable | Guide plus edit-and-run samples | A builder and a packaged release | The owner only wants documentation and samples |
| Run model | Scheduled Task at startup as LOCAL SERVICE | NSSM/WinSW; IIS hosting; a named service account | No third-party binary; no password to store; loopback only |
| Python source | Copy a complete Python home | Run Python's installer; embeddable zip | The installer may be blocked and damaged an existing install; the embeddable zip has no `venv`/`pip` |
| Dependencies | Offline wheelhouse, built by hand | Install from the internet on the host | Hosts often have no internet; the build is three commands |
| Permissions | Reset to inherit from the root after each install or update | Set once | Copied files can arrive with ACLs the service account cannot read |
| Update | `--force-reinstall --no-deps` | Bump the package version | The version is fixed at 0.1.0; changing it is out of scope |

## Risks and open questions
Risks:
- The copied Python is not patched by Windows Update; the guide says how to refresh it.
- The samples cannot be fully tested off a real host. Mitigation: parse and static tests, and a
  checklist for the administrator.
- Application-control software could block `python.exe` run from the app folder; the install
  check prints the log tail on failure.

- A machine-wide environment variable can be read by any process and any signed-in user on the
  host. The guide says so and says to keep the host's local access to administrators.

Decided: the API key is a machine-wide environment variable (owner's choice), not a file.

## Success criteria
- Following the guide on a clean host gives a working app that survives a reboot.
- The samples parse, contain no secrets or real names, and never invoke a Python installer.
- The guide's commands match the samples.
