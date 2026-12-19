import copy
import datetime as dt
import textwrap

import pytest

from synthgen.config import check_config, load_config
from synthgen.engine import generate_dataset
from synthgen.parents import ParentLookup
from synthgen.predicates import PredicateError, compile_predicate, compile_value
from synthgen.validators import validate_rules

DDL = """
CREATE TABLE clients (
    client_id INT NOT NULL PRIMARY KEY,
    opened_on DATE NOT NULL,
    parent_id INT NULL,
    CONSTRAINT fk_clients_parent FOREIGN KEY (parent_id) REFERENCES clients (client_id)
);
CREATE TABLE matters (
    matter_id INT NOT NULL PRIMARY KEY,
    client_id INT NOT NULL,
    opened_on DATE NOT NULL,
    closed_on DATE NULL,
    CONSTRAINT fk_matters_client FOREIGN KEY (client_id) REFERENCES clients (client_id)
);
"""


def project(tmp_path, extra="", client_dates=("2010-01-01", "2020-12-31"),
            matter_dates=("2012-01-01", "2024-12-31")):
    (tmp_path / "s.sql").write_text(textwrap.dedent(DDL), encoding="utf-8")
    c_start, c_end = client_dates
    m_start, m_end = matter_dates
    (tmp_path / "c.yaml").write_text(textwrap.dedent(f"""\
        version: 1
        seed: 4
        schema: {{ddl: s.sql}}
        volumes: {{clients: 60, matters: 300}}
        tables:
          clients:
            columns:
              opened_on:
                {{generator: date_range, start: "{c_start}", end: "{c_end}"}}
          matters:
            columns:
              opened_on:
                {{generator: date_range, start: "{m_start}", end: "{m_end}"}}
              closed_on:
                {{generator: date_range, start: "2012-06-01", end: "2025-06-30",
                 null_rate: 0.3}}
        """) + extra, encoding="utf-8")
    return tmp_path / "c.yaml"


RULE = """
rules:
  - name: matter_after_client
    table: matters
    via: {client: fk_matters_client}
    expression: opened_on >= client.opened_on
"""


def errors(path):
    _, issues = check_config(path)
    return " | ".join(i.message for i in issues if i.severity == "error")


# --- generation honours cross-table rules -------------------------------------------------


def test_every_matter_opens_on_or_after_its_client(tmp_path):
    ds = generate_dataset(load_config(project(tmp_path, RULE)))
    opened = {c["client_id"]: c["opened_on"] for c in ds.tables["clients"].rows}
    assert all(m["opened_on"] >= opened[m["client_id"]] for m in ds.tables["matters"].rows)


def test_without_the_rule_the_same_data_does_violate_it(tmp_path):
    ds = generate_dataset(load_config(project(tmp_path)))
    opened = {c["client_id"]: c["opened_on"] for c in ds.tables["clients"].rows}
    assert any(m["opened_on"] < opened[m["client_id"]] for m in ds.tables["matters"].rows)


def test_self_referencing_alias_reads_the_parent_row_in_the_same_table(tmp_path):
    extra = """
rules:
  - name: child_after_parent
    table: clients
    via: {parent: fk_clients_parent}
    expression: opened_on >= parent.opened_on
"""
    cfg = project(tmp_path, extra + "\n")
    text = cfg.read_text(encoding="utf-8").replace(
        "opened_on: {generator: date_range, start: \"2010-01-01\", end: \"2020-12-31\"}",
        "opened_on: {generator: date_range, start: \"2010-01-01\", end: \"2020-12-31\"}\n"
        "      parent_id: {generator: foreign_key, null_rate: 0.5}", 1)
    cfg.write_text(text, encoding="utf-8")
    ds = generate_dataset(load_config(cfg))
    rows = {c["client_id"]: c for c in ds.tables["clients"].rows}
    with_parent = [c for c in rows.values() if c["parent_id"] is not None]
    assert with_parent
    assert all(c["opened_on"] >= rows[c["parent_id"]]["opened_on"] for c in with_parent)


def test_a_null_parent_key_means_the_rule_cannot_fail(tmp_path):
    lookup_rule = compile_predicate("opened_on >= client.opened_on", ["opened_on"],
                                    {"client": ["opened_on"]})
    row = {"opened_on": dt.date(2020, 1, 1), "client.opened_on": None}
    assert lookup_rule(row) is None  # unknown, so a CHECK-style rule passes


def test_edge_cases_never_break_a_cross_table_rule(tmp_path):
    extra = RULE + "edge_cases: {rate: 0.6, kinds: [boundary_date, null_value]}\n"
    ds = generate_dataset(load_config(project(tmp_path, extra)))
    assert ds.edge_cases  # injection happened
    assert validate_rules(ds) == []


def test_unsatisfiable_cross_table_rule_fails_with_a_clear_message(tmp_path):
    from synthgen.engine import GenerationError

    cfg = project(tmp_path, RULE, client_dates=("2020-01-01", "2020-12-31"),
                  matter_dates=("2010-01-01", "2011-12-31"))
    with pytest.raises(GenerationError, match="matter_after_client"):
        generate_dataset(load_config(cfg))


# --- the post-hoc validator --------------------------------------------------------------


def test_validator_passes_on_clean_data_and_flags_tampering(tmp_path):
    ds = generate_dataset(load_config(project(tmp_path, RULE)))
    assert validate_rules(ds) == []
    bad = copy.deepcopy(ds)
    bad.tables["matters"].rows[7]["opened_on"] = dt.date(1990, 1, 1)
    findings = validate_rules(bad)
    assert len(findings) == 1
    assert findings[0].rows == (8,) and "matter_after_client" in findings[0].message


# --- validate-config ------------------------------------------------------------------------


def test_unknown_foreign_key_in_via_is_reported(tmp_path):
    rule = RULE.replace("fk_matters_client", "fk_nope")
    assert "no named foreign key 'fk_nope'" in errors(project(tmp_path, rule))


def test_unknown_alias_or_parent_column_is_reported(tmp_path):
    assert "client.nope" in errors(project(tmp_path, RULE.replace("client.opened_on",
                                                                  "client.nope")))
    assert "other.opened_on" in errors(project(tmp_path, RULE.replace("client.opened_on",
                                                                      "other.opened_on")))


def test_rule_without_via_cannot_use_qualified_columns(tmp_path):
    rule = RULE.replace("    via: {client: fk_matters_client}\n", "")
    assert "client.opened_on" in errors(project(tmp_path, rule))


def test_valid_cross_table_rule_passes_validation(tmp_path):
    assert errors(project(tmp_path, RULE)) == ""


# --- building blocks ----------------------------------------------------------------------


def test_compile_value_returns_values_and_handles_qualified_names():
    value = compile_value("a.x * 2 + y", ["y"], {"a": ["x"]})
    assert value({"a.x": 3, "y": 4}) == 10
    with pytest.raises(PredicateError, match="unknown column 'b.x'"):
        compile_value("b.x", ["y"], {"a": ["x"]})


def test_parent_lookup_finds_rows_and_ignores_null_keys(tmp_path):
    ds = generate_dataset(load_config(project(tmp_path)))
    schema = ds.config.schema
    lookup = ParentLookup(schema, ds.tables)
    fk = schema.tables["matters"].foreign_keys[0]
    matter = ds.tables["matters"].rows[0]
    parent = lookup.find("matters", fk, matter)
    assert parent["client_id"] == matter["client_id"]
    assert lookup.find("matters", fk, {**matter, "client_id": None}) is None
    assert lookup.find("matters", fk, {**matter, "client_id": 10**9}) is None
