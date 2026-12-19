# Updates an installed SynthDataGen to a new release. Run it from a package folder (see
# install.sample.ps1) holding the NEW wheelhouse, and optionally new safety\ and projects\ folders,
# in an ELEVATED PowerShell. The workspace and the settings are not touched. If the new version
# does not start, the previous one is put back.
#requires -RunAsAdministrator
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'lib.sample.ps1')

# ===== EDIT THIS ===============================================================================
$Root = 'D:\apps\SynthDataGen\app'       # the same folder install.sample.ps1 used
# ================================================================================================

$settings   = Read-SynthSettings -Root $Root
$wheelSrc   = Join-Path $PSScriptRoot 'wheelhouse'
$safetySrc  = Join-Path $PSScriptRoot 'safety'
$projectsSrc = Join-Path $PSScriptRoot 'projects'
if (-not (Test-Path (Join-Path $wheelSrc '*.whl'))) { throw "No wheels in $wheelSrc." }
if ((Test-Path $safetySrc) -and (Test-InsideGitRepo -Path $safetySrc)) {
    throw 'The safety folder is inside a git repository. Keep the locked settings outside any repository.'
}

Stop-ScheduledTask -TaskName $settings.taskName -ErrorAction SilentlyContinue

# keep the current wheelhouse (and safety settings) until the new version has proved itself
Remove-Item -Recurse -Force "$Root\wheelhouse.prev", "$Root\safety.prev" -ErrorAction SilentlyContinue
Rename-Item "$Root\wheelhouse" 'wheelhouse.prev'
if (Test-Path $safetySrc) { Copy-Item "$Root\safety" "$Root\safety.prev" -Recurse }

try {
    robocopy $wheelSrc "$Root\wheelhouse" /MIR /NFL /NDL /NJH /NJS | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Copying the wheelhouse failed (robocopy exit code $LASTEXITCODE)." }
    Install-SynthPackages -Root $Root
    if (Test-Path $safetySrc) {
        robocopy $safetySrc "$Root\safety" /MIR /NFL /NDL /NJH /NJS | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "Copying the safety settings failed (robocopy exit code $LASTEXITCODE)." }
    }
    if (Test-Path $projectsSrc) {
        robocopy $projectsSrc "$Root\projects" /MIR /NFL /NDL /NJH /NJS | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "Copying the projects failed (robocopy exit code $LASTEXITCODE)." }
    }
    Set-SynthPermissions -Root $Root -Workspace $settings.workspace
    Start-ScheduledTask -TaskName $settings.taskName
    if (-not (Test-SynthApp -Settings $settings)) { throw 'The new version did not answer in time.' }
    Write-Host 'Updated. The previous wheelhouse is kept in wheelhouse.prev until the next update.'
} catch {
    Write-Warning "Update failed: $($_.Exception.Message)  Putting the previous version back."
    Show-SynthLogTail -Root $Root
    Stop-ScheduledTask -TaskName $settings.taskName -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force "$Root\wheelhouse" -ErrorAction SilentlyContinue
    Rename-Item "$Root\wheelhouse.prev" 'wheelhouse'
    if (Test-Path "$Root\safety.prev") {
        Remove-Item -Recurse -Force "$Root\safety" -ErrorAction SilentlyContinue
        Rename-Item "$Root\safety.prev" 'safety'
    }
    Install-SynthPackages -Root $Root
    Set-SynthPermissions -Root $Root -Workspace $settings.workspace
    Start-ScheduledTask -TaskName $settings.taskName
    if (Test-SynthApp -Settings $settings) { Write-Host 'The previous version is running again.' }
    else { Write-Warning 'The previous version did not answer either. See docs/native-windows.md, troubleshooting.' }
    exit 1
}
