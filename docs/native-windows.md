# Running SynthDataGen natively on Windows Server (no Docker)

This is the way to run SynthDataGen on a Windows host that has to keep working with nobody signed
in, behind a reverse proxy that signs people in (LocalAppProxy). The app is a normal Python
program started at boot by a Scheduled Task, running as `NT AUTHORITY\LOCAL SERVICE`. Docker
Desktop only works while someone is signed in, which is why this exists; the image in
[docker.md](docker.md) is still a good choice where Docker runs as a real service.

The scripts are **samples**: copy them, edit the settings block at the top, and run them in an
elevated PowerShell. Nothing here builds or packages anything for you.

| File (in `docs/native-windows/`) | What it does |
|---|---|
| `install.sample.ps1` | First install, and re-running it safely |
| `start.sample.ps1` | What the Scheduled Task runs at boot (the install script copies it) |
| `update.sample.ps1` | Moves to a new release; puts the old one back if the new one does not start |
| `uninstall.sample.ps1` | Removes the task and the app; never the workspace |
| `lib.sample.ps1` | Helpers the others share |

## What you need

- A Windows host you administer, and a reverse proxy in front of it that sets the signed-in user
  (and optionally groups and a display name) in request headers. The app binds `127.0.0.1` only,
  so the proxy must forward to a loopback address.
- **A complete 64-bit Python 3.12 or newer** that the install script can copy. "Complete" means a
  folder holding `python.exe` and `Lib\encodings`. It may be a normal all-users install or a copy
  of one. It may live in a user's profile, because the script copies it; the app itself never
  uses the profile copy.
- A machine with internet access and the same Python version, to build the wheelhouse (below).
- The locked safety settings: a folder with `safety.yaml` (and the denylist), kept **outside the
  git repository** like the ones you pass to `release.ps1 -SafetyDir`.
- An Anthropic API key as a machine-wide environment variable, only if the AI assistant is on.

### Why the scripts never run Python's installer

On a locked-down server, Windows Installer (MSI) may be blocked by policy, and the Python
installer, run with a target folder over an existing per-user install of the *same version*,
treats it as the same product: it re-points that install at the new folder and removes files
from the old one. That broke another application's Python on the first install here. So the
install script copies a Python that is already there and nothing else. If you have no Python
anywhere on the host, install one on another machine and copy its folder over.

## Build the wheelhouse

On a machine with internet access, in the repository root, with the Python version the host will
use (the compiled wheels are specific to it, for example `cp314`):

```powershell
py -3.14 -m venv $env:TEMP\wheel-venv
& $env:TEMP\wheel-venv\Scripts\python.exe -m pip wheel --wheel-dir wheelhouse ".[sqlserver,excel,ui]" "urllib3>=2.8.0"
```

Then make one **package folder** and copy it to the host:

```
package\
  install.sample.ps1  lib.sample.ps1  start.sample.ps1  update.sample.ps1  uninstall.sample.ps1
  wheelhouse\     (from above)
  safety\         (your locked settings, from outside the repo)
  projects\       (optional: projects to offer on first start)
```

The host has no internet access in the usual case, so everything it installs comes from this folder.

## Set the API key (once)

```powershell
[Environment]::SetEnvironmentVariable('ANTHROPIC_API_KEY', '<the key>', 'Machine')
```

A machine-wide variable can be read by any process and any signed-in user on the host, so keep
local access to administrators. The scripts never write, store or print it. The start script reads
it from the registry each time it starts, so it takes effect at the next restart of the task
without a reboot.

## Install

