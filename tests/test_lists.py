import json
import os
import textwrap
from collections import Counter

import pytest

from synthgen import lists
from synthgen.config import check_config, load_config
from synthgen.engine import generate_dataset
from synthgen.safety import load_safety

DDL = "CREATE TABLE people (id INT NOT NULL PRIMARY KEY, title NVARCHAR(30) NOT NULL);"


def project(tmp_path, list_text=None, *, column="title: {generator: choice, values_file: "
            "lists/job_titles.txt}", ddl=DDL, volume=1500, list_name="job_titles.txt"):
    (tmp_path / "s.sql").write_text(ddl, encoding="utf-8")
    if list_text is not None:
        folder = tmp_path / "lists"
        folder.mkdir(exist_ok=True)
        data = list_text if isinstance(list_text, bytes) else list_text.encode("utf-8")
        (folder / list_name).write_bytes(data)
    cfg = tmp_path / "c.yaml"
    cfg.write_text(textwrap.dedent(f"""\
        version: 1
        seed: 4
        schema: {{ddl: s.sql}}
        volumes: {{people: {volume}}}
        tables:
          people:
            columns:
              {column}
        """), encoding="utf-8")
    return cfg


def errors(cfg):
    _config, issues = check_config(cfg)
    return " | ".join(i.message for i in issues if i.severity == "error")


# --- parsing ---------------------------------------------------------------


def test_parse_ignores_comments_and_blank_lines_and_trims():
    entries, weights = lists.parse("# titles\n\n  Partner  \nAssociate\n", "lists/a.txt")
    assert entries == [(3, "Partner"), (4, "Associate")] and weights is None


def test_a_comma_in_a_title_is_kept_but_a_numeric_tail_is_a_weight():
    entries, weights = lists.parse(
        "Vice President, Sales\nAssociate, 30\nParalegal\t20\nCounsel\n", "lists/a.txt")
    assert [v for _, v in entries] == ["Vice President, Sales", "Associate", "Paralegal",
                                       "Counsel"]
    assert weights == [1.0, 30.0, 20.0, 1.0]


@pytest.mark.parametrize(("text", "fragment"), [
    ("", "no values"), ("# only a comment\n", "no values"),
    ("Partner\npartner\n", "repeats line 1"),
    ("Partner, 0\n", "positive"), ("Partner, -3\n", "positive"), ("Partner, nan\n", "positive"),
    (", 5\n", "no value"),
    ("x" * 201 + "\n", "at most 200"),
    ("Part\x01ner\n", "control characters"),
])
def test_bad_lists_are_rejected_with_the_line(text, fragment):
    with pytest.raises(lists.ListError, match=fragment):
        lists.parse(text, "lists/a.txt")


def test_too_many_values():
    text = "\n".join(f"Title {i}" for i in range(lists.MAX_VALUES + 1))
    with pytest.raises(lists.ListError, match="at most"):
        lists.parse(text, "lists/a.txt")


def test_decode_limits_and_bom():
    assert lists.decode("\ufeffA\n".encode(), "lists/a.txt") == "A\n"
    with pytest.raises(lists.ListError, match="UTF-8"):
        lists.decode(b"\xff\xfe\xfa", "lists/a.txt")
    with pytest.raises(lists.ListError, match="plain text"):
        lists.decode(b"a\x00b", "lists/a.txt")
    with pytest.raises(lists.ListError, match="KB"):
        lists.decode(b"a" * (lists.MAX_BYTES + 1), "lists/a.txt")


def test_the_leak_check_names_the_line(tmp_path):
    safety = load_safety()
    bad = "x@realcompany.com"
    with pytest.raises(lists.ListError, match="line 2.*safety checks"):
        lists.check_text(f"Partner\n{bad}\n", "lists/a.txt", safety)


# --- the path rule -----------------------------------------------------------


