import json
import zipfile
from pathlib import Path

import pytest
import yaml

from synthgen.cli import main
from synthgen.config import load_config
from synthgen.workspace import (
    Workspace,
    WorkspaceError,
    current_user,
    default_workspace,
    location_problems,
)

EXAMPLES = Path(__file__).parent.parent / "examples"
PATENTS_DDL = EXAMPLES / "patents" / "schema.sql"


@pytest.fixture()
def ws(tmp_path):
    return Workspace(tmp_path / "workspace", create=True)


@pytest.fixture()
def project(ws):
    return ws.create_project("Patents", PATENTS_DDL, description="fictional IP schema")


# --- where a workspace may live ----------------------------


def test_default_workspace_comes_from_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("SYNTHGEN_WORKSPACE", str(tmp_path / "w"))
    assert default_workspace() == tmp_path / "w"


def test_a_workspace_inside_the_tool_source_tree_is_refused():
    repo = Path(__file__).parent.parent
    with pytest.raises(WorkspaceError, match="inside the SynthDataGen source tree"):
        Workspace(repo / "examples" / "my-projects")
    errors, _ = location_problems(repo / "docs")
    assert errors


def test_a_workspace_inside_another_git_repository_only_warns(tmp_path):
    (tmp_path / "other" / ".git").mkdir(parents=True)
    workspace = Workspace(tmp_path / "other" / "projects", create=True)
    assert any("inside a git repository" in w for w in workspace.warnings)


def test_a_plain_location_has_no_warnings(ws):
    assert ws.warnings == []


# --- projects ----------------------------


def test_create_project_copies_the_ddl_and_scaffolds_a_working_config(project):
    assert (project.path / "schema.sql").read_text(encoding="utf-8") == PATENTS_DDL.read_text(
        encoding="utf-8")
    assert load_config(project.config_path()).volume_for("applications") > 0
    manifest = yaml.safe_load((project.path / "project.yaml").read_text(encoding="utf-8"))
    assert manifest["name"] == "Patents" and manifest["configs"] == ["config.yaml"]
    assert manifest["description"] == "fictional IP schema"


def test_projects_are_listed_and_found_by_name(ws, project):
    ws.create_project("Second", PATENTS_DDL)
    assert [p.name for p in ws.list_projects()] == ["Patents", "Second"]
    assert ws.project("Patents").path == project.path
    with pytest.raises(WorkspaceError, match="no project named 'Nope'"):
        ws.project("Nope")


@pytest.mark.parametrize("name", ["../escape", "a/b", "a\\b", "", ".hidden", "x" * 70, "bad:name",
                                  "dots..inside"])
def test_unsafe_project_names_are_refused(ws, name):
    with pytest.raises(WorkspaceError, match="project name"):
        ws.create_project(name, PATENTS_DDL)
    with pytest.raises(WorkspaceError):
        ws.project(name)


def test_creating_over_an_existing_project_or_with_a_bad_ddl_is_refused(ws, project, tmp_path):
    with pytest.raises(WorkspaceError, match="already exists"):
        ws.create_project("Patents", PATENTS_DDL)
    with pytest.raises(WorkspaceError, match="not found"):
        ws.create_project("Other", tmp_path / "missing.sql")
    big = tmp_path / "big.sql"
    big.write_bytes(b"-- x\n" * 1_100_000)
    with pytest.raises(WorkspaceError, match="larger than 5 MB"):
        ws.create_project("Big", big)
    assert not (ws.root / "Big").exists()


