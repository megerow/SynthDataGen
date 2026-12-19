# Installs SynthDataGen as a native Python app that starts at boot, runs as LOCAL SERVICE, and is
# reached through a reverse proxy (LocalAppProxy). It never runs a Python installer.
#
# Put these files in one folder (the "package") and run this script from it in an ELEVATED
# PowerShell:
#     install.sample.ps1  lib.sample.ps1  start.sample.ps1  update.sample.ps1  uninstall.sample.ps1
#     wheelhouse\   the app and its dependencies as wheels (docs/native-windows.md, "Build the wheelhouse")
#     safety\       the locked safety settings: a folder with safety.yaml (and the denylist), kept OUTSIDE the repo
#     projects\     optional: example projects to offer on first start
#
# Safe to run again: it keeps the Python copy and the virtual environment unless -RefreshPython
# is given, and rewrites the settings from the block below. It never deletes the workspace.
#requires -RunAsAdministrator
[CmdletBinding()]
param(
    [switch]$RefreshPython   # recreate <root>\py and <root>\.venv from $PythonHome
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'lib.sample.ps1')

# ===== EDIT THESE ==============================================================================
$Root       = 'D:\apps\SynthDataGen\app'            # the app's folder; give it its own folder
$Workspace  = 'D:\apps\SynthDataGen\workspace'      # drafts and run output; keep outside $Root
$PythonHome = 'C:\Program Files\Python314'          # a COMPLETE 64-bit Python (python.exe + Lib), copied, never changed
$PublicHost = 'your-host'                           # the host name people use, as the proxy presents it
$BasePath   = '/apps/synthdatagen'                  # the path the proxy serves the app under
$Port       = 18081                                 # loopback port the proxy forwards to
$UserHeader        = 'X-Remote-User'                # header the proxy sets with the signed-in user
$GroupsHeader      = 'X-Remote-Groups'              # '' to ignore groups
$DisplayNameHeader = 'X-Remote-Display-Name'        # '' to show the account name instead
$VersionLabel = 'native'                            # shown in the top bar; '' to hide
$TaskName   = 'SynthDataGen'
# ================================================================================================

$package    = $PSScriptRoot
$wheelSrc   = Join-Path $package 'wheelhouse'
$safetySrc  = Join-Path $package 'safety'
$projectsSrc = Join-Path $package 'projects'

# --- checks ---------------------------------------------------------------------------------------
if (-not (Test-Path (Join-Path $wheelSrc '*.whl'))) { throw "No wheels in $wheelSrc." }
if (-not (Test-Path (Join-Path $safetySrc 'safety.yaml'))) { throw "No safety.yaml in $safetySrc." }
$python = Join-Path $PythonHome 'python.exe'
if (-not (Test-Path $python) -or -not (Test-Path (Join-Path $PythonHome 'Lib\encodings'))) {
    throw "$PythonHome is not a complete Python (it needs python.exe and Lib\encodings)."
}
$info = & $python -c "import struct, sys; print(struct.calcsize('P') * 8, sys.version_info[0], sys.version_info[1])"
$bits, $major, $minor = $info -split ' '
if ($bits -ne '64') { throw "$PythonHome is a $bits-bit Python; a 64-bit one is needed." }
if ([int]$major -ne 3 -or [int]$minor -lt 12) { throw "$PythonHome is Python $major.$minor; 3.12 or newer is needed." }
# Wheels that contain compiled code are built for one Python version (for example cp314). Refuse a
# mismatch now instead of failing later with an unclear error.
$tag = "cp$major$minor"
$wrong = Get-ChildItem $wheelSrc -Filter '*.whl' |
    Where-Object { $_.Name -match '-(cp3\d+)-\1-' -and $Matches[1] -ne $tag }
