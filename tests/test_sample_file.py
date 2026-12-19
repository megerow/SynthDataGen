"""The sample_file generator: types, matching a file-name column, and every output path."""

import json
import sqlite3
import zipfile

import pytest

from synthgen import writers
from synthgen.audit import dataset_fingerprint
from synthgen.config import check_config, load_config
from synthgen.engine import GenerationError, generate_dataset
from synthgen.loaders.sqlite import SqliteLoader
from synthgen.samples import describe_bytes, load_library, sniff_type
from synthgen.summary import jsonable
from synthgen.validators import run_validators

DDL = ("CREATE TABLE dbo.Attachment (AttachmentId INT NOT NULL PRIMARY KEY, "
       "FileName NVARCHAR(255) NULL, Content VARBINARY(MAX) NULL);\n")


def project(tmp_path, columns, volume=30, ddl=DDL, seed=7):
    (tmp_path / "s.sql").write_text(ddl, encoding="utf-8")
    (tmp_path / "c.yaml").write_text(
        f"version: 1\nseed: {seed}\nschema: {{ddl: s.sql}}\nvolumes: {{Attachment: {volume}}}\n"
        f"tables:\n  Attachment:\n    columns:\n{columns}", encoding="utf-8")
    return tmp_path / "c.yaml"


FOLLOW = ("      FileName: {generator: filename, extensions: [pdf, xlsx, txt]}\n"
          "      Content: {generator: sample_file, follow: FileName}\n")


def rows(path):
    return generate_dataset(load_config(path)).tables["Attachment"].rows


# --- choosing the type ------------------------------------------------------------------


def test_types_limit_which_files_are_used_and_the_choice_is_repeatable(tmp_path):
    path = project(tmp_path, "      Content: {generator: sample_file, types: [pdf, xlsx]}\n")
    first = rows(path)
    kinds = {sniff_type(r["Content"]) for r in first}
    assert kinds == {"pdf", "xlsx"}
    assert [r["Content"] for r in first] == [r["Content"] for r in rows(path)]


def test_named_samples_can_be_used_instead_of_types(tmp_path):
    path = project(tmp_path, "      Content: {generator: sample_file, samples: [pdf-memo]}\n")
    pdf = load_library(None).get("pdf-memo").data
    assert all(r["Content"] == pdf for r in rows(path))


def test_tags_limit_which_files_are_used(tmp_path):
    path = project(tmp_path, "      Content: {generator: sample_file, tags: [notice]}\n")
    library = load_library(None)
    notices = {s.data for s in library.samples.values() if "notice" in s.tags}
    assert {r["Content"] for r in rows(path)} <= notices


def test_an_unknown_tag_is_reported_when_the_config_is_loaded(tmp_path):
    config, issues = check_config(project(
        tmp_path, "      Content: {generator: sample_file, tags: [nonesuch]}\n"))
    assert config is None and any("no sample has the tag nonesuch" in str(i) for i in issues)


def test_a_project_folder_sample_is_chosen_by_the_project_tag(tmp_path):
    import hashlib
    data = b"An invented project note.\n"
    folder = tmp_path / "samples"
    folder.mkdir()
    (folder / "proj-note.txt").write_bytes(data)
    (folder / "manifest.json").write_text(json.dumps({"samples": [
        {"name": "proj-note", "type": "txt", "file": "proj-note.txt",
         "sha256": hashlib.sha256(data).hexdigest()}]}), encoding="utf-8")
    path = project(tmp_path, "      Content: {generator: sample_file, tags: [project]}\n")
    assert {r["Content"] for r in rows(path)} == {data}


def test_every_row_shares_the_samples_bytes_instead_of_copying_them(tmp_path):
    path = project(tmp_path, "      Content: {generator: sample_file, types: [pdf]}\n", volume=50)
    values = [r["Content"] for r in rows(path)]
    assert len({id(v) for v in values}) <= len(load_library(None).of_type("pdf"))


def test_null_rate_leaves_some_files_empty(tmp_path):
    columns = "      Content: {generator: sample_file, types: [pdf], null_rate: 0.5}\n"
    path = project(tmp_path, columns, volume=60)
    values = [r["Content"] for r in rows(path)]
    assert None in values and any(v is not None for v in values)


# --- matching the file name --------------------------------------------------------------


def test_each_file_has_the_type_its_name_says(tmp_path):
    data = rows(project(tmp_path, FOLLOW, volume=60))
    for row in data:
        extension = row["FileName"].rsplit(".", 1)[1]
        assert sniff_type(row["Content"]) == extension or (
            extension == "txt" and sniff_type(row["Content"]) is None
            and row["Content"] in {s.data for s in load_library(None).of_type("txt")}), \
            row["FileName"]
    assert {r["FileName"].rsplit(".", 1)[1] for r in data} == {"pdf", "xlsx", "txt"}


