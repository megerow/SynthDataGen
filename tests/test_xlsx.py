import copy
import datetime as dt
import io
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from synthgen import writers
from synthgen.cli import main
from synthgen.config import load_config
from synthgen.engine import generate_dataset
from synthgen.pools.builder import _reject_reason
from synthgen.pools.spec import PoolSpec
from synthgen.writers import export_dataset, sheet_names, write_xlsx

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"


@pytest.fixture(scope="module")
def dataset():
    return generate_dataset(load_config(EXAMPLE))


@pytest.fixture(scope="module")
def workbook(dataset, tmp_path_factory):
    path = write_xlsx(dataset, tmp_path_factory.mktemp("x") / "d.xlsx")
    return load_workbook(path)


def test_one_sheet_per_table_plus_an_about_sheet(workbook, dataset):
    assert workbook.sheetnames[0] == "About"
    assert set(workbook.sheetnames[1:]) == set(dataset.tables)
    about = [[c.value for c in row if c.value is not None]
             for row in workbook["About"].iter_rows()]
    assert "fictional" in about[0][0] and about[1] == ["Seed", dataset.config.seed]
    assert ["clients", "clients", 200] in about


def test_headers_rows_and_freeze_panes(workbook, dataset):
    sheet = workbook["clients"]
    assert [c.value for c in sheet[1]] == dataset.tables["clients"].columns
    assert sheet.max_row == 201 and sheet.freeze_panes == "A2"
    assert not sheet["A1"].font.bold      # the table style makes it bold, white on blue


def test_numbers_and_dates_are_real_cells_and_null_is_empty(workbook, dataset):
    sheet = workbook["time_entries"]
    first = dataset.tables["time_entries"].rows[0]
    row = {c.value: sheet.cell(row=2, column=i + 1).value
           for i, c in enumerate(sheet[1])}
    assert row["time_entry_id"] == first["time_entry_id"]
    assert row["hours"] == pytest.approx(float(first["hours"]))
    assert isinstance(row["work_date"], dt.datetime)
    assert row["work_date"].date() == first["work_date"]
    clients = workbook["clients"]
    closed = [clients.cell(row=r, column=7).value for r in range(2, 202)]
    assert None in closed  # NULL stays an empty cell, not the text "None"


def test_text_that_looks_like_a_formula_stays_text(dataset, tmp_path):
    changed = copy.deepcopy(dataset)
    changed.tables["offices"].rows[0]["city"] = "=HYPERLINK(\"http://example.test\",\"x\")"
    changed.tables["offices"].rows[1]["city"] = "+1+1"
    changed.tables["offices"].rows[2]["city"] = "@SUM(A1)"
    sheet = load_workbook(write_xlsx(changed, tmp_path / "f.xlsx"))["offices"]
    columns = [c.value for c in sheet[1]]
    city = columns.index("city") + 1
    for row in (2, 3, 4):
        cell = sheet.cell(row=row, column=city)
        assert cell.data_type == "s", cell.value
    assert sheet.cell(row=2, column=city).value.startswith("=HYPERLINK")


def test_sheet_names_are_valid_unique_and_at_most_31_characters():
    names = sheet_names(["billing.invoices", "a" * 40, "a" * 41, "bad[name]:x/y\\z?*", "About"])
    values = list(names.values())
    assert len(set(v.lower() for v in values)) == len(values)
    assert all(len(v) <= 31 and not set("[]:*?/\\") & set(v) for v in values)
    assert names["About"] != "About"  # does not collide with the About sheet


def test_a_table_too_big_for_excel_is_refused_with_advice(dataset, tmp_path, monkeypatch):
    monkeypatch.setattr(writers, "XLSX_MAX_ROWS", 100)
    with pytest.raises(ValueError, match="use CSV for .*time_entries"):
        write_xlsx(dataset, tmp_path / "big.xlsx")


def test_xlsx_is_one_of_the_export_formats(dataset, tmp_path):
    files = export_dataset(dataset, tmp_path, ("xlsx",))
    assert (tmp_path / "dataset.xlsx") in files and not (tmp_path / "csv").exists()


def test_cli_can_write_excel_alongside_csv(tmp_path, capsys):
    out = tmp_path / "o"
    assert main(["generate", str(EXAMPLE), "--out", str(out), "--format", "csv,xlsx",
                 "--preset", "demo"]) == 0
    assert (out / "dataset.xlsx").is_file() and (out / "csv" / "clients.csv").is_file()


