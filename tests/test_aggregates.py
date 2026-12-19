import copy
import textwrap
from decimal import Decimal
from pathlib import Path

import pytest

from synthgen.aggregates import (
    collect_aggregates,
    compute_aggregate,
    order_aggregates,
)
from synthgen.config import check_config, load_config
from synthgen.engine import GenerationError, generate_dataset

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"

DDL = """
CREATE TABLE orders (
    order_id INT NOT NULL PRIMARY KEY,
    total DECIMAL(12, 2) NOT NULL,
    item_count INT NOT NULL,
    biggest DECIMAL(8, 2) NULL,
    average DECIMAL(8, 2) NULL,
    CONSTRAINT ck_total CHECK (total >= 0));
CREATE TABLE items (
    item_id INT NOT NULL PRIMARY KEY, order_id INT NOT NULL,
    qty INT NOT NULL, price DECIMAL(8, 2) NULL,
    CONSTRAINT fk_item_order FOREIGN KEY (order_id) REFERENCES orders (order_id));
"""

AGG = """\
total: {generator: aggregate, function: sum, table: items, fk: fk_item_order,
        expression: qty * price}
item_count: {generator: aggregate, function: count, table: items, fk: fk_item_order}
biggest: {generator: aggregate, function: max, table: items, fk: fk_item_order,
          expression: price, empty: null_value}
average: {generator: aggregate, function: avg, table: items, fk: fk_item_order,
          expression: price, empty: null_value}
"""


def project(tmp_path, order_cols=AGG, extra="", ddl=DDL, orders=25, items=120):
    (tmp_path / "s.sql").write_text(textwrap.dedent(ddl), encoding="utf-8")
    (tmp_path / "c.yaml").write_text(
        "version: 1\nseed: 5\nschema: {ddl: s.sql}\n"
        f"volumes: {{orders: {orders}, items: {items}}}\n"
        "tables:\n  orders:\n    columns:\n"
        + textwrap.indent(textwrap.dedent(order_cols), "      ")
        + "  items:\n    columns:\n"
          "      qty: {generator: int_range, min: 1, max: 5}\n"
          "      price: {generator: decimal_range, min: 1, max: 99, null_rate: 0.2}\n" + extra,
        encoding="utf-8")
    return tmp_path / "c.yaml"


def children(ds):
    groups = {}
    for item in ds.tables["items"].rows:
        groups.setdefault(item["order_id"], []).append(item)
    return groups


# --- computing ----------------------------


def test_sum_count_max_avg_match_a_manual_calculation(tmp_path):
    ds = generate_dataset(load_config(project(tmp_path)))
    groups = children(ds)
    for order in ds.tables["orders"].rows:
        kids = groups.get(order["order_id"], [])
        priced = [k for k in kids if k["price"] is not None]
        assert order["total"] == sum((k["qty"] * k["price"] for k in priced), Decimal("0.00"))
        assert order["item_count"] == len(kids)
        if priced:
            assert order["biggest"] == max(k["price"] for k in priced)
            expected = sum((k["price"] for k in priced), Decimal(0)) / len(priced)
            assert order["average"] == expected.quantize(Decimal("0.01"))
        else:
            assert order["biggest"] is None and order["average"] is None  # empty: null_value


def test_null_values_are_ignored_like_sql(tmp_path):
    ds = generate_dataset(load_config(project(tmp_path)))
    assert any(i["price"] is None for i in ds.tables["items"].rows)
    for order in ds.tables["orders"].rows:
        assert order["total"] >= 0


def test_parents_without_children_get_zero(tmp_path):
    ds = generate_dataset(load_config(project(tmp_path, orders=60, items=10)))
    childless = [o for o in ds.tables["orders"].rows if o["order_id"] not in children(ds)]
    assert childless
    assert all(o["total"] == Decimal("0.00") and o["item_count"] == 0 for o in childless)


def test_integer_aggregates_round_and_decimals_use_the_columns_scale(tmp_path):
    ds = generate_dataset(load_config(project(tmp_path)))
    assert all(isinstance(o["item_count"], int) for o in ds.tables["orders"].rows)
    assert all(o["total"].as_tuple().exponent == -2 for o in ds.tables["orders"].rows)


def test_compute_aggregate_returns_one_value_per_parent_with_children(tmp_path):
    config = load_config(project(tmp_path))
    ds = generate_dataset(config)
    spec = next(s for s in collect_aggregates(config) if s.column == "item_count")
    values = compute_aggregate(spec, config, ds.tables)
    assert set(values) == {(k,) for k in children(ds)}


# --- chains and ordering ----------------------------


