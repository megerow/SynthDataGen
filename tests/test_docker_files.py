"""Static checks on the packaging files. They cannot prove the image builds (that needs Docker);
they guard the properties that matter for safety so an edit cannot quietly break them."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from synthgen.workspace import Workspace

ROOT = Path(__file__).parent.parent
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
RELEASE = (ROOT / "scripts" / "release.ps1").read_text(encoding="utf-8")


def instructions(name):
    return [ln for ln in DOCKERFILE.splitlines() if ln.startswith(name)]


def test_the_image_runs_as_a_non_root_user():
    users = instructions("USER ")
    assert users and users[-1].split()[1] not in {"root", "0"}


def test_no_credentials_are_baked_in():
    env_block = " ".join(instructions("ENV ") + instructions("ARG "))
    assert not re.search(r"(KEY|TOKEN|SECRET|PASSWORD|CLIENT_SECRET)", env_block, re.IGNORECASE)
    assert ".env" in (ROOT / ".dockerignore").read_text(encoding="utf-8")


def test_safety_settings_are_in_a_baked_folder_the_app_cannot_write():
    assert "SYNTHGEN_SAFETY_DIR=/opt/synthgen/safety" in DOCKERFILE
    copy_line = next(ln for ln in DOCKERFILE.splitlines() if "/opt/synthgen/safety" in ln
                     and ln.startswith("COPY"))
    assert "--chown" not in copy_line          # stays owned by root
    assert "FROM scratch AS safety" in DOCKERFILE and "FROM scratch AS projects" in DOCKERFILE


def test_the_port_is_documented_for_localhost_publishing_only():
    docker_doc = (ROOT / "docs" / "docker.md").read_text(encoding="utf-8")
    assert "127.0.0.1:8765:8765" in docker_doc
    assert not re.search(r"-p\s+8765:8765", docker_doc)
    assert not re.search(r"-p\s+0\.0\.0\.0", docker_doc)
    assert "EXPOSE 8765" in DOCKERFILE


def test_the_image_records_its_version_for_the_audit_manifest():
    assert "SYNTHGEN_IMAGE_VERSION=${IMAGE_VERSION}" in DOCKERFILE
    assert "IMAGE_VERSION=$Version" in RELEASE


def test_the_container_starts_the_web_app_with_a_workspace():
    assert 'ENTRYPOINT ["synthgen"]' in DOCKERFILE
    assert '"ui"' in DOCKERFILE and "SYNTHGEN_WORKSPACE=/workspace" in DOCKERFILE
    assert "SYNTHGEN_IN_DOCKER=1" in DOCKERFILE   # makes sign-in use a device code


def test_the_odbc_driver_keeps_the_library_the_purge_would_otherwise_remove():
    """curl/gnupg are purged with --auto-remove after the driver is installed. libgssapi-krb5-2 came
    in with curl and the driver needs it without declaring it, so it must be installed by name."""
    assert "libgssapi-krb5-2" in DOCKERFILE
    install = DOCKERFILE.index("libgssapi-krb5-2")
    assert install < DOCKERFILE.index("--auto-remove"), "install it before the purge"
    assert "libgssapi-krb5-2" in DOCKERFILE.split("--auto-remove")[0].split("apt-get install")[1]


def test_the_release_script_loads_the_odbc_driver_not_merely_lists_it():
    assert "ldd /opt/microsoft/msodbcsql18" in RELEASE and "not found" in RELEASE


def test_the_release_script_checks_everything_it_promises():
    for needed in ("pytest", "docker save", "Get-FileHash", "trivy", "--build-context",
                   "ODBC Driver 18 for SQL Server", "writable by the app user", ".sha256"):
        assert needed in RELEASE, needed
    assert "outside the repository" in RELEASE          # the denylist never lives in the repo
    assert "docs/release-notes-TEMPLATE.md" in RELEASE


def test_release_notes_template_has_the_fields_the_script_fills():
    template = (ROOT / "docs" / "release-notes-TEMPLATE.md").read_text(encoding="utf-8")
    for token in ("{{VERSION}}", "{{DATE}}", "{{SHA256}}", "{{IMAGE_ID}}", "{{TAR}}"):
        assert token in template


@pytest.mark.skipif(shutil.which("pwsh") is None and shutil.which("powershell") is None,
                    reason="PowerShell not available")
def test_the_release_script_parses():
    shell = shutil.which("pwsh") or shutil.which("powershell")
    command = ("$e=$null;$t=$null;[void][System.Management.Automation.Language.Parser]::ParseFile("
               f"'{ROOT / 'scripts' / 'release.ps1'}',[ref]$t,[ref]$e);if($e){{$e;exit 1}}")
    result = subprocess.run([shell, "-NoProfile", "-Command", command], capture_output=True,
                            text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr


# --- seeding a workspace with the projects an image ships -----------------------------------------


def test_shipped_projects_are_copied_once_and_never_overwritten(tmp_path):
    shipped = ROOT / "examples"
    workspace = Workspace(tmp_path / "ws", create=True)
    added = workspace.seed_from(shipped)
    assert set(added) == {"Example-Legal", "Example-Patents", "Example-CashBot"}
    assert {p.name for p in workspace.list_projects()} == {
        "Example-Legal", "Example-Patents", "Example-CashBot"}

    edited = tmp_path / "ws" / "Example-Legal" / "config.yaml"
    edited.write_text(edited.read_text(encoding="utf-8") + "\n# analyst edit\n", encoding="utf-8")
    assert workspace.seed_from(shipped) == []                  # second start adds nothing
    assert "# analyst edit" in edited.read_text(encoding="utf-8")


def test_seeding_skips_folders_that_are_not_projects_or_are_unreadable(tmp_path):
    source = tmp_path / "shipped"
    (source / "notes").mkdir(parents=True)                      # no project.yaml
    (source / "bad").mkdir()
    (source / "bad" / "project.yaml").write_text("name: [unclosed", encoding="utf-8")
    (source / "evil").mkdir()
    (source / "evil" / "project.yaml").write_text("name: ../escape\nddl: s.sql\n", encoding="utf-8")
    workspace = Workspace(tmp_path / "ws", create=True)
    assert workspace.seed_from(source) == []
    assert workspace.seed_from(tmp_path / "does-not-exist") == []
    assert not (tmp_path / "escape").exists()


def test_the_release_scripts_smoke_tests_use_paths_that_exist_in_the_image():
    """The image holds examples/<folder>; a project's display name (Example-Legal) is not a path."""
    import re

    script = (ROOT / "scripts" / "release.ps1").read_text(encoding="utf-8")
    used = set(re.findall(r"/opt/synthgen/projects/([^/\s\"']+)/([^\s\"']+)", script))
    assert used, "the script is expected to smoke-test a shipped project"
    for folder, file in used:
        assert (ROOT / "examples" / folder / file).is_file(), f"{folder}/{file} is not in examples/"


def test_the_shipped_example_manifests_are_valid():
    for folder in ("legal_schema", "patents", "cashbot"):
        manifest = yaml.safe_load((ROOT / "examples" / folder / "project.yaml").read_text())
        assert (ROOT / "examples" / folder / manifest["ddl"]).is_file()
        assert all((ROOT / "examples" / folder / c).is_file() for c in manifest["configs"])
