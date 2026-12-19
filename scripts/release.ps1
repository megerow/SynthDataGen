<#
.SYNOPSIS
  Build, check, and package a SynthDataGen image as a versioned .tar with a SHA-256 checksum.

.DESCRIPTION
  1. runs the test suite (unless -SkipTests)
  2. builds the image, baking in the locked safety settings and shipped projects
  3. smoke-tests the image: ODBC driver present, validate + generate work, web app answers on
     localhost, and the baked safety settings are read-only to the app user
  4. scans the image for known vulnerabilities with Trivy (fails if Trivy is missing, unless -SkipScan)
  5. saves the image with `docker save` and writes the checksum and release notes

  The safety folder (the leak-check denylist) holds sensitive terms. Keep it OUTSIDE this
  repository and pass it with -SafetyDir. Without it the image gets only the built-in defaults,
  which is fine for a trial but not for release; the script says so.

.EXAMPLE
  .\scripts\release.ps1 -Version 1.0.0 -SafetyDir D:\controlled\safety -ProjectsDir D:\controlled\projects
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Version,
    [string]$SafetyDir,
    [string]$ProjectsDir,
    [string]$CertsDir,
    [string]$OutDir = "dist",
    [int]$SmokePort = 18765,
    [switch]$SkipTests,
    [switch]$SkipScan
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

if ($Version -notmatch '^\d+\.\d+\.\d+([\-+][0-9A-Za-z.\-]+)?$') {
    throw "Version must look like 1.0.0 (optionally with a -suffix); got '$Version'."
}
$image = "synthgen:$Version"

function Invoke-Native {
    param([string]$Description, [scriptblock]$Command)
    Write-Host "==> $Description"
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "$Description failed (exit code $LASTEXITCODE)." }
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw "Docker is not installed." }
docker info *> $null
if ($LASTEXITCODE -ne 0) { throw "The Docker daemon is not running. Start Docker Desktop and retry." }

if (-not $SkipTests) {
    Invoke-Native "Run the test suite" { python -m pytest -q }
}

$buildArgs = @("build", "--pull", "--tag", $image, "--build-arg", "IMAGE_VERSION=$Version")   # --pull: the newest base image
if ($SafetyDir) {
    if (-not (Test-Path (Join-Path $SafetyDir "safety.yaml"))) { throw "$SafetyDir has no safety.yaml." }
    $repoRoot = (Get-Location).Path
    if ((Resolve-Path $SafetyDir).Path.StartsWith($repoRoot, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Keep the safety folder outside the repository; it holds sensitive terms."
    }
    $buildArgs += @("--build-context", "safety=$SafetyDir")
} else {
    Write-Warning "No -SafetyDir: the image contains only the built-in default safety settings (no client-specific denylist, no permitted SQL Server). Not suitable for release."
}
if ($ProjectsDir) { $buildArgs += @("--build-context", "projects=$ProjectsDir") }
if ($CertsDir) { $buildArgs += @("--build-context", "certs=$CertsDir") }   # a TLS-inspecting network's root certificates
$buildArgs += "."
Invoke-Native "Build $image" { docker @buildArgs }

# --- smoke tests ---------------------------------------------------------------------------------
Invoke-Native "Smoke test: version" { docker run --rm $image --version }
Invoke-Native "Smoke test: SQL Server ODBC driver is installed" {
    docker run --rm --entrypoint python $image -c "import pyodbc,sys; d=pyodbc.drivers(); print(d); sys.exit(0 if 'ODBC Driver 18 for SQL Server' in d else 1)"
}
Invoke-Native "Smoke test: the SQL Server ODBC driver loads (every library it needs is present)" {
    docker run --rm --entrypoint sh $image -c "ldd /opt/microsoft/msodbcsql18/lib64/libmsodbcsql-18.*.so* | grep 'not found' && exit 1 || exit 0"
}
Invoke-Native "Smoke test: validate the shipped example" {
    docker run --rm $image validate /opt/synthgen/projects/legal_schema/config.yaml --preset demo
}
Invoke-Native "Smoke test: generate CSV and Excel" {
    docker run --rm --entrypoint sh $image -c "synthgen generate /opt/synthgen/projects/legal_schema/config.yaml --preset demo --out /tmp/out --format csv,xlsx --force && ls /tmp/out | head -5"
}
Write-Host "==> Smoke test: the app user cannot change the safety settings"
docker run --rm --entrypoint sh $image -c "touch /opt/synthgen/safety/x 2>/dev/null"
if ($LASTEXITCODE -eq 0) { throw "The safety folder is writable by the app user." }

Write-Host "==> Smoke test: the web app answers on localhost"
$name = "synthgen-smoke-$PID"
docker run -d --name $name -p "127.0.0.1:${SmokePort}:${SmokePort}" $image ui --host 0.0.0.0 --port $SmokePort | Out-Null
try {
    $ok = $false
    foreach ($i in 1..30) {
        try {
            $r = Invoke-WebRequest "http://127.0.0.1:$SmokePort/api/session" -UseBasicParsing -TimeoutSec 3
            if ($r.StatusCode -eq 200) { $ok = $true; break }
        } catch { Start-Sleep -Seconds 1 }
    }
    if (-not $ok) { docker logs $name; throw "The web app did not answer." }
} finally {
    docker rm -f $name | Out-Null
}

# --- vulnerability scan --------------------------------------------------------------------------
if ($SkipScan) {
    Write-Warning "Vulnerability scan skipped (-SkipScan). Record why in the release notes."
} elseif (Get-Command trivy -ErrorAction SilentlyContinue) {
    Invoke-Native "Scan $image with Trivy (HIGH and CRITICAL fail the release)" {
        trivy image --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 $image
    }
} else {
    throw "Trivy is not installed, so the image cannot be scanned. Install it, or pass -SkipScan and say so in the release notes."
}

# --- package -------------------------------------------------------------------------------------
New-Item -ItemType Directory -Force $OutDir | Out-Null
$tar = Join-Path $OutDir "synthgen-$Version.tar"
Invoke-Native "Save $image to $tar" { docker save --output $tar $image }
$hash = (Get-FileHash -Algorithm SHA256 $tar).Hash.ToLower()
"$hash  $(Split-Path -Leaf $tar)" | Set-Content -Encoding ascii "$tar.sha256"
$imageId = (docker image inspect $image --format '{{.Id}}')

$template = Get-Content -Raw -Encoding utf8 "docs/release-notes-TEMPLATE.md"   # -Encoding: Windows PowerShell 5.1 would read it as ANSI and garble the dash
$notes = $template.Replace("{{VERSION}}", $Version).Replace("{{DATE}}", (Get-Date -Format "yyyy-MM-dd")).
    Replace("{{SHA256}}", $hash).Replace("{{IMAGE_ID}}", $imageId).
    Replace("{{TAR}}", (Split-Path -Leaf $tar))
$notes | Set-Content -Encoding utf8 (Join-Path $OutDir "RELEASE-NOTES-$Version.md")

Write-Host ""
Write-Host "Done."
Write-Host "  image:     $image ($imageId)"
Write-Host "  package:   $tar"
Write-Host "  checksum:  $tar.sha256"
Write-Host "  notes:     $(Join-Path $OutDir "RELEASE-NOTES-$Version.md") (fill in the changes and the scan result)"
