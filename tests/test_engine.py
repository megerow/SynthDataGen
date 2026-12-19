import datetime as dt
import textwrap
from collections import Counter
from pathlib import Path

import pytest

from synthgen.config import load_config
from synthgen.engine import GenerationError, generate_dataset
from synthgen.rules import RuleSet

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"


@pytest.fixture(scope="module")
def legal():
    config = load_config(EXAMPLE)
    return config, generate_dataset(config)


def build(tmp_path, ddl, body):
    (tmp_path / "s.sql").write_text(textwrap.dedent(ddl), encoding="utf-8")
    cfg = tmp_path / "c.yaml"
    cfg.write_text(textwrap.dedent(body), encoding="utf-8")
    return load_config(cfg)


def values(table, col):
    return [r[col] for r in table.rows]


def test_row_counts_match_volumes(legal):
    config, ds = legal
    assert ds.row_counts() == {t: config.volume_for(t) for t in config.schema.tables}


def test_every_foreign_key_value_exists_in_parent(legal):
    config, ds = legal
    for table in config.schema.tables.values():
        for fk in table.foreign_keys:
            parent = ds.tables[fk.ref_table]
            parent_keys = {tuple(r[c] for c in fk.ref_columns) for r in parent.rows}
            for row in ds.tables[table.full_name].rows:
                key = tuple(row[c] for c in fk.columns)
                if all(v is None for v in key):
                    continue
                assert key in parent_keys, (table.name, fk.name, key)


def test_primary_and_unique_keys_are_unique(legal):
    config, ds = legal
    for table in config.schema.tables.values():
        rows = ds.tables[table.full_name].rows
        for cols in [table.primary_key, *[u.columns for u in table.uniques]]:
            keys = [tuple(r[c] for c in cols) for r in rows]
            assert len(keys) == len(set(keys)), (table.name, cols)


def test_all_ddl_checks_and_config_rules_hold(legal):
    config, ds = legal
    rules = RuleSet.from_config(config)
    for name, table in ds.tables.items():
        for row in table.rows:
            assert rules.failures(name, row) == [], (name, row)


def test_not_null_columns_are_filled_and_lengths_respected(legal):
    config, ds = legal
    for table in config.schema.tables.values():
        for row in ds.tables[table.full_name].rows:
            for col in table.columns:
                v = row[col.name]
                if not col.nullable:
                    assert v is not None, (table.name, col.name)
                if isinstance(v, str) and col.length:
                    assert len(v) <= col.length, (table.name, col.name)


def test_self_reference_points_only_to_earlier_rows(legal):
    _, ds = legal
    rows = ds.tables["clients"].rows
    index = {r["client_id"]: i for i, r in enumerate(rows)}
    parents = [r["parent_client_id"] for r in rows if r["parent_client_id"] is not None]
    assert 0 < len(parents) < len(rows)
    for i, r in enumerate(rows):
        p = r["parent_client_id"]
        if p is not None:
            assert index[p] < i


def test_composite_foreign_key_picks_a_real_pair(legal):
    _, ds = legal
    pairs = {(r["matter_id"], r["timekeeper_id"]) for r in ds.tables["matter_timekeepers"].rows}
    for r in ds.tables["time_entries"].rows:
        assert (r["matter_id"], r["timekeeper_id"]) in pairs


def test_nullable_foreign_key_honours_null_rate(legal):
    _, ds = legal
    col = values(ds.tables["time_entries"], "invoice_line_id")
    share = col.count(None) / len(col)
    # 30% are NULL by configuration; entries whose matter has no invoice line (the `match`
    # condition leaves no candidate) are NULL as well, so the share is at least the rate
    assert 0.27 < share < 0.6


def test_distribution_skews_which_parents_are_popular(legal):
    _, ds = legal
    skewed = Counter(values(ds.tables["matters"], "client_id"))
    spread = Counter(values(ds.tables["matters"], "practice_group_id"))
    # 600 matters over 200 clients averages 3 each; the skew gives a few clients far more
    assert max(skewed.values()) > 15
    # an unweighted key over 8 groups stays close to the mean of 75
    assert max(spread.values()) < 120


def test_same_seed_gives_identical_data_and_other_seed_differs(legal):
    config, ds = legal
    again = generate_dataset(config)
    assert {n: t.rows for n, t in again.tables.items()} == {n: t.rows for n, t in ds.tables.items()}
    other = load_config(EXAMPLE)
    other.seed += 1
    assert generate_dataset(other).tables["clients"].rows != ds.tables["clients"].rows


def test_adding_a_table_does_not_change_existing_tables(tmp_path):
    ddl = "CREATE TABLE a (id INT NOT NULL PRIMARY KEY, x INT NOT NULL);"
    body = "version: 1\nseed: 5\nschema: {ddl: s.sql}\nvolumes: {a: 20%s}\n"
    first = generate_dataset(build(tmp_path, ddl, body % ""))
    ddl2 = ddl + "\nCREATE TABLE b (id INT NOT NULL PRIMARY KEY, y INT NOT NULL);"
    second = generate_dataset(build(tmp_path, ddl2, body % ", b: 5"))
    assert first.tables["a"].rows == second.tables["a"].rows


def test_check_in_list_is_used_when_no_generator_configured(tmp_path):
    cfg = build(tmp_path, """
        CREATE TABLE t (id INT NOT NULL PRIMARY KEY, color VARCHAR(10) NOT NULL,
            CONSTRAINT ck CHECK (color IN ('red', 'green', 'blue')));
        """, "version: 1\nseed: 1\nschema: {ddl: s.sql}\nvolumes: {t: 200}\n")
    colors = set(values(generate_dataset(cfg).tables["t"], "color"))
    assert colors == {"red", "green", "blue"}


