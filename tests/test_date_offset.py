import datetime as dt
import random
import textwrap
from pathlib import Path

import pytest

from synthgen.config import check_config, load_config
from synthgen.distributions import Lognormal
from synthgen.engine import GenerationError, generate_dataset
from synthgen.generators import Env, GeneratorError, create_generator
from synthgen.schema.model import Column

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"
D = dt.date


def gen(params, data_type="DATE", env=None):
    column = Column("target", data_type, nullable=True)
    return create_generator("date_offset", params, column, env or Env())


def draw(generator, row, n=300, seed=1):
    rng = random.Random(seed)
    return [generator.generate(rng, i, row) for i in range(n)]


# --- the generator ------------------------------------------------------------------------


def test_offset_stays_within_the_requested_days():
    values = draw(gen({"from": "start", "min_days": 10, "max_days": 20}), {"start": D(2020, 1, 1)})
    assert all(D(2020, 1, 11) <= v <= D(2020, 1, 21) for v in values)
    assert {v for v in values} == {D(2020, 1, 1) + dt.timedelta(days=d) for d in range(10, 21)}


def test_negative_offsets_place_dates_before_the_source():
    values = draw(gen({"from": "start", "min_days": -30, "max_days": 0}), {"start": D(2020, 6, 1)})
    assert all(D(2020, 5, 2) <= v <= D(2020, 6, 1) for v in values)


def test_null_source_gives_null():
    assert set(draw(gen({"from": "start"}), {"start": None}, n=5)) == {None}


def test_not_after_shrinks_the_range_instead_of_piling_up_on_the_limit():
    values = draw(gen({"from": "start", "min_days": 0, "max_days": 100, "not_after": "2020-01-10"}),
                  {"start": D(2020, 1, 1)}, n=600)
    assert max(values) <= D(2020, 1, 10)
    counts = {v: values.count(v) for v in set(values)}
    assert len(counts) == 10 and max(counts.values()) < 120  # no single-day spike


def test_no_valid_date_returns_null_so_the_row_is_redrawn():
    g = gen({"from": "start", "min_days": 5, "max_days": 50, "not_after": "2020-01-03"})
    assert set(draw(g, {"start": D(2020, 1, 1)}, n=5)) == {None}
    assert set(draw(g, {"start": D(2021, 1, 1)}, n=5)) == {None}  # source already after the limit


def test_datetime_columns_get_a_time_of_day_and_datetime_sources_work():
    g = gen({"from": "start", "min_days": 1, "max_days": 3}, data_type="DATETIME2")
    values = draw(g, {"start": dt.datetime(2020, 1, 1, 13, 30)})
    assert all(isinstance(v, dt.datetime) for v in values)
    assert len({v.time() for v in values}) > 1
    plain = gen({"from": "start", "min_days": 1, "max_days": 3})
    assert all(type(v) is D for v in draw(plain, {"start": dt.datetime(2020, 1, 1, 9)}))


def test_distribution_shapes_the_offset_within_bounds():
    env = Env(distributions={"d": Lognormal(5, 30)})
    g = gen({"from": "start", "min_days": 1, "max_days": 200, "distribution": "d"}, env=env)
    days = sorted((v - D(2020, 1, 1)).days for v in draw(g, {"start": D(2020, 1, 1)}, n=2000))
    assert days[0] >= 1 and days[-1] <= 200
    assert days[1000] < 15  # median near 5, far below the uniform midpoint of 100


def test_alias_source_is_read_from_the_context_key_case_insensitively():
    g = gen({"from": "Client.Opened_On", "min_days": 0, "max_days": 0})
    assert draw(g, {"client.opened_on": D(2019, 5, 5)}, n=2) == [D(2019, 5, 5)] * 2


def test_missing_source_is_a_clear_error_and_bad_parameters_are_rejected():
    with pytest.raises(GeneratorError, match="is not available"):
        draw(gen({"from": "nowhere"}), {"start": D(2020, 1, 1)}, n=1)
    with pytest.raises(GeneratorError, match="min_days"):
        gen({"from": "start", "min_days": 5, "max_days": 1})
    with pytest.raises(GeneratorError, match="unknown distribution"):
        gen({"from": "start", "distribution": "nope"})


# --- in the engine ------------------------------------------------------------------------------

DDL = """
CREATE TABLE clients (client_id INT NOT NULL PRIMARY KEY, opened_on DATE NOT NULL);
CREATE TABLE matters (
    matter_id INT NOT NULL PRIMARY KEY, client_id INT NOT NULL,
    opened_on DATE NOT NULL, closed_on DATE NULL,
    CONSTRAINT fk_m_c FOREIGN KEY (client_id) REFERENCES clients (client_id));
"""


def project(tmp_path, matter_cols, edge=""):
    (tmp_path / "s.sql").write_text(textwrap.dedent(DDL), encoding="utf-8")
    (tmp_path / "c.yaml").write_text(
        "version: 1\nseed: 7\nschema: {ddl: s.sql}\nvolumes: {clients: 30, matters: 200}\n"
        "tables:\n  clients:\n    columns:\n"
        "      opened_on: {generator: date_range, start: '2005-01-01', end: '2015-12-31'}\n"
        "  matters:\n    columns:\n" + textwrap.indent(textwrap.dedent(matter_cols), "      ")
        + edge, encoding="utf-8")
    return tmp_path / "c.yaml"