CHAIN_DDL = """
CREATE TABLE accounts (account_id INT NOT NULL PRIMARY KEY, balance DECIMAL(14, 2) NOT NULL);
CREATE TABLE invoices (
    invoice_id INT NOT NULL PRIMARY KEY, account_id INT NOT NULL, amount DECIMAL(14, 2) NOT NULL,
    CONSTRAINT fk_i_a FOREIGN KEY (account_id) REFERENCES accounts (account_id));
CREATE TABLE lines (
    line_id INT NOT NULL PRIMARY KEY, invoice_id INT NOT NULL, qty INT NOT NULL,
    unit DECIMAL(8, 2) NOT NULL,
    CONSTRAINT fk_l_i FOREIGN KEY (invoice_id) REFERENCES invoices (invoice_id));
"""


def chain_project(tmp_path, balance_first=True):
    (tmp_path / "s.sql").write_text(textwrap.dedent(CHAIN_DDL), encoding="utf-8")
    balance = ("balance: {generator: aggregate, function: sum, table: invoices, fk: fk_i_a, "
               "expression: amount}\n")
    amount = ("amount: {generator: aggregate, function: sum, table: lines, fk: fk_l_i, "
              "expression: qty * unit}\n")
    (tmp_path / "c.yaml").write_text(
        "version: 1\nseed: 3\nschema: {ddl: s.sql}\n"
        "volumes: {accounts: 8, invoices: 30, lines: 90}\n"
        "tables:\n  accounts:\n    columns:\n      " + balance
        + "  invoices:\n    columns:\n      " + amount
        + "  lines:\n    columns:\n      qty: {generator: int_range, min: 1, max: 4}\n"
          "      unit: {generator: decimal_range, min: 5, max: 50}\n", encoding="utf-8")
    return tmp_path / "c.yaml"


def test_an_aggregate_can_read_another_aggregate(tmp_path):
    ds = generate_dataset(load_config(chain_project(tmp_path)))
    per_invoice = {}
    for line in ds.tables["lines"].rows:
        per_invoice[line["invoice_id"]] = per_invoice.get(line["invoice_id"], 0) + (
            line["qty"] * line["unit"])
    for inv in ds.tables["invoices"].rows:
        assert inv["amount"] == per_invoice.get(inv["invoice_id"], Decimal(0))
    per_account = {}
    for inv in ds.tables["invoices"].rows:
        per_account[inv["account_id"]] = per_account.get(inv["account_id"], 0) + inv["amount"]
    for acct in ds.tables["accounts"].rows:
        assert acct["balance"] == per_account.get(acct["account_id"], Decimal(0))


def test_dependency_order_puts_inner_aggregates_first(tmp_path):
    config = load_config(chain_project(tmp_path))
    ordered = order_aggregates(config, collect_aggregates(config))
    assert [s.column for s in ordered] == ["amount", "balance"]


def test_an_aggregate_that_reads_itself_is_reported_as_a_cycle(tmp_path):
    # a node's total summed over its child nodes' totals can never be computed
    ddl = """
    CREATE TABLE nodes (node_id INT NOT NULL PRIMARY KEY, parent_id INT NULL, v INT NOT NULL,
        CONSTRAINT fk_parent FOREIGN KEY (parent_id) REFERENCES nodes (node_id));
    """
    (tmp_path / "s.sql").write_text(textwrap.dedent(ddl), encoding="utf-8")
    (tmp_path / "c.yaml").write_text(textwrap.dedent("""\
        version: 1
        seed: 1
        schema: {ddl: s.sql}
        volumes: {nodes: 6}
        tables:
          nodes:
            columns:
              v: {generator: aggregate, function: sum, table: nodes, fk: fk_parent, expression: v}
        """), encoding="utf-8")
    with pytest.raises(GenerationError, match="cycle"):
        generate_dataset(load_config(tmp_path / "c.yaml"))


# --- constraints on derived values ----------------------------


def test_a_check_on_a_derived_column_is_enforced_after_computing(tmp_path):
    ddl = DDL.replace("CHECK (total >= 0)", "CHECK (total > 100000)")
    with pytest.raises(GenerationError, match="derived value breaks a constraint"):
        generate_dataset(load_config(project(tmp_path, ddl=ddl)))


def test_rules_reading_derived_columns_wait_until_values_exist(tmp_path):
    extra = ("rules:\n  - {name: has_items, table: orders, expression: \"item_count >= 0\"}\n"
             "  - {name: total_matches, table: orders, expression: \"total >= 0\"}\n")
    ds = generate_dataset(load_config(project(tmp_path, extra=extra)))
    assert len(ds.tables["orders"].rows) == 25  # the placeholder 0 did not cause redraw failures


def test_derived_values_that_overflow_the_column_are_reported(tmp_path):
    ddl = DDL.replace("total DECIMAL(12, 2)", "total DECIMAL(4, 2)")
    with pytest.raises(GenerationError, match="derived value"):
        generate_dataset(load_config(project(tmp_path, ddl=ddl)))