def test_following_works_whatever_order_the_columns_are_declared_in(tmp_path):
    ddl = ("CREATE TABLE dbo.Attachment (AttachmentId INT NOT NULL PRIMARY KEY, "
           "Content VARBINARY(MAX) NULL, FileName NVARCHAR(255) NULL);\n")
    path = project(tmp_path, FOLLOW, ddl=ddl)           # Content comes before FileName in the table
    for row in rows(path):
        assert sniff_type(row["Content"]) == row["FileName"].rsplit(".", 1)[1] \
            or row["FileName"].endswith(".txt")


def test_a_row_without_a_file_name_gets_no_file(tmp_path):
    columns = ("      FileName: {generator: filename, extension: pdf, null_rate: 0.5}\n"
               "      Content: {generator: sample_file, follow: FileName}\n")
    path = project(tmp_path, columns, volume=60)
    for row in rows(path):
        assert (row["Content"] is None) == (row["FileName"] is None)


def test_a_name_with_no_matching_sample_is_a_clear_error(tmp_path):
    path = project(tmp_path, "      FileName: {generator: constant, value: report.xyz}\n"
                   "      Content: {generator: sample_file, follow: FileName}\n", volume=3)
    with pytest.raises(GenerationError, match=r"no xyz sample.*Samples available"):
        rows(path)


# --- checks when the config is loaded ---------------------------------------------------------


@pytest.mark.parametrize(("columns", "message"), [
    ("      Content: {generator: sample_file, types: [mp3]}\n", "mp3"),
    ("      Content: {generator: sample_file, samples: [no-such]}\n", "unknown sample"),
    ("      Content: {generator: sample_file, samples: [pdf]}\n", "put them under `types`"),
    ("      Content: {generator: sample_file, follow: Nope}\n", "unknown column"),
    ("      Content: {generator: sample_file, follow: AttachmentId}\n", "not text"),
    ("      Content: {generator: sample_file, follow: Content}\n", "follow itself"),
    ("      FileName: {generator: filename, extensions: [pdf, msg]}\n"
     "      Content: {generator: sample_file, follow: FileName}\n", "no sample of that type"),
    ("      FileName: {generator: filename, extensions: [pdf, docx]}\n"
     "      Content: {generator: sample_file, follow: FileName, types: [pdf]}\n", ".docx"),
])
def test_bad_sample_settings_are_reported_before_generating(tmp_path, columns, message):
    config, issues = check_config(project(tmp_path, columns))
    assert config is None and any(message in str(i) for i in issues), [str(i) for i in issues]


def test_the_generator_only_fits_binary_columns(tmp_path):
    ddl = "CREATE TABLE dbo.Attachment (AttachmentId INT NOT NULL PRIMARY KEY, " \
          "FileName NVARCHAR(255) NULL, Content NVARCHAR(50) NULL);\n"
    config, issues = check_config(project(
        tmp_path, "      Content: {generator: sample_file, types: [pdf]}\n", ddl=ddl))
    assert config is None and any("cannot fill" in str(i) for i in issues)


def test_a_sample_larger_than_the_column_is_refused_with_advice(tmp_path):
    ddl = "CREATE TABLE dbo.Attachment (AttachmentId INT NOT NULL PRIMARY KEY, " \
          "FileName NVARCHAR(255) NULL, Content VARBINARY(100) NULL);\n"
    path = project(tmp_path, "      Content: {generator: sample_file, types: [pdf]}\n", ddl=ddl)
    with pytest.raises(GenerationError, match="larger than this column holds"):
        rows(path)


def test_a_project_library_sample_is_usable(tmp_path):
    import hashlib

    folder = tmp_path / "samples"
    folder.mkdir()
    (folder / "own.txt").write_bytes(b"An invented project note.\n")
    (folder / "manifest.json").write_text(json.dumps({"samples": [{
        "name": "own-note", "type": "txt", "file": "own.txt",
        "sha256": hashlib.sha256(b"An invented project note.\n").hexdigest()}]}), encoding="utf-8")
    path = project(tmp_path, "      Content: {generator: sample_file, samples: [own-note]}\n")
    assert all(r["Content"] == b"An invented project note.\n" for r in rows(path))


# --- outputs -------------------------------------------------------------------------------


@pytest.fixture()
def dataset(tmp_path):
    return generate_dataset(load_config(project(tmp_path, FOLLOW, volume=12)))


def test_the_checks_pass_and_the_fingerprint_is_stable(dataset, tmp_path):
    assert run_validators(dataset).passed
    again = generate_dataset(load_config(tmp_path / "c.yaml"))
    assert dataset_fingerprint(dataset) == dataset_fingerprint(again)