1. Edit the settings block at the top of `install.sample.ps1`: `$Root` (the app's own folder),
   `$Workspace` (outside `$Root`), `$PythonHome`, `$PublicHost`, `$BasePath`, `$Port`, and the
   three header names (they must match what the proxy sends).
2. In an elevated PowerShell, in the package folder: `.\install.sample.ps1`
3. It copies Python, creates `.venv`, installs from the wheelhouse, copies the safety settings,
   sets permissions, registers the task `SynthDataGen`, starts it and checks it answers. It ends
   by telling you the address to open.

Re-running it is safe; add `-RefreshPython` to rebuild the Python copy and `.venv`.

What ends up where:

| Path | Purpose | The app may |
|---|---|---|
| `<root>\py`, `<root>\.venv`, `<root>\wheelhouse` | Python copy, packages | read and run |
| `<root>\safety`, `<root>\projects` | locked settings, shipped projects | read only |
| `<root>\run` | `start-synthdatagen.ps1`, `settings.json` (no secrets) | read |
| `<root>\logs` | `synthdatagen.log`, rotated at 10 MB | write |
| `<workspace>` | drafts and run output | write |

## The proxy side

The proxy needs nothing new: forward the app's path to `http://127.0.0.1:<port>` and set the
identity headers the install script was given. The proxy's own documentation covers its settings;
the header names in `settings.json` must match them. Opening `http://127.0.0.1:<port>` in a
browser on the host answers 403 ("only answers requests addressed to itself"): that is the app
refusing requests that did not come through the proxy, and is correct.

## Check it

```powershell
Get-ScheduledTask SynthDataGen | Get-ScheduledTaskInfo | Select-Object LastTaskResult
curl.exe -s -H "Host: <public host>" -H "X-Remote-User: test" http://127.0.0.1:<port>/api/session
```

`LastTaskResult` of `267009` means "still running", which is what you want. Then open the page
through the proxy, and finally **reboot with nobody signed in** and check the page loads again;
that is the test that matters.

## Update

Build a new wheelhouse (above) into a new package folder, copy it over, edit `$Root` in
`update.sample.ps1`, and run it elevated. It stops the app, installs the new wheels, copies new
safety settings and projects if the package has them, and starts and checks the app. If the check
fails it puts the previous wheelhouse and safety settings back and starts the old version. The
previous wheelhouse stays in `wheelhouse.prev` until the next update. The package version is
fixed at `0.1.0`, so the script force-reinstalls the app; the version in the top bar is the
`$VersionLabel` set at install (edit `run\settings.json` to change it, then restart the task).

The copied Python is not updated by Windows Update. To refresh it, put a newer complete Python
in place, rebuild the wheelhouse for that version, and run `install.sample.ps1 -RefreshPython`.

## Roll back or remove

- A failed update rolls itself back. To go back after a good update, restore `wheelhouse.prev`
  by hand, or run the update script from the older package folder.
- `.\uninstall.sample.ps1 -WhatIf` shows what would be removed; without `-WhatIf` it removes the
  task and the app folders. The workspace is never deleted.

## Troubleshooting

These are the problems met on the first install.

| What you see | Cause and fix |
|---|---|
| Log: `did not find executable at 'C:\Users\...\python.exe': Access is denied` | The virtual environment was built from a Python in a user's profile, which the service account cannot read. The install script copies Python into `<root>\py` to avoid this; run it with `-RefreshPython`. |
| Log: `No module named 'encodings'`, or `Could not find platform independent libraries` | The Python copy is incomplete (no `Lib` folder), or the virtual environment was built on one that was. Check `$PythonHome` has `Lib\encodings`, then `-RefreshPython`. |
| Install refuses: wheels for a different Python | The wheelhouse was built with another Python version than `$PythonHome`. Rebuild it with the same one. |
| `LastTaskResult` is `1` and the log ends in an error | Read the end of `<root>\logs\synthdatagen.log`. The log is appended to, so older errors stay above the new lines. |
| The browser on the host gets 403 | Correct: use the proxy's address. Test locally with the `Host` and identity headers shown above. |
| The top bar shows the account name, not a display name | The proxy is not sending the display-name header, or `$DisplayNameHeader` does not match its name. |
| "ANTHROPIC_API_KEY is not set" in the assistant | The machine-wide variable is missing or empty. Set it (above), then `Stop-ScheduledTask` and `Start-ScheduledTask` `SynthDataGen`. |
| Bind error "forbidden by its access permissions" on a port | Windows reserved that port range. Check with `netsh interface ipv4 show excludedportrange protocol=tcp` and pick a port outside it. |
| Installer error 0x80070659 or 1603 | Windows Installer is blocked or failing on this host. Do not use it; see "Why the scripts never run Python's installer". |
