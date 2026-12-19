# Starts SynthDataGen. install.sample.ps1 copies this file to <root>\run\start-synthdatagen.ps1 and
# the Scheduled Task runs it at boot as LOCAL SERVICE. Settings come from settings.json beside it,
# so there is nothing to edit here. See docs/native-windows.md.
#
# No $ErrorActionPreference = 'Stop' on purpose: in Windows PowerShell 5.1 a program's messages on
# stderr, redirected to the log file, would otherwise be treated as a terminating error.

$settings = Get-Content (Join-Path $PSScriptRoot 'settings.json') -Raw | ConvertFrom-Json
$root = $settings.root
$log  = Join-Path $root 'logs\synthdatagen.log'

# keep the log from growing without limit: one previous log, then start a new one
if ((Test-Path $log) -and (Get-Item $log).Length -gt 10MB) { Move-Item $log "$log.old" -Force }

# The Anthropic key is a machine-wide environment variable. It is read from the registry here (not
# from this process's inherited environment) because Task Scheduler can hold an older copy of the
# environment until it restarts. It is never written or printed anywhere.
$key = [Environment]::GetEnvironmentVariable('ANTHROPIC_API_KEY', 'Machine')
if ($key) { $env:ANTHROPIC_API_KEY = $key }

$env:SYNTHGEN_SAFETY_DIR     = Join-Path $root 'safety'
$env:PYTHONDONTWRITEBYTECODE = '1'
$projects = Join-Path $root 'projects'
if (Test-Path $projects) { $env:SYNTHGEN_SEED_PROJECTS = $projects }
if ($settings.versionLabel) { $env:SYNTHGEN_IMAGE_VERSION = $settings.versionLabel }

$appArgs = @('ui', '--host', '127.0.0.1', '--port', "$($settings.port)", '--no-browser',
             '--workspace', $settings.workspace,
             '--hosted', '--public-host', $settings.publicHost, '--base-path', $settings.basePath,
             '--user-header', $settings.userHeader)
if ($settings.groupsHeader)      { $appArgs += @('--groups-header', $settings.groupsHeader) }
if ($settings.displayNameHeader) { $appArgs += @('--display-name-header', $settings.displayNameHeader) }

& (Join-Path $root '.venv\Scripts\synthgen.exe') @appArgs *>> $log
exit $LASTEXITCODE
