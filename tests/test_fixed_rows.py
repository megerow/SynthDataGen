"""Fixed rows: the `listed` generator and the table-level `rows:` setting."""

import datetime as dt
import random
import textwrap
from decimal import Decimal
from pathlib import Path

import pytest

from synthgen.config import check_config, load_config
from synthgen.config.presets import apply_preset
from synthgen.engine import generate_dataset
from synthgen.generators import Env, GeneratorError, create_generator
from synthgen.schema.model import Column

SCHEMA = """
CREATE TABLE statuses (
    status_id INT NOT NULL,
    code      VARCHAR(10)   NOT NULL,
    label     NVARCHAR(50)  NOT NULL,
    since     DATE          NULL,
    weight    DECIMAL(5, 2) NULL,
    is_open   BIT           NOT NULL,
    CONSTRAINT pk_statuses PRIMARY KEY (status_id),
    CONSTRAINT uq_statuses_code UNIQUE (code)
);
CREATE TABLE items (
    item_id   INT NOT NULL,
    status_id INT NOT NULL,
    name      NVARCHAR(50) NOT NULL,
    CONSTRAINT pk_items PRIMARY KEY (item_id),
    CONSTRAINT fk_items_status FOREIGN KEY (status_id) REFERENCES statuses (status_id)
);
"""

ROWS = """
      - {code: NEW,    label: New,    since: "2020-01-01", weight: 1.5, is_open: true}
      - {code: ACTIVE, label: Active, since: "2021-06-30", weight: "2.25", is_open: true}
      - {code: CLOSED, label: Closed, is_open: false}
"""


def project(tmp_path: Path, config_body: str) -> Path:
    (tmp_path / "schema.sql").write_text(SCHEMA, encoding="utf-8")
    path = tmp_path / "config.yaml"
    path.write_text("version: 1\nseed: 5\nschema: {ddl: schema.sql}\n"
                    + textwrap.dedent(config_body), encoding="utf-8")
    return path


def fixed_config(extra: str = "", rows: str = ROWS, volumes: str = "volumes: {items: 40}") -> str:
    return f"{volumes}\ntables:\n  statuses:\n    rows:{rows}{extra}\n"


def errors(path: Path) -> list[str]:
    config, issues = check_config(path)
    return [i.message for i in issues if i.severity == "error"]


# --- the generator ---------------------------------------------------------------------------


def make(params, column):
    return create_generator("listed", params, column, Env())


def run(gen, n):
    rng = random.Random(1)
    return [gen.generate(rng, i, {}) for i in range(n)]


def test_listed_gives_row_i_the_ith_value():
    gen = make({"values": ["a", "b", "c"]}, Column("c", "VARCHAR", nullable=False))
    assert run(gen, 3) == ["a", "b", "c"]


def test_listed_does_not_depend_on_the_random_state():
    gen = make({"values": [3, 1, 2]}, Column("c", "INT", nullable=False))
    assert [gen.generate(random.Random(s), 1, {}) for s in (1, 2, 99)] == [1, 1, 1]


def test_listed_converts_values_to_the_column_type():
    assert run(make({"values": ["2020-02-29"]}, Column("c", "DATE", nullable=False)), 1) \
        == [dt.date(2020, 2, 29)]
    assert run(make({"values": ["7", 8]}, Column("c", "INT", nullable=False)), 2) == [7, 8]
    dec = Column("c", "DECIMAL", nullable=False, precision=5, scale=2)
    assert run(make({"values": [1.5, "2.25"]}, dec), 2) == [Decimal("1.50"), Decimal("2.25")]
    assert run(make({"values": [True, False]}, Column("c", "BIT", nullable=False)), 2) \
        in ([True, False], [1, 0])
    assert run(make({"values": [None, "x"]}, Column("c", "VARCHAR", nullable=True)), 2) \
        == [None, "x"]


def test_listed_says_so_when_the_table_has_more_rows_than_values():
    gen = make({"values": ["a", "b"]}, Column("c", "VARCHAR", nullable=False))
    with pytest.raises(GeneratorError, match="2 values.*row 3"):
        gen.generate(random.Random(1), 2, {})


def test_listed_rejects_a_value_that_does_not_fit_the_column():
    with pytest.raises(GeneratorError, match="not-a-date"):
        make({"values": ["not-a-date"]}, Column("c", "DATE", nullable=False))
    with pytest.raises(GeneratorError, match="abc"):
        make({"values": ["abc"]}, Column("c", "INT", nullable=False))


# --- the table-level setting -----------------------------------------------------------------


def test_rows_produce_exactly_those_rows_in_order_and_generate_the_rest(tmp_path):
    config = load_config(project(tmp_path, fixed_config()))
    rows = generate_dataset(config).tables["statuses"].rows
    assert [r["code"] for r in rows] == ["NEW", "ACTIVE", "CLOSED"]
    assert [r["label"] for r in rows] == ["New", "Active", "Closed"]
    assert [r["status_id"] for r in rows] == [1, 2, 3]            # not named: generated as usual
    assert rows[0]["since"] == dt.date(2020, 1, 1) and rows[2]["since"] is None
    assert rows[1]["weight"] == Decimal("2.25") and rows[2]["weight"] is None
    assert [bool(r["is_open"]) for r in rows] == [True, True, False]