def test_edge_cases_leave_derived_columns_and_their_inputs_alone(tmp_path):
    extra = "edge_cases: {rate: 1.0, kinds: [boundary_number, null_value]}\n"
    ds = generate_dataset(load_config(project(tmp_path, extra=extra)))
    touched = {(t, c) for (t, c, _) in ds.edge_cases}
    assert ("orders", "total") not in touched and ("items", "qty") not in touched
    assert ("items", "price") not in touched
    groups = children(ds)
    for order in ds.tables["orders"].rows:
        priced = [k for k in groups.get(order["order_id"], []) if k["price"] is not None]
        assert order["total"] == sum((k["qty"] * k["price"] for k in priced), Decimal("0.00"))


# --- validate-config ----------------------------


def errors(path):
    _, issues = check_config(path)
    return " | ".join(i.message for i in issues if i.severity == "error")


@pytest.mark.parametrize(("column", "expected"), [
    ("total: {generator: aggregate, function: sum, table: nope, fk: fk_item_order, "
     "expression: qty}", "unknown table 'nope'"),
    ("total: {generator: aggregate, function: sum, table: items, fk: fk_nope, expression: qty}",
     "no named foreign key 'fk_nope'"),
    ("total: {generator: aggregate, function: sum, table: items, fk: fk_item_order}",
     "sum needs an `expression`"),
    ("total: {generator: aggregate, function: sum, table: items, fk: fk_item_order, "
     "expression: nope}", "unknown column(s) of items: nope"),
    ("total: {generator: aggregate, function: sum, table: items, fk: fk_item_order, "
     "expression: qty, empty: null_value}", "needs a nullable column"),
    ("total: {generator: aggregate, function: sum, table: items, fk: fk_item_order, "
     "expression: qty, null_rate: 0.1}", "cannot be combined"),
    ("total: {generator: aggregate, function: median, table: items, fk: fk_item_order}",
     "median"),
])
def test_bad_aggregates_are_reported(tmp_path, column, expected):
    path = project(tmp_path, order_cols=column + "\n")
    assert expected in errors(path)


def test_fk_must_point_at_the_owning_table(tmp_path):
    other_table = "CREATE TABLE other (other_id INT NOT NULL PRIMARY KEY);\n"
    ddl = DDL.replace("CREATE TABLE items", other_table + "CREATE TABLE items")
    ddl = ddl.replace("qty INT NOT NULL, price", "qty INT NOT NULL, other_id INT NULL, price")
    order_fk = "CONSTRAINT fk_item_order FOREIGN KEY (order_id) REFERENCES orders (order_id)"
    other_fk = "CONSTRAINT fk_item_other FOREIGN KEY (other_id) REFERENCES other (other_id)"
    ddl = ddl.replace(order_fk, order_fk + ",\n    " + other_fk)
    column = ("total: {generator: aggregate, function: sum, table: items, fk: fk_item_other, "
              "expression: qty}\n")
    path = project(tmp_path, order_cols=column, ddl=ddl)
    path.write_text(path.read_text(encoding="utf-8").replace("volumes: {orders: 25",
                                                              "volumes: {other: 3, orders: 25"),
                    encoding="utf-8")
    assert "points at other, not at orders" in errors(path)


def test_valid_aggregates_pass_validation(tmp_path):
    assert errors(project(tmp_path)) == ""


# --- the shipped example ----------------------------


@pytest.fixture(scope="module")
def legal():
    return generate_dataset(load_config(EXAMPLE))


def test_example_invoice_totals_equal_the_sum_of_their_lines(legal):
    totals = {}
    for line in legal.tables["invoice_lines"].rows:
        totals[line["invoice_id"]] = totals.get(line["invoice_id"], Decimal(0)) + line["amount"]
    assert all(i["total_amount"] == totals.get(i["invoice_id"], Decimal(0))
               for i in legal.tables["invoices"].rows)
    assert any(i["total_amount"] > 0 for i in legal.tables["invoices"].rows)


def test_example_line_amounts_equal_hours_times_rate_of_their_entries(legal):
    sums = {}
    for e in legal.tables["time_entries"].rows:
        if e["invoice_line_id"] is not None:
            sums[e["invoice_line_id"]] = sums.get(e["invoice_line_id"], Decimal(0)) + (
                e["hours"] * e["rate"])
    for line in legal.tables["invoice_lines"].rows:
        expected = sums.get(line["invoice_line_id"], Decimal(0)).quantize(Decimal("0.01"))
        assert line["amount"] == expected


def test_deep_copy_of_a_dataset_keeps_aggregates(legal):
    assert copy.deepcopy(legal).tables["invoices"].rows[0] == legal.tables["invoices"].rows[0]
