from pathlib import Path

import pytest

from synthgen.planner import CycleError, PlanError, plan_order
from synthgen.schema import parse_ddl, parse_ddl_file

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "schema.sql"


def names(plan):
    return [p.table for p in plan]


def test_legal_schema_parents_come_before_children():
    schema = parse_ddl_file(EXAMPLE)
    order = names(plan_order(schema))
    assert set(order) == set(schema.tables)
    position = {name: i for i, name in enumerate(order)}
    for table in schema.tables.values():
        for fk in table.foreign_keys:
            if fk.ref_table != table.full_name:
                assert position[fk.ref_table] < position[table.full_name], (table.name, fk.name)


def test_self_referencing_fk_is_deferred_not_an_edge():
    plan = plan_order(parse_ddl_file(EXAMPLE))
    clients = next(p for p in plan if p.table == "clients")
    assert [fk.name for fk in clients.deferred] == ["fk_clients_parent"]
    others = [p for p in plan if p.table != "clients"]
    assert all(not p.deferred for p in others)


def test_order_is_deterministic():
    schema = parse_ddl_file(EXAMPLE)
    assert names(plan_order(schema)) == names(plan_order(schema))


def test_independent_tables_sorted_alphabetically():
    schema = parse_ddl("""
        CREATE TABLE zeta (id INT NOT NULL PRIMARY KEY);
        CREATE TABLE alpha (id INT NOT NULL PRIMARY KEY);
        CREATE TABLE mid (id INT NOT NULL PRIMARY KEY, z INT NOT NULL REFERENCES zeta (id));
    """)
    assert names(plan_order(schema)) == ["alpha", "zeta", "mid"]


CYCLE_DDL = """
    CREATE TABLE a (id INT NOT NULL PRIMARY KEY, b_id INT NULL,
        CONSTRAINT fk_a_b FOREIGN KEY (b_id) REFERENCES b (id));
    CREATE TABLE b (id INT NOT NULL PRIMARY KEY, a_id INT NULL,
        CONSTRAINT fk_b_a FOREIGN KEY (a_id) REFERENCES a (id));
"""


def test_cycle_raises_with_fk_names_to_break():
    with pytest.raises(CycleError) as exc:
        plan_order(parse_ddl(CYCLE_DDL))
    assert set(exc.value.cycle) == {"a", "b"}
    assert set(exc.value.fk_names) == {"fk_a_b", "fk_b_a"}
    assert "break_fks" in str(exc.value)


def test_break_fk_resolves_cycle_and_defers_that_key():
    plan = plan_order(parse_ddl(CYCLE_DDL), break_fks=["fk_a_b"])
    # a no longer waits on b, but b still references a: insert a (b_id NULL), then b, then fix a
    assert names(plan) == ["a", "b"]
    a = next(p for p in plan if p.table == "a")
    assert [fk.name for fk in a.deferred] == ["fk_a_b"]


def test_break_fk_on_not_null_column_is_rejected():
    ddl = CYCLE_DDL.replace("b_id INT NULL", "b_id INT NOT NULL")
    with pytest.raises(PlanError, match="NOT NULL"):
        plan_order(parse_ddl(ddl), break_fks=["fk_a_b"])


def test_unknown_break_fk_is_rejected():
    with pytest.raises(PlanError, match="unknown foreign keys"):
        plan_order(parse_ddl(CYCLE_DDL), break_fks=["nope"])


def test_not_null_self_reference_is_rejected():
    schema = parse_ddl("""
        CREATE TABLE t (id INT NOT NULL PRIMARY KEY, parent INT NOT NULL REFERENCES t (id));
    """)
    with pytest.raises(PlanError, match="self-referencing"):
        plan_order(schema)


def test_dangling_reference_does_not_block_planning():
    schema = parse_ddl("CREATE TABLE b (id INT NOT NULL PRIMARY KEY, a INT NULL REFERENCES zz);")
    assert names(plan_order(schema)) == ["b"]