def test_the_row_count_comes_from_rows_and_needs_no_volume_entry(tmp_path):
    config = load_config(project(tmp_path, fixed_config()))
    assert config.volume_for("statuses") == 3
    assert config.fixed_rows == {"statuses": 3}
    assert generate_dataset(config).row_counts() == {"statuses": 3, "items": 40}


def test_a_volume_that_matches_is_accepted_and_one_that_does_not_is_an_error(tmp_path):
    ok = project(tmp_path, fixed_config(volumes="volumes: {items: 40, statuses: 3}"))
    assert errors(ok) == []
    bad = project(tmp_path, fixed_config(volumes="volumes: {items: 40, statuses: 9}"))
    assert any("statuses" in m and "3 fixed rows" in m for m in errors(bad))


def test_the_same_fixed_rows_come_out_for_any_seed(tmp_path):
    config = load_config(project(tmp_path, fixed_config()))
    from dataclasses import replace
    one = generate_dataset(config).tables["statuses"].rows
    other = generate_dataset(replace(config, seed=999)).tables["statuses"].rows
    assert [r["code"] for r in one] == [r["code"] for r in other]


@pytest.mark.parametrize("rows, message", [
    ("\n      - {code: NEW, label: New, nope: 1, is_open: true}", "no column 'nope'"),
    ("\n      - {code: NEW, label: New, is_open: true, status_id: 10}", None),   # a key may be set
    ("\n      - just text", "is not of type 'object'"),
    ("\n      - {code: NEW, label: New, since: soon, is_open: true}", "soon"),
    ("\n      - {code: NEW, label: New, weight: lots, is_open: true}", "lots"),
])
def test_bad_rows_are_reported(tmp_path, rows, message):
    found = errors(project(tmp_path, fixed_config(rows=rows)))
    if message is None:
        assert found == []
    else:
        assert any(message in m for m in found), found


def test_a_column_cannot_be_set_in_both_rows_and_columns(tmp_path):
    path = project(tmp_path, fixed_config(
        extra="\n    columns:\n      label: {generator: constant, value: X}"))
    assert any("label" in m and "rows" in m and "columns" in m for m in errors(path))


def test_a_foreign_key_column_cannot_be_set_in_rows(tmp_path):
    body = """
        volumes: {statuses: 3}
        tables:
          items:
            rows:
              - {status_id: 1, name: Widget}
        """
    found = errors(project(tmp_path, body))
    assert any("status_id" in m and "foreign key" in m.lower() for m in found)


def test_an_empty_rows_list_is_an_error(tmp_path):
    assert errors(project(tmp_path, fixed_config(rows=" []")))


def test_errors_carry_a_line_number(tmp_path):
    path = project(tmp_path, fixed_config(
        rows="\n      - {code: NEW, label: New, nope: 1, is_open: true}"))
    _, issues = check_config(path)
    assert any(i.severity == "error" and i.line for i in issues)


# --- presets and edge cases ------------------------------------------------------------------


PRESETS = """
        presets:
          big: {volume_scale: 10}
          small: {volume_scale: 0.01}
        """


def test_scaling_never_changes_a_fixed_table(tmp_path):
    config = load_config(project(tmp_path, fixed_config() + textwrap.dedent(PRESETS)))
    big, _ = apply_preset(config, "big")
    small, _ = apply_preset(config, "small")
    assert big.volume_for("statuses") == 3 and small.volume_for("statuses") == 3
    assert big.volume_for("items") == 400 and small.volume_for("items") == 1
    assert generate_dataset(small).tables["statuses"].rows[1]["code"] == "ACTIVE"


def test_a_preset_cannot_give_a_fixed_table_another_volume(tmp_path):
    body = fixed_config() + "presets:\n  odd: {volumes: {statuses: 9}}\n"
    assert any("odd" in m and "statuses" in m for m in errors(project(tmp_path, body)))


def test_edge_cases_leave_fixed_rows_alone(tmp_path):
    body = fixed_config() + "edge_cases: {rate: 1.0, kinds: [null_value, long_string, unicode]}\n"
    config = load_config(project(tmp_path, body))
    data = generate_dataset(config)
    assert [r["label"] for r in data.tables["statuses"].rows] == ["New", "Active", "Closed"]
    assert sum(n for (table, _c, _k), n in data.edge_cases.items() if table == "items") > 0
    assert not any(table == "statuses" for (table, _c, _k) in data.edge_cases)


# --- the web app and the assistant leave fixed rows alone ------------------------------------


def test_a_settings_edit_in_the_app_keeps_the_rows_intact(tmp_path):
    from synthgen.ui.configedit import apply_ops

    path = project(tmp_path, fixed_config())
    edited = apply_ops(path.read_text(encoding="utf-8"),
                       [{"op": "set", "path": ["volumes", "items"], "value": 25}])
    path.write_text(edited, encoding="utf-8")
    config = load_config(path)
    assert config.volume_for("items") == 25 and config.fixed_rows == {"statuses": 3}
    assert [r["code"] for r in generate_dataset(config).tables["statuses"].rows] \
        == ["NEW", "ACTIVE", "CLOSED"]


def test_the_assistant_counts_columns_named_in_rows_as_configured():
    from types import SimpleNamespace

    from synthgen.assist.hints import _configured

    table = SimpleNamespace(full_name="statuses", name="statuses")
    config = {"tables": {"statuses": {"rows": [{"code": "A", "Label": "x"}, {"code": "B"}]}}}
    assert set(_configured(config, table)) == {"code", "label"}