def test_flat_files_show_a_placeholder_not_the_bytes(dataset, tmp_path):
    csv_path = writers.write_csv(dataset, tmp_path / "csv")[0]
    text = csv_path.read_text(encoding="utf-8")
    assert "bytes>" in text and "%PDF" not in text
    json_path = writers.write_json(dataset, tmp_path / "json")[0]
    parsed = json.loads(json_path.read_text(encoding="utf-8"))
    assert all(r["Content"].startswith("<") for r in parsed)
    writers.write_xlsx(dataset, tmp_path / "d.xlsx")
    import openpyxl

    sheet = openpyxl.load_workbook(tmp_path / "d.xlsx")["Attachment"]
    assert str(sheet.cell(2, 3).value).startswith("<")


def test_the_sql_script_carries_the_bytes_as_hex_up_to_a_limit(dataset, tmp_path, monkeypatch):
    script = writers.write_sql(dataset, tmp_path / "data.sql").read_text(encoding="utf-8")
    assert "0x25504446" in script or "0x504b0304" in script or "0x" in script
    monkeypatch.setattr(writers, "SQL_SCRIPT_MAX_BINARY", 100)
    with pytest.raises(ValueError, match="too much for a .sql script"):
        writers.write_sql(dataset, tmp_path / "again.sql")


def test_a_sqlite_load_stores_the_exact_bytes(dataset, tmp_path):
    db = tmp_path / "dev.db"
    SqliteLoader(db).load(dataset)
    stored = dict(sqlite3.connect(db).execute(
        'SELECT "AttachmentId", "Content" FROM "Attachment"').fetchall())
    for row in dataset.tables["Attachment"].rows:
        assert stored[row["AttachmentId"]] == row["Content"]


def test_a_preview_summary_shows_type_and_size(dataset):
    shown = jsonable(dataset.tables["Attachment"].rows[0]["Content"])
    assert shown == describe_bytes(dataset.tables["Attachment"].rows[0]["Content"])
    assert shown.startswith("<") and "bytes>" in shown


def test_an_excel_zip_download_still_opens(dataset, tmp_path):
    writers.write_xlsx(dataset, tmp_path / "d.xlsx")
    assert zipfile.is_zipfile(tmp_path / "d.xlsx")


# --- suggestions from a schema -------------------------------------------------------------


ATTACHMENT_DDL = (
    "CREATE TABLE dbo.Attachment (AttachmentId INT IDENTITY(1,1) NOT NULL PRIMARY KEY, "
    "FileName NVARCHAR(255) NOT NULL, OriginalBinary VARBINARY(MAX) NULL, "
    "ProcessedName NVARCHAR(255) NULL, ProcessedBinary VARBINARY(MAX) NULL, "
    "Thumb VARBINARY(100) NULL);\n")


def test_a_starter_config_pairs_each_file_column_with_its_file_name(tmp_path):
    from synthgen.scaffold.init import write_starter_config

    ddl = tmp_path / "schema.sql"
    ddl.write_text(ATTACHMENT_DDL, encoding="utf-8")
    config_path = tmp_path / "config.yaml"
    write_starter_config(ddl, config_path, seed=11)
    text = config_path.read_text(encoding="utf-8")
    assert "follow: FileName" in text and "follow: ProcessedName" in text
    assert "Thumb:" not in text            # VARBINARY(100): too small for any sample, left alone
    data = generate_dataset(load_config(config_path)).tables["Attachment"].rows
    assert len(data) > 0
    for row in data:
        if row["OriginalBinary"] is not None:
            assert sniff_type(row["OriginalBinary"]) == row["FileName"].rsplit(".", 1)[1] \
                or row["FileName"].endswith(".txt")
        assert row["Thumb"] is None                  # too small for any sample, left alone


def test_the_report_points_a_not_null_file_column_at_sample_file():
    from synthgen.schema import parse_ddl
    from synthgen.schema.report import build_report

    report = build_report(parse_ddl(
        "CREATE TABLE t (id INT NOT NULL PRIMARY KEY, doc VARBINARY(MAX) NOT NULL);"))
    item = next(i for i in report.items if i.topic == "needs a generator")
    assert "sample_file" in item.advice


def test_the_not_null_default_error_names_the_generator_to_use(tmp_path):
    ddl = ("CREATE TABLE Attachment (AttachmentId INT NOT NULL PRIMARY KEY, "
           "Doc VARBINARY(MAX) NOT NULL);")
    (tmp_path / "s.sql").write_text(ddl, encoding="utf-8")
    (tmp_path / "c.yaml").write_text(
        "version: 1\nseed: 1\nschema: {ddl: s.sql}\nvolumes: {Attachment: 3}\n", encoding="utf-8")
    with pytest.raises(GenerationError, match="sample_file"):
        generate_dataset(load_config(tmp_path / "c.yaml"))