COLS = """\
opened_on: {generator: date_offset, from: client.opened_on, via: {client: fk_m_c},
            min_days: 0, max_days: 400}
closed_on: {generator: date_offset, from: opened_on, min_days: 30, max_days: 500,
            null_rate: 0.4}
"""


def test_dates_follow_parent_and_own_columns(tmp_path):
    ds = generate_dataset(load_config(project(tmp_path, COLS)))
    opened = {c["client_id"]: c["opened_on"] for c in ds.tables["clients"].rows}
    for m in ds.tables["matters"].rows:
        delta = (m["opened_on"] - opened[m["client_id"]]).days
        assert 0 <= delta <= 400
        if m["closed_on"] is not None:
            assert 30 <= (m["closed_on"] - m["opened_on"]).days <= 500


def test_null_rate_still_applies_to_an_offset_column(tmp_path):
    ds = generate_dataset(load_config(project(tmp_path, COLS)))
    nulls = sum(m["closed_on"] is None for m in ds.tables["matters"].rows)
    assert 50 < nulls < 110  # configured 40% of 200


def test_column_order_does_not_matter_the_source_is_drawn_first(tmp_path):
    reversed_cols = """\
closed_on: {generator: date_offset, from: opened_on, min_days: 1, max_days: 5}
opened_on: {generator: date_offset, from: client.opened_on, via: {client: fk_m_c},
            min_days: 0, max_days: 10}
"""
    ds = generate_dataset(load_config(project(tmp_path, reversed_cols)))
    assert all(1 <= (m["closed_on"] - m["opened_on"]).days <= 5 for m in ds.tables["matters"].rows)


def test_offset_columns_and_their_sources_are_protected_from_edge_cases(tmp_path):
    edge = "edge_cases: {rate: 1.0, kinds: [boundary_date, null_value]}\n"
    ds = generate_dataset(load_config(project(tmp_path, COLS, edge)))
    opened = {c["client_id"]: c["opened_on"] for c in ds.tables["clients"].rows}
    assert all(0 <= (m["opened_on"] - opened[m["client_id"]]).days <= 400
               for m in ds.tables["matters"].rows)
    touched = {(t, c) for (t, c, _) in ds.edge_cases}
    assert ("matters", "opened_on") not in touched and ("clients", "opened_on") not in touched


def test_impossible_offsets_fail_clearly(tmp_path):
    cols = ("opened_on: {generator: date_offset, from: client.opened_on, via: {client: fk_m_c},\n"
            "            min_days: 0, max_days: 10, not_after: '1990-01-01'}\n")
    with pytest.raises(GenerationError, match="matters"):
        generate_dataset(load_config(project(tmp_path, cols)))


def test_cycle_between_offset_columns_is_reported(tmp_path):
    cols = ("opened_on: {generator: date_offset, from: closed_on}\n"
            "closed_on: {generator: date_offset, from: opened_on}\n")
    with pytest.raises(GenerationError, match="cycle"):
        generate_dataset(load_config(project(tmp_path, cols)))


# --- validate-config ---------------------------------------------------------


def errors(path):
    _, issues = check_config(path)
    return " | ".join(i.message for i in issues if i.severity == "error")


@pytest.mark.parametrize(("cols", "expected"), [
    ("closed_on: {generator: date_offset, from: nope}\n", "unknown column 'nope'"),
    ("closed_on: {generator: date_offset, from: closed_on}\n", "cannot be offset from itself"),
    ("closed_on: {generator: date_offset, from: other.opened_on}\n", "`via` does not define"),
    ("closed_on: {generator: date_offset, from: client.nope, via: {client: fk_m_c}}\n",
     "unknown column 'client.nope'"),
    ("closed_on: {generator: date_offset, from: matter_id}\n", "not a date"),
    ("closed_on: {generator: date_offset, from: opened_on, min_days: 9, max_days: 1}\n",
     "min_days must not exceed max_days"),
    ("closed_on: {generator: date_offset, from: client.opened_on, via: {client: fk_nope}}\n",
     "no named foreign key 'fk_nope'"),
    ("matter_id: {generator: date_offset, from: opened_on}\n", "cannot fill"),
])
def test_bad_date_offsets_are_reported(tmp_path, cols, expected):
    base = "opened_on: {generator: date_range, start: '2010-01-01', end: '2011-01-01'}\n"
    path = project(tmp_path, base + cols)
    assert expected in errors(path)


def test_valid_offsets_pass_validation(tmp_path):
    assert errors(project(tmp_path, COLS)) == ""


# --- the shipped example -----------------------------------------------------


@pytest.fixture(scope="module")
def legal():
    return generate_dataset(load_config(EXAMPLE))


def test_example_dates_are_coherent_across_tables(legal):
    t = legal.tables
    client = {r["client_id"]: r for r in t["clients"].rows}
    matter = {r["matter_id"]: r for r in t["matters"].rows}
    assignment = {(r["matter_id"], r["timekeeper_id"]): r for r in t["matter_timekeepers"].rows}
    assert all(m["opened_on"] >= client[m["client_id"]]["opened_on"] for m in matter.values())
    assert all(r["assigned_on"] >= matter[r["matter_id"]]["opened_on"] for r in assignment.values())
    assert all(e["work_date"] >= assignment[(e["matter_id"], e["timekeeper_id"])]["assigned_on"]
               for e in t["time_entries"].rows)
    assert all(i["due_on"] >= i["issued_on"] for i in t["invoices"].rows)
    assert all(c["checked_on"] <= matter[c["matter_id"]]["opened_on"] for c in
               t["conflict_checks"].rows)
