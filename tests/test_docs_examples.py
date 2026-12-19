"""Example queries: the header, the checks (read-only, parses, known tables, caps, leak), scope."""

from pathlib import Path

import pytest

from synthgen.docs import examples
from synthgen.docs.examples import ExampleError, check, in_scope, load, split
from synthgen.safety import load_safety
from synthgen.schema import parse_ddl

DDL = """
CREATE TABLE clients (client_id INT NOT NULL PRIMARY KEY, status VARCHAR(20) NOT NULL);
CREATE TABLE PB.Deal (DealID INT NOT NULL PRIMARY KEY, client_id INT NOT NULL);
"""
SCHEMA = parse_ddl(DDL)
GOOD = """-- question: How many active clients are there?
-- dialect: tsql
-- note: Archived clients are left out.
-- proc: usp_count
SELECT COUNT(*) FROM dbo.clients WHERE status = 'active';
"""


def test_split_reads_the_header_and_the_sql():
    fields, sql = split(GOOD)
    assert fields == {"question": "How many active clients are there?", "dialect": "tsql",
                      "note": "Archived clients are left out.", "proc": "usp_count"}
    assert sql == "SELECT COUNT(*) FROM dbo.clients WHERE status = 'active';"


def test_split_ignores_unknown_and_later_comment_lines():
    fields, sql = split("-- question: Q?\n-- author: someone\n\nSELECT 1 -- note: not header\n")
    assert fields == {"question": "Q?"} and sql == "SELECT 1 -- note: not header"


def test_a_good_pair_is_checked_and_its_tables_found():
    ex = check("count_active", GOOD, SCHEMA)
    assert ex.question == "How many active clients are there?" and ex.dialect == "tsql"
    assert ex.tables == ["clients"] and ex.id == "count_active"
    assert ex.extra == {"proc": "usp_count"}


def test_ctes_joins_and_schema_names_resolve():
    sql = ("-- question: Q?\nWITH c AS (SELECT * FROM clients) "
           "SELECT * FROM c JOIN PB.Deal d ON d.client_id = c.client_id")
    assert check("q", sql, SCHEMA).tables == ["clients", "PB.Deal"]


@pytest.mark.parametrize("text, words", [
    ("SELECT 1", "no question"),
    ("-- question: Q?\n", "no SQL"),
    ("-- question: Q?\nSELECT * FROM nowhere", r"does not have \(nowhere\)"),
    ("-- question: Q?\nDELETE FROM clients", "read-only"),
    ("-- question: Q?\nSELECT * INTO copy FROM clients", "read-only"),
    ("-- question: Q?\nSELECT 1; SELECT 2", "exactly one"),
    ("-- question: Q?\nSELEC FROM (", "does not parse"),
    ("-- question: Q?\n-- dialect: oracle\nSELECT 1", "dialect must be"),
    ("-- question: " + "q" * 301 + "\nSELECT 1", "limited to 300"),
    ("-- question: Q?\nSELECT " + "1," * 2100 + "1", "limited to 4000"),
])
def test_bad_pairs_are_refused_with_a_reason(text, words):
    with pytest.raises(ExampleError, match=words):
        check("q", text, SCHEMA)


def test_bad_names_are_refused():
    for name in ("", "-x", "a b", "../x", "x" * 61):
        with pytest.raises(ExampleError, match="name"):
            check(name, GOOD, SCHEMA)


def test_the_leak_check_refuses_a_pair_without_quoting_it():
    text = "-- question: Who is jane.roe@realfirm.com?\nSELECT 1 FROM clients"
    with pytest.raises(ExampleError) as caught:
        check("q", text, SCHEMA, load_safety())
    assert "blocked-terms" in str(caught.value) and "jane" not in str(caught.value)
    check("q", text, SCHEMA)                       # without the check it would pass


def test_sqlite_pairs_with_parameters_parse():
    text = "-- question: Q?\n-- dialect: sqlite\nSELECT * FROM clients WHERE status = :s LIMIT 1"
    assert check("q", text, SCHEMA).dialect == "sqlite"


def test_load_reads_a_folder_reports_problems_and_ids_are_stable(tmp_path):
    folder = tmp_path / "queries"
    folder.mkdir()
    (folder / "b_good.sql").write_text(GOOD, encoding="utf-8")
    (folder / "a_bad.sql").write_text("SELECT 1", encoding="utf-8")
    (folder / "not a pair.sql").write_text(GOOD, encoding="utf-8")       # odd name: skipped
    (folder / "c.txt").write_text(GOOD, encoding="utf-8")                # not .sql: skipped
    found = load(tmp_path, SCHEMA, load_safety())
    assert [e.name for e in found.examples] == ["b_good"]
    assert found.examples[0].sha256 and found.examples[0].id == "b_good"
    assert [(p.name, "question" in p.message) for p in found.problems] == [("a_bad", True)]


def test_a_project_without_queries_has_none(tmp_path):
    assert load(tmp_path, SCHEMA) == examples.ExampleSet([], [])


def test_scope_keeps_pairs_whose_tables_are_all_chosen():
    one = check("one", GOOD, SCHEMA)
    both = check("both", "-- question: Q?\nSELECT * FROM clients c JOIN PB.Deal d "
                         "ON d.client_id = c.client_id", SCHEMA)
    assert in_scope([one, both], ["clients"]) == [one]
    assert in_scope([one, both], ["clients", "PB.Deal"]) == [one, both]


def test_the_legal_example_pairs_are_valid():
    from pathlib import Path

    from synthgen.config import load_config

    example = Path(__file__).parent.parent / "examples" / "legal_schema"
    found = load(example, load_config(example / "config.yaml").schema, load_safety())
    assert found.problems == [] and len(found.examples) == 3
    assert all(e.dialect == "tsql" for e in found.examples)


# --- the writer --------------------------------------------------------------------------------

ALL_PAIRS = sorted(Path(__file__).parent.parent.glob("examples/*/queries/*.sql"))


@pytest.mark.parametrize("path", ALL_PAIRS, ids=lambda p: p.stem)
def test_every_example_pair_is_written_back_byte_for_byte(path):
    text = path.read_text(encoding="utf-8")
    assert examples.render(*examples.split(text)) == text


def test_the_writer_orders_fields_and_drops_empty_ones():
    text = examples.render({"note": "  two\n words ", "dialect": "sqlite", "question": "Q?",
                            "params": ""}, "SELECT 1\r\n")
    assert text == "-- question: Q?\n-- dialect: sqlite\n-- params: \n-- note: two words\n" \
                   "SELECT 1\n"
    assert examples.render({"question": "Q?", "note": ""}, "SELECT 1") == \
        "-- question: Q?\nSELECT 1\n"


def test_the_writer_refuses_what_would_not_read_back():
    with pytest.raises(examples.ExampleError, match="comment line"):
        examples.render({"question": "Q?"}, "-- note: sneaky\nSELECT 1")
    with pytest.raises(examples.ExampleError, match="unknown field"):
        examples.render({"question": "Q?", "author": "x"}, "SELECT 1")