def test_decimal_values_are_numbers_in_excel(dataset, tmp_path):
    changed = copy.deepcopy(dataset)
    changed.tables["rate_cards"].rows[0]["hourly_rate"] = Decimal("1234.56")
    sheet = load_workbook(write_xlsx(changed, tmp_path / "n.xlsx"))["rate_cards"]
    col = [c.value for c in sheet[1]].index("hourly_rate") + 1
    assert sheet.cell(row=2, column=col).value == pytest.approx(1234.56)


def test_formula_like_pool_items_are_rejected_when_building_pools():
    spec = PoolSpec(name="p", provider="ollama", model="llama3:8b", items=1, instruction="x" * 20,
                    seeds=("a seed",), spec_sha256="0" * 64, seed_sha256="0" * 64, min_length=5)
    for text in ("=1+1 and then some text", "+cmd|' /C calc'!A0 text", "@SUM(A1:A9) text here"):
        assert _reject_reason(text, spec, set()) == "formula_like"
    assert _reject_reason("A perfectly ordinary sentence here.", spec, set()) is None


def test_every_sheet_with_rows_is_an_excel_table_over_all_its_rows(workbook, dataset):
    names = set()
    for name, data in dataset.tables.items():
        sheet = workbook[name] if name in workbook.sheetnames else None
        if sheet is None or not data.rows:
            continue
        assert len(sheet.tables) == 1
        table = next(iter(sheet.tables.values()))
        names.add(table.displayName.lower())
        last = get_column_letter(len(data.columns))
        assert table.ref == f"A1:{last}{len(data.rows) + 1}"
        assert table.tableStyleInfo.name == "TableStyleMedium2"
        assert table.tableStyleInfo.showRowStripes
        assert [c.name for c in table.tableColumns] == list(data.columns)
        assert sheet.freeze_panes == "A2"
        assert sheet.column_dimensions["A"].width >= 8
    assert len(names) == sum(1 for t in dataset.tables.values() if t.rows)   # all different
    assert not workbook["About"].tables


def test_the_dictionary_and_the_run_use_the_same_table_style(workbook):
    from tests.test_docs_render import dictionary

    from synthgen.docs.render import to_xlsx
    from synthgen.xlsxfmt import TABLE_STYLE
    book = load_workbook(io.BytesIO(to_xlsx(dictionary())))
    styles = {t.tableStyleInfo.name for s in book for t in s.tables.values()}
    assert styles == {TABLE_STYLE}


def test_an_empty_sheet_and_a_sheet_with_repeated_headings_stay_plain(dataset, tmp_path):
    changed = copy.deepcopy(dataset)
    first, second = list(changed.tables)[:2]
    changed.tables[first].rows = []
    data = changed.tables[second]
    data.columns = [*data.columns[:-1], data.columns[0].upper()]
    data.rows = [{**row, data.columns[-1]: "x"} for row in data.rows]
    book = load_workbook(write_xlsx(changed, tmp_path / "e.xlsx"))
    assert not book[first].tables and not book[second].tables
    assert book[first].max_row == 1 and book[second].max_row == len(data.rows) + 1


def test_the_same_run_gives_the_same_bytes_with_tables_in_the_file(dataset, tmp_path):
    a = write_xlsx(dataset, tmp_path / "a.xlsx").read_bytes()
    b = write_xlsx(dataset, tmp_path / "b.xlsx").read_bytes()
    assert a == b


def test_widths_are_sized_from_the_content_and_capped(tmp_path):
    from synthgen.xlsxfmt import column_width, headers_ok, table_name
    assert column_width("id", ["1", "2"]) == 8.0
    assert column_width("name", ["x" * 30]) == 33.0
    assert column_width("name", ["x" * 500]) == 60.0
    assert headers_ok(["a", "B"]) and not headers_ok(["a", "A"]) and not headers_ok(["a", ""])
    used: set[str] = set()
    assert table_name("My sheet", used) == "tblMy_sheet"
    assert table_name("my sheet", used) == "tblmy_sheet_2"


def test_table_headings_carry_no_font_of_their_own_so_the_table_style_shows(workbook, dataset):
    name = next(n for n, t in dataset.tables.items() if t.rows)
    sheet = workbook[name]
    head, body = sheet["A1"].font, sheet["A2"].font     # the default font: the style's white shows
    assert (head.b, head.name, head.sz, head.color.theme) == (False, "Calibri", 11.0, 1)
    assert (head.b, head.name, head.sz, head.color.theme) == (body.b, body.name, body.sz,
                                                              body.color.theme)


def test_a_plain_sheet_keeps_bold_headings(dataset, tmp_path):
    changed = copy.deepcopy(dataset)
    first = next(iter(changed.tables))
    changed.tables[first].rows = []
    book = load_workbook(write_xlsx(changed, tmp_path / "p.xlsx"))
    assert book[first]["A1"].font.bold
