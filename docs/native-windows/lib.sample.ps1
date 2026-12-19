# Shared helpers for the SynthDataGen native-hosting samples. Dot-sourced by install, update and
# uninstall; not run on its own. See docs/native-windows.md.

# Well-known account SIDs, so the scripts work on any language of Windows.
$script:Sid = @{
    Administrators = '*S-1-5-32-544'
    System         = '*S-1-5-18'
    LocalService   = '*S-1-5-19'      # NT AUTHORITY\LOCAL SERVICE, the account the app runs as
}

function Read-SynthSettings {
    param([Parameter(Mandatory)][string]$Root)
    $file = Join-Path $Root 'run\settings.json'
    if (-not (Test-Path $file)) { throw "No settings file at $file. Run install.sample.ps1 first." }
    Get-Content $file -Raw | ConvertFrom-Json
}

function Test-InsideGitRepo {
    # True if the folder, or any folder above it, holds a .git entry.
    param([Parameter(Mandatory)][string]$Path)
    $dir = (Resolve-Path $Path).Path
    while ($dir) {
        if (Test-Path (Join-Path $dir '.git')) { return $true }
        $dir = Split-Path $dir -Parent
    }
    return $false
}

function Set-SynthPermissions {
    # The app (LOCAL SERVICE) may read and run everything under the root, and write only to the
    # logs folder and the workspace. Administrators and SYSTEM have full control. Resetting each
    # folder makes it inherit from the root again, so a folder that arrived with its own
    # permissions (copied from elsewhere) cannot lock the app out.
    param([Parameter(Mandatory)][string]$Root, [Parameter(Mandatory)][string]$Workspace)
    icacls $Root /inheritance:r /grant:r "$($Sid.Administrators):(OI)(CI)F" "$($Sid.System):(OI)(CI)F" `
        "$($Sid.LocalService):(OI)(CI)RX" | Out-Null
    foreach ($name in 'py', '.venv', 'wheelhouse', 'wheelhouse.prev', 'safety', 'projects', 'run', 'logs') {
        $path = Join-Path $Root $name
        if (Test-Path $path) { icacls $path /reset /T /C | Out-Null }
    }
    icacls (Join-Path $Root 'logs') /grant "$($Sid.LocalService):(OI)(CI)M" | Out-Null
    icacls $Workspace /grant "$($Sid.LocalService):(OI)(CI)M" | Out-Null
}

function Test-SynthApp {
    # Asks the app for /api/session on the loopback address the way the proxy would (right Host
    # header, a test identity). True once it answers with a user.
    param([Parameter(Mandatory)]$Settings, [int]$WaitSeconds = 40)
    $url = "http://127.0.0.1:$($Settings.port)/api/session"
    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    while ((Get-Date) -lt $deadline) {
        $reply = & curl.exe -s --max-time 3 -H "Host: $($Settings.publicHost)" `
            -H "$($Settings.userHeader): install-check" $url 2>$null
        if ($LASTEXITCODE -eq 0 -and $reply) {
            try { if ((ConvertFrom-Json $reply).user) { return $true } } catch { }
        }
        Start-Sleep -Seconds 2
    }
    return $false
}

function Show-SynthLogTail {
    param([Parameter(Mandatory)][string]$Root, [int]$Lines = 20)
    $log = Join-Path $Root 'logs\synthdatagen.log'
    Write-Host "--- last $Lines lines of $log (older lines may be from earlier runs) ---"
    if (Test-Path $log) { Get-Content $log -Tail $Lines }
}

function Install-SynthPackages {
    # Installs the app and its dependencies from the wheelhouse only (no internet). The package
    # version is fixed, so synthgen itself is reinstalled by force to pick up new code.
    param([Parameter(Mandatory)][string]$Root)
    $python = Join-Path $Root '.venv\Scripts\python.exe'
    $wheels = Join-Path $Root 'wheelhouse'
    & $python -m pip install --no-index --find-links $wheels 'synthgen[sqlserver,excel,ui]' 'urllib3>=2.8.0'
    if ($LASTEXITCODE -ne 0) { throw 'pip could not install the dependencies from the wheelhouse.' }
    & $python -m pip install --no-index --find-links $wheels --force-reinstall --no-deps synthgen
    if ($LASTEXITCODE -ne 0) { throw 'pip could not reinstall synthgen from the wheelhouse.' }
}