if ($wrong) { throw "These wheels are for a different Python than $major.$minor ($tag): $($wrong.Name -join ', ')" }
if ($PythonHome.TrimEnd('\') -ieq (Join-Path $Root 'py').TrimEnd('\')) { throw 'PythonHome must be the source of the copy, not <root>\py.' }
if ($Workspace.TrimEnd('\') -like ($Root.TrimEnd('\') + '\*')) { throw 'Keep the workspace outside the app folder.' }
if (Test-InsideGitRepo -Path $safetySrc) { throw 'The safety folder is inside a git repository. Keep the locked settings outside any repository.' }
if (-not [Environment]::GetEnvironmentVariable('ANTHROPIC_API_KEY', 'Machine')) {
    Write-Warning 'ANTHROPIC_API_KEY is not set as a machine-wide environment variable. The app will run, but the AI assistant will say it has no key.'
}

# --- folders --------------------------------------------------------------------------------------
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
foreach ($dir in $Root, "$Root\logs", "$Root\run", $Workspace) { New-Item -ItemType Directory -Force $dir | Out-Null }

# --- Python copy and virtual environment ----------------------------------------------------------
if ($RefreshPython) {
    Remove-Item -Recurse -Force "$Root\py", "$Root\.venv" -ErrorAction SilentlyContinue
}
if (-not (Test-Path "$Root\py\python.exe")) {
    Write-Host 'Copying Python...'
    robocopy $PythonHome "$Root\py" /E /XD site-packages /NFL /NDL /NJH /NJS | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Copying Python failed (robocopy exit code $LASTEXITCODE)." }
}
if (-not (Test-Path "$Root\.venv\Scripts\python.exe")) {
    & "$Root\py\python.exe" -m venv "$Root\.venv"
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the virtual environment.' }
}

# --- app, locked settings, shipped projects -------------------------------------------------------
Write-Host 'Installing the app from the wheelhouse...'
robocopy $wheelSrc "$Root\wheelhouse" /MIR /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Copying the wheelhouse failed (robocopy exit code $LASTEXITCODE)." }
Install-SynthPackages -Root $Root
robocopy $safetySrc "$Root\safety" /MIR /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Copying the safety settings failed (robocopy exit code $LASTEXITCODE)." }
if (Test-Path $projectsSrc) {
    robocopy $projectsSrc "$Root\projects" /MIR /NFL /NDL /NJH /NJS | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Copying the projects failed (robocopy exit code $LASTEXITCODE)." }
}

# --- settings (no secrets) and the start script ---------------------------------------------------
[ordered]@{
    root = $Root; workspace = $Workspace; port = $Port; publicHost = $PublicHost; basePath = $BasePath
    userHeader = $UserHeader; groupsHeader = $GroupsHeader; displayNameHeader = $DisplayNameHeader
    versionLabel = $VersionLabel; taskName = $TaskName
} | ConvertTo-Json | Set-Content (Join-Path $Root 'run\settings.json') -Encoding utf8
Copy-Item (Join-Path $package 'start.sample.ps1') (Join-Path $Root 'run\start-synthdatagen.ps1') -Force

Set-SynthPermissions -Root $Root -Workspace $Workspace

# --- Scheduled Task: at startup, as LOCAL SERVICE, restarted if it stops -------------------------
$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$Root\run\start-synthdatagen.ps1`""
$trigger   = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId 'NT AUTHORITY\LOCAL SERVICE' -LogonType ServiceAccount
$taskSettings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal `
    -Settings $taskSettings -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName

# --- check ----------------------------------------------------------------------------------------
$settings = Read-SynthSettings -Root $Root
if (Test-SynthApp -Settings $settings) {
    Write-Host "SynthDataGen is running on 127.0.0.1:$Port. Open it through the proxy at https://$PublicHost$BasePath/"
    Write-Host 'Last step, by hand: reboot with nobody signed in and check the page loads (docs/native-windows.md).'
} else {
    Show-SynthLogTail -Root $Root
    throw 'The app did not answer in time. See the log above and the troubleshooting section of docs/native-windows.md.'
}
