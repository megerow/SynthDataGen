# Removes the SynthDataGen Scheduled Task and the app's folders. It NEVER deletes the workspace
# (drafts and run output). Try it first with -WhatIf. Run in an ELEVATED PowerShell.
#requires -RunAsAdministrator
[CmdletBinding(SupportsShouldProcess, ConfirmImpact = 'High')]
param()
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'lib.sample.ps1')

# ===== EDIT THIS ===============================================================================
$Root = 'D:\apps\SynthDataGen\app'       # the same folder install.sample.ps1 used
# ================================================================================================

$settings = Read-SynthSettings -Root $Root

if ($PSCmdlet.ShouldProcess($settings.taskName, 'Stop and remove the Scheduled Task')) {
    Stop-ScheduledTask -TaskName $settings.taskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $settings.taskName -Confirm:$false -ErrorAction SilentlyContinue
}

# only the folders the install script created; anything else in the root is left alone
foreach ($name in 'py', '.venv', 'wheelhouse', 'wheelhouse.prev', 'safety', 'safety.prev', 'projects', 'run', 'logs') {
    $path = Join-Path $Root $name
    if ((Test-Path $path) -and $PSCmdlet.ShouldProcess($path, 'Delete')) {
        Remove-Item -Recurse -Force $path
    }
}

# take the app's write access to the workspace away again; the workspace itself stays
if ((Test-Path $settings.workspace) -and
    $PSCmdlet.ShouldProcess($settings.workspace, 'Remove the service account''s write access')) {
    icacls $settings.workspace /remove:g "$($Sid.LocalService)" | Out-Null
}
Write-Host "Done. The workspace at $($settings.workspace) was left in place."