def test_unsatisfiable_rule_fails_with_clear_message(tmp_path):
    cfg = build(tmp_path, "CREATE TABLE t (id INT NOT NULL PRIMARY KEY, n INT NOT NULL);",
                """
        version: 1
        seed: 1
        schema: {ddl: s.sql}
        volumes: {t: 3}
        tables: {t: {columns: {n: {generator: int_range, min: 1, max: 5}}}}
        rules:
          - {name: impossible, table: t, expression: "n > 100"}
        """)
    with pytest.raises(GenerationError, match=r"t row 1: no valid row.*impossible"):
        generate_dataset(cfg)


def test_duplicate_keys_that_cannot_be_resolved_fail(tmp_path):
    cfg = build(tmp_path, "CREATE TABLE t (id INT NOT NULL PRIMARY KEY, c INT NOT NULL UNIQUE);",
                """
        version: 1
        seed: 1
        schema: {ddl: s.sql}
        volumes: {t: 10}
        tables: {t: {columns: {c: {generator: int_range, min: 1, max: 2}}}}
        """)
    with pytest.raises(GenerationError, match="duplicate key"):
        generate_dataset(cfg)


def test_too_long_text_is_rejected_not_emitted(tmp_path):
    cfg = build(tmp_path, "CREATE TABLE t (id INT NOT NULL PRIMARY KEY, c CHAR(2) NOT NULL);",
                """
        version: 1
        seed: 1
        schema: {ddl: s.sql}
        volumes: {t: 2}
        tables: {t: {columns: {c: {generator: constant, value: "TOOLONG"}}}}
        """)
    with pytest.raises(GenerationError, match="longer than 2"):
        generate_dataset(cfg)


def test_fk_column_with_a_non_fk_generator_is_rejected(tmp_path):
    ddl = """
        CREATE TABLE p (id INT NOT NULL PRIMARY KEY);
        CREATE TABLE c (id INT NOT NULL PRIMARY KEY, p_id INT NOT NULL REFERENCES p (id));
        """
    cfg = build(tmp_path, ddl, """
        version: 1
        seed: 1
        schema: {ddl: s.sql}
        volumes: {p: 2, c: 2}
        tables: {c: {columns: {p_id: {generator: int_range, min: 1, max: 2}}}}
        """)
    with pytest.raises(GenerationError, match="must be 'foreign_key'"):
        generate_dataset(cfg)


def test_foreign_key_generator_on_plain_column_is_rejected(tmp_path):
    cfg = build(tmp_path, "CREATE TABLE t (id INT NOT NULL PRIMARY KEY, x INT NOT NULL);",
                """
        version: 1
        seed: 1
        schema: {ddl: s.sql}
        volumes: {t: 2}
        tables: {t: {columns: {x: {generator: foreign_key}}}}
        """)
    with pytest.raises(GenerationError, match="not part of a foreign key"):
        generate_dataset(cfg)


def test_child_rows_without_parent_rows_fail(tmp_path):
    ddl = """
        CREATE TABLE p (id INT NOT NULL PRIMARY KEY);
        CREATE TABLE c (id INT NOT NULL PRIMARY KEY, p_id INT NOT NULL REFERENCES p (id));
        """
    cfg = build(tmp_path, ddl, "version: 1\nseed: 1\nschema: {ddl: s.sql}\nvolumes: {p: 0, c: 3}\n")
    with pytest.raises(GenerationError, match="needs rows in p"):
        generate_dataset(cfg)


def test_break_fk_cycle_is_filled_after_generation(tmp_path):
    ddl = """
        CREATE TABLE a (id INT NOT NULL PRIMARY KEY, b_id INT NULL,
            CONSTRAINT fk_a_b FOREIGN KEY (b_id) REFERENCES b (id));
        CREATE TABLE b (id INT NOT NULL PRIMARY KEY, a_id INT NOT NULL,
            CONSTRAINT fk_b_a FOREIGN KEY (a_id) REFERENCES a (id));
        """
    cfg = build(tmp_path, ddl, """
        version: 1
        seed: 3
        schema: {ddl: s.sql, break_fks: [fk_a_b]}
        volumes: {a: 5, b: 5}
        """)
    ds = generate_dataset(cfg)
    assert [p.table for p in ds.plan] == ["a", "b"]
    b_ids = {r["id"] for r in ds.tables["b"].rows}
    a_ids = {r["id"] for r in ds.tables["a"].rows}
    assert all(r["b_id"] in b_ids for r in ds.tables["a"].rows)
    assert all(r["a_id"] in a_ids for r in ds.tables["b"].rows)


def test_date_and_decimal_columns_generate_valid_values(legal):
    _, ds = legal
    assert all(isinstance(v, dt.date) for v in values(ds.tables["matters"], "opened_on"))
    assert all(0 < r["hours"] <= 24 for r in ds.tables["time_entries"].rows)


def test_rule_retries_do_not_skew_configured_null_share(legal):
    # closed_on is configured 50% NULL, but non-NULL values often fail "closed >= opened" and
    # are redrawn. NULL decisions are made once per row, so the share must stay near 50%.
    _, ds = legal
    col = values(ds.tables["matters"], "closed_on")
    assert 0.42 < col.count(None) / len(col) < 0.58