def test_a_failed_creation_leaves_nothing_behind(ws, tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("scaffold failed")

    monkeypatch.setattr("synthgen.scaffold.init.write_starter_config", boom)
    with pytest.raises(RuntimeError):
        ws.create_project("Broken", PATENTS_DDL)
    assert not (ws.root / "Broken").exists()


def test_unknown_config_names_are_refused(project):
    with pytest.raises(WorkspaceError, match="not a config of project"):
        project.config_path("../../etc/passwd")
    with pytest.raises(WorkspaceError):
        project.draft_path("alice", "other.yaml")


# --- drafts ----------------------------


def test_a_draft_starts_as_the_shipped_config_and_is_saved_per_user(project):
    shipped = project.config_path().read_text(encoding="utf-8")
    assert project.read_config_text("alice", "config.yaml") == shipped
    edited = shipped.replace("applicants: 25", "applicants: 40")
    assert project.save_draft("alice", "config.yaml", edited) == []
    assert project.read_config_text("alice", "config.yaml") == edited
    assert project.read_config_text("bob", "config.yaml") == shipped      # isolated per user
    assert project.config_path().read_text(encoding="utf-8") == shipped  # shipped untouched
    assert project.list_drafts("alice") == ["config.yaml"] and project.list_drafts("bob") == []


def test_a_draft_with_problems_is_saved_but_reports_them(project):
    problems = project.save_draft("alice", "config.yaml",
                                  project.config_path().read_text(encoding="utf-8")
                                  + "\nunknown_setting: 1\n")
    assert problems and "unknown setting 'unknown_setting'" in problems[0]
    assert project.has_draft("alice", "config.yaml")
    assert not list(project.path.glob(".check-*"))  # scratch files are cleaned up


def test_validation_resolves_relative_paths_like_the_real_config(project):
    assert project.validate_text(project.config_path().read_text(encoding="utf-8")) == []


def test_diff_shows_only_the_change(project):
    text = project.config_path().read_text(encoding="utf-8")
    project.save_draft("alice", "config.yaml", text.replace("applicants: 25", "applicants: 40"))
    diff = project.diff_draft("alice", "config.yaml")
    assert "-  applicants: 25" in diff and "+  applicants: 40" in diff
    removed = [line for line in diff.splitlines() if line.startswith("-") and line[:3] != "---"]
    assert removed == ["-  applicants: 25"] and diff.startswith("--- a/config.yaml")


def test_discarding_a_draft_restores_the_shipped_view(project):
    project.save_draft("alice", "config.yaml", "version: 1\n")
    assert project.discard_draft("alice", "config.yaml") is True
    assert project.discard_draft("alice", "config.yaml") is False
    assert not project.has_draft("alice", "config.yaml")


def test_draft_writes_are_atomic_and_leave_no_temporary_files(project):
    project.save_draft("alice", "config.yaml", project.config_path().read_text(encoding="utf-8"))
    names = [p.name for p in project.drafts_dir("alice").iterdir()]
    # the draft, plus the small file remembering which shared version it began from; no *.tmp
    assert sorted(names) == ["config.yaml", "config.yaml.base-sha256"]


def test_user_names_cannot_escape_the_drafts_folder(project):
    folder = project.drafts_dir("../../evil")
    assert folder.resolve().is_relative_to((project.path / "drafts").resolve())


# --- review bundle and adoption ----------------------------


def test_export_bundle_contains_patch_files_and_a_review_note(project, tmp_path):
    text = project.config_path().read_text(encoding="utf-8")
    project.save_draft("alice", "config.yaml", text.replace("applicants: 25", "applicants: 40"))
    out = project.export_bundle("alice", tmp_path / "review.zip")
    with zipfile.ZipFile(out) as bundle:
        assert set(bundle.namelist()) == {"REVIEW.md", "changes.patch", "manifest.json",
                                          "drafts/config.yaml"}
        assert "+  applicants: 40" in bundle.read("changes.patch").decode()
        manifest = json.loads(bundle.read("manifest.json"))
        review = bundle.read("REVIEW.md").decode()
    assert manifest["author"] == "alice" and manifest["drafts"][0]["changed"] is True
    assert manifest["drafts"][0]["validation_errors"] == []
    assert "workspace adopt Patents" in review and "alice" in review


def test_export_reports_validation_problems_and_needs_a_draft(project, tmp_path):
    with pytest.raises(WorkspaceError, match="has no drafts"):
        project.export_bundle("alice", tmp_path / "x.zip")
    project.save_draft("alice", "config.yaml", "version: 1\nbogus: 1\n")
    with zipfile.ZipFile(project.export_bundle("alice", tmp_path / "x.zip")) as bundle:
        errors = json.loads(bundle.read("manifest.json"))["drafts"][0]["validation_errors"]
    assert errors


def test_adopting_a_draft_backs_up_the_original_and_clears_the_draft(project):
    original = project.config_path().read_text(encoding="utf-8")
    edited = original.replace("applicants: 25", "applicants: 40")
    project.save_draft("alice", "config.yaml", edited)
    backup = project.adopt_draft("alice", "config.yaml")
    assert project.config_path().read_text(encoding="utf-8") == edited
    assert backup.read_text(encoding="utf-8") == original and ".bak-" in backup.name
    assert not project.has_draft("alice", "config.yaml")


def test_a_draft_with_problems_cannot_be_adopted(project):
    project.save_draft("alice", "config.yaml", "version: 1\nbogus: 1\n")
    before = project.config_path().read_text(encoding="utf-8")
    with pytest.raises(WorkspaceError, match="not adopted"):
        project.adopt_draft("alice", "config.yaml")
    assert project.config_path().read_text(encoding="utf-8") == before


# --- CLI ----------------------------


def test_cli_create_list_export_adopt(tmp_path, capsys):
    root = str(tmp_path / "w")
    assert main(["workspace", "--workspace", root, "create-project", "Patents",
                 "--ddl", str(PATENTS_DDL), "--description", "demo"]) == 0
    assert "created" in capsys.readouterr().out
    assert main(["workspace", "--workspace", root, "list"]) == 0
    assert "Patents: config.yaml (demo)" in capsys.readouterr().out

    project = Workspace(Path(root)).project("Patents")
    text = project.config_path().read_text(encoding="utf-8")
    edited = text.replace("applicants: 25", "applicants: 9")
    project.save_draft(current_user(), "config.yaml", edited)
    bundle = tmp_path / "r.zip"
    assert main(["workspace", "--workspace", root, "export", "Patents", "--out", str(bundle)]) == 0
    assert bundle.is_file()
    assert main(["workspace", "--workspace", root, "adopt", "Patents", "config.yaml",
                 "--user", current_user()]) == 0
    assert "applicants: 9" in project.config_path().read_text(encoding="utf-8")


def test_cli_errors_are_clean(tmp_path, capsys):
    root = str(tmp_path / "w")
    assert main(["workspace"]) == 2
    assert main(["workspace", "--workspace", root, "export", "Nope", "--out", "x.zip"]) == 1
    assert "no project named" in capsys.readouterr().err
    repo_path = str(Path(__file__).parent.parent / "examples" / "mine")
    assert main(["workspace", "--workspace", repo_path, "list"]) == 1
    assert "source tree" in capsys.readouterr().err


# --- base of a draft, adoption log ----------------------------


def test_a_draft_remembers_the_shared_version_it_began_from(project):
    text = project.config_path().read_text(encoding="utf-8")
    assert project.base_status("alice", "config.yaml") == "unknown"        # no draft yet
    project.save_draft("alice", "config.yaml", text + "\n# one\n")
    assert project.base_status("alice", "config.yaml") == "same"
    project.save_draft("alice", "config.yaml", text + "\n# two\n")          # editing again keeps it
    assert project.base_status("alice", "config.yaml") == "same"
    project.config_path().write_text(text + "\n# someone else adopted this\n", encoding="utf-8")
    assert project.base_status("alice", "config.yaml") == "changed"
    project.discard_draft("alice", "config.yaml")
    assert not list(project.drafts_dir("alice").glob("*"))                  # nothing left behind


def test_adopting_records_who_adopted_whose_draft_and_keeps_a_backup(project):
    text = project.config_path().read_text(encoding="utf-8")
    project.save_draft("alice", "config.yaml", text + "\n# reviewed change\n")
    backup = project.adopt_draft("alice", "config.yaml", by="bob")
    assert backup.is_file() and "# reviewed change" in project.config_path().read_text("utf-8")
    entry = project.adoptions()[0]
    assert (entry["adopted_by"], entry["draft_of"], entry["base"]) == ("bob", "alice", "same")
    assert entry["backup"] == backup.name and entry["config"] == "config.yaml"
    assert not project.has_draft("alice", "config.yaml")


# --- source identity (schema-context-accuracy) ------------------------------


def test_a_project_has_a_default_source_id(project):
    assert project.source_id == "patents" and project.source_id_is_set is False


@pytest.mark.parametrize("name, expected", [
    ("Example-Legal", "example-legal"), ("Pb", "pb-project"), ("2024 Deals", "p-2024-deals"),
    ("x" * 80, "x" * 62), ("Big Co. (US)", "big-co-us")])
def test_default_source_ids_fit_the_format(name, expected):
    from synthgen.docs.ids import SOURCE_ID, default_source_id
    assert default_source_id(name) == expected and SOURCE_ID.match(expected)


def test_set_source_id_is_checked_and_saved(ws, project):
    updated = ws.set_source_id("Patents", "ip-filings")
    assert updated.source_id == "ip-filings" and updated.source_id_is_set
    assert yaml.safe_load((project.path / "project.yaml").read_text())["source_id"] == "ip-filings"
    with pytest.raises(WorkspaceError, match="3 to 63 characters"):
        ws.set_source_id("Patents", "Bad ID")


def test_two_projects_cannot_share_a_source_id(ws, project):
    ws.create_project("Other", PATENTS_DDL)
    ws.set_source_id("Other", "shared-id")
    with pytest.raises(WorkspaceError, match="already uses the source ID"):
        ws.set_source_id("Patents", "shared-id")
    ws.create_project("Third", PATENTS_DDL)              # default source ID "third"
    with pytest.raises(WorkspaceError, match="'Third' already uses"):
        ws.set_source_id("Patents", "third")
