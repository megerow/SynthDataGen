import csv
import datetime as dt
import json
import textwrap
from decimal import Decimal
from pathlib import Path

import pytest
import sqlglot

from synthgen.cli import main
from synthgen.config import load_config
from synthgen.engine import generate_dataset
from synthgen.loadplan import InsertStep, LoadPlanError, UpdateStep, plan_load
from synthgen.writers import (
    _csv_field,
    export_dataset,
    format_value,
    sql_literal,
    write_sql,
)

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"


@pytest.fixture(scope="module")
def legal():
    return generate_dataset(load_config(EXAMPLE))


def data_files(directory):
    return sorted(p for p in directory.rglob("*") if p.is_file() and p.name != "manifest.json")


# --- value formatting -------------------------------------------------------------


def test_value_formatting():
    assert format_value(Decimal("1.50")) == "1.50"
    assert format_value(Decimal("1E+2")) == "100"
    assert format_value(dt.date(2020, 2, 29)) == "2020-02-29"
    assert format_value(dt.datetime(2020, 1, 2, 3, 4, 5)) == "2020-01-02 03:04:05"
    assert format_value(7) == "7" and format_value("x") == "x"


def test_csv_null_vs_empty_string_vs_quoting():
    assert _csv_field(None) == ""
    assert _csv_field("") == '""'
    assert _csv_field("plain") == "plain"
    assert _csv_field("a,b") == '"a,b"'
    assert _csv_field('say "hi"') == '"say ""hi"""'
    assert _csv_field("line1\nline2") == '"line1\nline2"'


def test_sql_literals():
    assert sql_literal(None, "INT") == "NULL"
    assert sql_literal(5, "INT") == "5" and sql_literal(1, "BIT") == "1"
    assert sql_literal(Decimal("12.50"), "DECIMAL") == "12.50"
    assert sql_literal(dt.date(2020, 1, 2), "DATE") == "'2020-01-02'"
    assert sql_literal(dt.datetime(2020, 1, 2, 3, 4, 5), "DATETIME2") == "'2020-01-02T03:04:05'"
    assert sql_literal("O'Neil", "NVARCHAR") == "N'O''Neil'"
    assert sql_literal("abc", "UNIQUEIDENTIFIER") == "'abc'"


# --- files --------------------------------------------------------------------------