@pytest.mark.parametrize("name", [
    "job_titles.txt", "lists/../x.txt", "lists/sub/x.txt", "/etc/passwd", "lists/x.csv",
    "lists/.hidden", "C:/x.txt", "lists/x.txt\n", "../lists/x.txt", "", None, 5,
])
def test_only_plain_list_names_are_valid(name):
    assert not lists.is_valid_path(name)


def test_resolve_stays_inside_the_lists_folder(tmp_path):
    (tmp_path / "lists").mkdir()
    assert lists.resolve(tmp_path, "lists/a.txt") == tmp_path / "lists" / "a.txt"
    with pytest.raises(lists.ListError, match="lists/<name>.txt"):
        lists.resolve(tmp_path, "lists/../s.sql")


def test_a_link_out_of_the_lists_folder_is_refused(tmp_path):
    (tmp_path / "lists").mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("Partner\n", encoding="utf-8")
    link = tmp_path / "lists" / "a.txt"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("this system does not allow creating symbolic links")
    with pytest.raises(lists.ListError, match="links"):
        lists.resolve(tmp_path, "lists/a.txt")


# --- using a list in a config -----------------------------------------------


def test_choice_draws_only_listed_values_with_weights(tmp_path):
    cfg = project(tmp_path, "Managing Partner, 5\nAssociate, 30\nVice President, Sales\n")
    config = load_config(cfg)
    rows = generate_dataset(config).tables["people"].rows
    counts = Counter(r["title"] for r in rows)
    assert set(counts) == {"Managing Partner", "Associate", "Vice President, Sales"}
    assert counts["Associate"] > counts["Managing Partner"] > counts["Vice President, Sales"]


def test_a_200_title_list_with_equal_odds_and_same_seed_repeats(tmp_path):
    cfg = project(tmp_path, "\n".join(f"Title {i:03d}" for i in range(200)), volume=1000)
    a = generate_dataset(load_config(cfg)).tables["people"].rows
    b = generate_dataset(load_config(cfg)).tables["people"].rows
    assert a == b
    assert len({r["title"] for r in a}) > 150


def test_the_manifest_records_the_list_but_not_its_values(tmp_path):
    cfg = project(tmp_path, "Partner\nAssociate\n")
    config = load_config(cfg)
    described = [p.describe() for p in config.lists.values()]
    assert described == [{"file": "lists/job_titles.txt", "values": 2,
                          "sha256": described[0]["sha256"]}]
    assert "Partner" not in json.dumps(described)


@pytest.mark.parametrize(("column", "fragment"), [
    ("title: {generator: choice, values: [A], values_file: lists/job_titles.txt}", "not both"),
    ("title: {generator: choice}", "values"),
    ("title: {generator: choice, values_file: ../s.sql}", "does not match"),
    ("title: {generator: choice, values_file: /etc/passwd}", "does not match"),
    ("title: {generator: choice, values_file: lists/missing.txt}", "not found"),
])
def test_config_errors(tmp_path, column, fragment):
    cfg = project(tmp_path, "Partner\n", column=column)
    assert fragment in errors(cfg)


def test_values_file_is_for_text_columns(tmp_path):
    ddl = "CREATE TABLE people (id INT NOT NULL PRIMARY KEY, title INT NOT NULL);"
    assert "text columns" in errors(project(tmp_path, "1\n2\n", ddl=ddl))


def test_a_value_longer_than_the_column_is_reported(tmp_path):
    cfg = project(tmp_path, "Partner\n" + "Chief Executive Officer of Everything Worldwide\n")
    assert "longer than column" in errors(cfg)


def test_an_empty_list_fails_the_config(tmp_path):
    assert "no values" in errors(project(tmp_path, "# nothing\n"))


def test_a_blocked_value_fails_the_config(tmp_path):
    assert "safety checks" in errors(project(tmp_path, "Partner\nx@realcompany.com\n"))


def test_inline_choice_is_unchanged(tmp_path):
    cfg = project(tmp_path, None, column="title: {generator: choice, values: [A, B]}")
    rows = generate_dataset(load_config(cfg)).tables["people"].rows
    assert {r["title"] for r in rows} == {"A", "B"}
