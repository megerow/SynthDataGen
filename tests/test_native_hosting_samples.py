"""The native-hosting sample scripts and guide: they parse and keep the spec's promises.

The scripts cannot be run here (they need an elevated session on a Windows host), so these tests
check that they are valid PowerShell and that nothing in them breaks a rule: no Python installer,
no key written or printed, no real names.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SAMPLES_DIR = REPO / "docs" / "native-windows"
GUIDE = REPO / "docs" / "native-windows.md"
SAMPLES = sorted(SAMPLES_DIR.glob("*.sample.ps1"))
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")

# names that must never appear in a sample or the guide (real host, people and accounts)
REAL_NAMES = re.compile(r"azwd|wsgr|m020682|mgerow|adm-m", re.IGNORECASE)


def code_lines(path: Path) -> list[str]:
    """The script's lines without whole-line comments (a comment may name what is forbidden)."""
    return [ln for ln in path.read_text(encoding="utf-8").splitlines()
            if not ln.lstrip().startswith("#")]


def test_all_five_samples_are_present():
    names = {p.name for p in SAMPLES}
    assert names == {"install.sample.ps1", "start.sample.ps1", "update.sample.ps1",
                     "uninstall.sample.ps1", "lib.sample.ps1"}


@pytest.mark.skipif(POWERSHELL is None, reason="PowerShell is not installed")
@pytest.mark.parametrize("script", SAMPLES, ids=lambda p: p.name)
def test_the_script_parses(script):
    parser = "[System.Management.Automation.Language.Parser]"
    command = (
        "$e = $null; $t = $null; "
        f"[void]{parser}::ParseFile('{script}', [ref]$t, [ref]$e); "
        "if ($e.Count) { $e | ForEach-Object "
        "{ \"$($_.Message) (line $($_.Extent.StartLineNumber))\" }; exit 1 }"
    )
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("script", SAMPLES, ids=lambda p: p.name)
def test_the_script_never_runs_a_python_installer_or_msi(script):
    code = "\n".join(code_lines(script))
    assert not re.search(r"msiexec|\.msi\b|python-[\d.]+-amd64|Start-Process[^\n]*python", code,
                         re.IGNORECASE)


@pytest.mark.parametrize("script", SAMPLES, ids=lambda p: p.name)
def test_the_script_never_prints_or_stores_the_api_key(script):
    for line in code_lines(script):
        mentions_key = re.search(r"ANTHROPIC|\$key\b", line, re.IGNORECASE)
        outputs = re.search(r"Write-(Host|Output|Warning|Verbose|Error|Debug)|Out-File|Set-Content|"
                            r"Add-Content|Tee-Object|\|\s*Out-|>>?\s*\$", line)
        if mentions_key and outputs:
            # the one allowed line is the warning that the variable is NOT set (it names the
            # variable, never its value)
            assert "is not set" in line, line


def test_the_start_script_reads_the_key_from_the_machine_scope_and_puts_it_in_the_environment():
    start = (SAMPLES_DIR / "start.sample.ps1").read_text(encoding="utf-8")
    assert "GetEnvironmentVariable('ANTHROPIC_API_KEY', 'Machine')" in start
    assert "$env:ANTHROPIC_API_KEY = $key" in start


def test_the_app_is_started_hosted_and_bound_to_loopback_only():
    start = (SAMPLES_DIR / "start.sample.ps1").read_text(encoding="utf-8")
    assert "'--host', '127.0.0.1'" in start
    assert "'--hosted'" in start
    assert "--groups-header" in start and "--display-name-header" in start


def test_the_install_script_refuses_a_safety_folder_inside_a_repository():
    install = (SAMPLES_DIR / "install.sample.ps1").read_text(encoding="utf-8")
    lib = (SAMPLES_DIR / "lib.sample.ps1").read_text(encoding="utf-8")
    assert "Test-InsideGitRepo -Path $safetySrc" in install
    assert "'.git'" in lib


def test_the_uninstall_script_supports_whatif_and_never_deletes_the_workspace():
    uninstall = (SAMPLES_DIR / "uninstall.sample.ps1").read_text(encoding="utf-8")
    assert "SupportsShouldProcess" in uninstall
    deletions = [ln for ln in code_lines(SAMPLES_DIR / "uninstall.sample.ps1")
                 if "Remove-Item" in ln]
    assert deletions and all("workspace" not in ln.lower() for ln in deletions)
    # the folders it deletes are the ones the install script creates, by name
    folders = ("'py', '.venv', 'wheelhouse', 'wheelhouse.prev', 'safety', 'safety.prev', "
               "'projects', 'run', 'logs'")
    assert folders in uninstall


def test_no_real_names_or_secrets_in_the_samples_or_the_guide():
    for path in [*SAMPLES, GUIDE]:
        text = path.read_text(encoding="utf-8")
        assert not REAL_NAMES.search(text), f"{path.name} names a real host, person or account"
        assert not re.search(r"sk-ant-[A-Za-z0-9_-]{10,}", text), f"{path.name} holds a key"


def test_the_guide_names_every_sample_and_points_back_from_the_docker_guide():
    guide = GUIDE.read_text(encoding="utf-8")
    for script in SAMPLES:
        assert script.name in guide
    assert "native-windows.md" in (REPO / "docs" / "docker.md").read_text(encoding="utf-8")