def test_csv_files_roundtrip_through_a_csv_reader(legal, tmp_path):
    export_dataset(legal, tmp_path, ("csv",))
    with (tmp_path / "csv" / "clients.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == legal.tables["clients"].columns
    assert len(rows) - 1 == len(legal.tables["clients"].rows)
    first = legal.tables["clients"].rows[0]
    assert rows[1][1] == first["client_number"]
    assert not (tmp_path / "csv" / "clients.csv").read_bytes().startswith(b"\xef\xbb\xbf")
    assert b"\r\n" not in (tmp_path / "csv" / "clients.csv").read_bytes()


def test_json_files_are_valid_and_keep_decimals_exact(legal, tmp_path):
    export_dataset(legal, tmp_path, ("json",))
    rows = json.loads((tmp_path / "json" / "time_entries.json").read_text(encoding="utf-8"))
    assert len(rows) == 12000
    assert list(rows[0]) == legal.tables["time_entries"].columns
    original = legal.tables["time_entries"].rows[0]["rate"]
    assert rows[0]["rate"] == format(original, "f") and isinstance(rows[0]["rate"], str)


def test_sql_script_parses_as_tsql_and_has_every_row(legal, tmp_path):
    path = write_sql(legal, tmp_path / "data.sql")
    text = path.read_text(encoding="utf-8")
    statements = [s for s in sqlglot.parse(text, read="tsql") if s is not None]
    inserts = [s for s in statements if s.key == "insert"]
    assert len(inserts) >= 12
    # parents are inserted before children
    assert text.index("INSERT INTO [clients]") < text.index("INSERT INTO [matters]")
    assert text.index("INSERT INTO [matters]") < text.index("INSERT INTO [time_entries]")


def test_schema_files_are_exported_for_both_engines(legal, tmp_path):
    written = export_dataset(legal, tmp_path, ("csv",))
    names = {p.name for p in written}
    assert {"schema.sqlserver.sql", "schema.sqlite.sql"} <= names


def test_unknown_format_is_rejected(legal, tmp_path):
    with pytest.raises(ValueError, match="unknown format"):
        export_dataset(legal, tmp_path, ("xml",))


def test_exports_are_byte_identical_across_runs(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    export_dataset(generate_dataset(load_config(EXAMPLE)), a, ("csv", "json", "sql"))
    export_dataset(generate_dataset(load_config(EXAMPLE)), b, ("csv", "json", "sql"))
    files_a, files_b = data_files(a), data_files(b)
    assert [p.relative_to(a) for p in files_a] == [p.relative_to(b) for p in files_b]
    for pa, pb in zip(files_a, files_b, strict=True):
        assert pa.read_bytes() == pb.read_bytes(), pa.name


def test_a_different_seed_changes_the_files(tmp_path):
    other = load_config(EXAMPLE)
    other.seed += 1
    export_dataset(generate_dataset(load_config(EXAMPLE)), tmp_path / "a", ("csv",))
    export_dataset(generate_dataset(other), tmp_path / "b", ("csv",))
    assert (tmp_path / "a" / "csv" / "clients.csv").read_bytes() != \
        (tmp_path / "b" / "csv" / "clients.csv").read_bytes()


# --- load plan ------------------------------------------------------------------------


def test_load_plan_orders_parents_first_and_batches(legal):
    steps = list(plan_load(legal, batch_size=1000))
    inserts = [s for s in steps if isinstance(s, InsertStep)]
    order = [s.table for s in inserts]
    assert order.index("clients") < order.index("matters") < order.index("time_entries")
    assert max(len(s.rows) for s in inserts) <= 1000
    assert sum(len(s.rows) for s in inserts) == sum(legal.row_counts().values())
    assert not [s for s in steps if isinstance(s, UpdateStep)]


def _cycle_dataset(tmp_path, with_pk=True):
    pk = "PRIMARY KEY" if with_pk else ""
    ddl = f"""
        CREATE TABLE a (id INT NOT NULL {pk}, b_id INT NULL,
            CONSTRAINT fk_a_b FOREIGN KEY (b_id) REFERENCES b (id));
        CREATE TABLE b (id INT NOT NULL PRIMARY KEY, a_id INT NOT NULL,
            CONSTRAINT fk_b_a FOREIGN KEY (a_id) REFERENCES a (id));
        """
    (tmp_path / "s.sql").write_text(textwrap.dedent(ddl), encoding="utf-8")
    (tmp_path / "c.yaml").write_text(
        "version: 1\nseed: 3\nschema: {ddl: s.sql, break_fks: [fk_a_b]}\nvolumes: {a: 4, b: 4}\n",
        encoding="utf-8")
    return generate_dataset(load_config(tmp_path / "c.yaml"))


def test_break_fk_columns_load_as_null_then_get_updated(tmp_path):
    ds = _cycle_dataset(tmp_path)
    steps = list(plan_load(ds))
    a_insert = next(s for s in steps if isinstance(s, InsertStep) and s.table == "a")
    assert all(row[a_insert.columns.index("b_id")] is None for row in a_insert.rows)
    updates = [s for s in steps if isinstance(s, UpdateStep)]
    assert updates and updates[0].set_columns == ("b_id",) and updates[0].key_columns == ("id",)
    assert steps.index(updates[0]) > max(i for i, s in enumerate(steps)
                                         if isinstance(s, InsertStep))
    script = write_sql(ds, tmp_path / "out.sql").read_text(encoding="utf-8")
    assert "UPDATE [a] SET [b_id] =" in script


def test_deferred_key_without_primary_key_is_refused(tmp_path):
    ds = _cycle_dataset(tmp_path, with_pk=False)
    with pytest.raises(LoadPlanError, match="no primary key"):
        list(plan_load(ds))


# --- CLI --------------------------------------------------------------------------------


def test_cli_generate_writes_files_and_manifest(tmp_path, capsys):
    out = tmp_path / "result"
    assert main(["generate", str(EXAMPLE), "--out", str(out), "--format", "csv,json,sql"]) == 0
    text = capsys.readouterr().out
    assert "wrote" in text and "dataset fingerprint" in text
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["validation"]["passed"] is True
    assert manifest["row_counts"]["clients"] == 200
    assert (out / "csv" / "clients.csv").is_file() and (out / "data.sql").is_file()


def test_cli_generate_refuses_a_non_empty_directory_without_force(tmp_path, capsys):
    out = tmp_path / "result"
    out.mkdir()
    (out / "keep.txt").write_text("x", encoding="utf-8")
    assert main(["generate", str(EXAMPLE), "--out", str(out)]) == 1
    assert "not empty" in capsys.readouterr().err
    assert main(["generate", str(EXAMPLE), "--out", str(out), "--force"]) == 0


def test_cli_generate_writes_nothing_when_validation_fails(tmp_path, capsys, monkeypatch):
    deny = tmp_path / "safety"
    deny.mkdir()
    (deny / "denylist.txt").write_text("Brindlemoor\nTarnwick\nHalbrook\nPellrose\n",
                                       encoding="utf-8")
    cfg = tmp_path / "c.yaml"
    cfg.write_text(textwrap.dedent("""\
        version: 1
        seed: 1
        schema: {ddl: s.sql}
        volumes: {t: 3}
        tables: {t: {columns: {name: {generator: constant, value: Tarnwick}}}}
        """), encoding="utf-8")
    (tmp_path / "s.sql").write_text(
        "CREATE TABLE t (id INT NOT NULL PRIMARY KEY, name VARCHAR(20) NOT NULL);")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(deny))
    out = tmp_path / "result"
    assert main(["generate", str(cfg), "--out", str(out)]) == 1
    err = capsys.readouterr().err
    assert "denylist.txt:2" in err and "Tarnwick" not in err
    assert "nothing was written" in err
    assert not out.exists()


def test_cli_validate_and_bad_arguments(tmp_path, capsys):
    assert main(["validate", str(EXAMPLE)]) == 0
    assert capsys.readouterr().out.startswith("PASSED")
    assert main(["generate", str(EXAMPLE), "--format", "xml"]) == 2
    assert main(["generate", str(tmp_path / "missing.yaml")]) == 1


def test_excel_and_other_exports_are_byte_identical_across_runs(legal, tmp_path):
    pytest.importorskip("openpyxl")
    import time

    first = export_dataset(legal, tmp_path / "a", ["csv", "json", "sql", "xlsx"])
    time.sleep(2.1)    # zip headers and document dates would differ if they carried "now"
    second = export_dataset(legal, tmp_path / "b", ["csv", "json", "sql", "xlsx"])
    names = sorted(p.relative_to(tmp_path / "a") for p in (tmp_path / "a").rglob("*")
                   if p.is_file() and p.name != "manifest.json")
    assert names and any(n.suffix == ".xlsx" for n in names)
    for name in names:
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes(), name
    assert first and second
