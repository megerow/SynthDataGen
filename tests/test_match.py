import copy
import textwrap
from pathlib import Path

import pytest

from synthgen.config import check_config, load_config
from synthgen.engine import GenerationError, generate_dataset
from synthgen.validators import validate_rules

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"

DDL = """
CREATE TABLE clients (client_id INT NOT NULL PRIMARY KEY);
CREATE TABLE invoices (
    invoice_id INT NOT NULL PRIMARY KEY, client_id INT NOT NULL,
    CONSTRAINT fk_inv_client FOREIGN KEY (client_id) REFERENCES clients (client_id));
CREATE TABLE matters (
    matter_id INT NOT NULL PRIMARY KEY, client_id INT NOT NULL,
    CONSTRAINT fk_mat_client FOREIGN KEY (client_id) REFERENCES clients (client_id));
CREATE TABLE lines (
    line_id INT NOT NULL PRIMARY KEY, invoice_id INT NOT NULL, matter_id INT NULL,
    CONSTRAINT fk_line_inv FOREIGN KEY (invoice_id) REFERENCES invoices (invoice_id),
    CONSTRAINT fk_line_mat FOREIGN KEY (matter_id) REFERENCES matters (matter_id));
"""

MATCH = ('{generator: foreign_key, via: {inv: fk_line_inv}, '
         'match: "candidate.client_id = inv.client_id"}')


def project(tmp_path, matter_col=MATCH,
            volumes="clients: 15, invoices: 60, matters: 60, lines: 200", ddl=DDL):
    (tmp_path / "s.sql").write_text(textwrap.dedent(ddl), encoding="utf-8")
    (tmp_path / "c.yaml").write_text(textwrap.dedent(f"""\
        version: 1
        seed: 2
        schema: {{ddl: s.sql}}
        volumes: {{{volumes}}}
        tables:
          lines:
            columns:
              matter_id: {matter_col}
        """), encoding="utf-8")
    return tmp_path / "c.yaml"


def owners(ds):
    inv = {r["invoice_id"]: r["client_id"] for r in ds.tables["invoices"].rows}
    mat = {r["matter_id"]: r["client_id"] for r in ds.tables["matters"].rows}
    return inv, mat


def errors(path):
    _, issues = check_config(path)
    return " | ".join(i.message for i in issues if i.severity == "error")


# --- generation ----------------------------------------------------------------------------


def test_match_picks_only_parents_that_satisfy_the_condition(tmp_path):
    ds = generate_dataset(load_config(project(tmp_path, matter_col=MATCH.replace(
        "{generator", "{null_rate: 0.0, generator"))))
    inv, mat = owners(ds)
    linked = [r for r in ds.tables["lines"].rows if r["matter_id"] is not None]
    assert linked and all(mat[r["matter_id"]] == inv[r["invoice_id"]] for r in linked)


def test_without_match_the_same_data_is_inconsistent(tmp_path):
    ds = generate_dataset(load_config(project(tmp_path, matter_col="{generator: foreign_key}")))
    inv, mat = owners(ds)
    assert any(mat[r["matter_id"]] != inv[r["invoice_id"]] for r in ds.tables["lines"].rows)


def test_match_works_when_valid_parents_are_rare(tmp_path):
    # 40 clients: only about 1 in 40 random matters is valid, hopeless for plain redraws
    ds = generate_dataset(load_config(project(
        tmp_path, volumes="clients: 40, invoices: 80, matters: 300, lines: 300")))
    inv, mat = owners(ds)
    assert all(mat[r["matter_id"]] == inv[r["invoice_id"]] for r in ds.tables["lines"].rows
               if r["matter_id"] is not None)


def test_nullable_key_is_left_null_when_no_parent_qualifies(tmp_path):
    # no matters at all: a NULLable foreign key simply stays NULL
    ds = generate_dataset(load_config(project(
        tmp_path, volumes="clients: 5, invoices: 10, matters: 0, lines: 20")))
    assert all(r["matter_id"] is None for r in ds.tables["lines"].rows)


def test_not_null_key_with_no_qualifying_parent_fails_clearly(tmp_path):
    ddl = DDL.replace("matter_id INT NULL,", "matter_id INT NOT NULL,")
    cfg = project(tmp_path, volumes="clients: 5, invoices: 10, matters: 0, lines: 20", ddl=ddl)
    with pytest.raises(GenerationError, match="lines"):
        generate_dataset(load_config(cfg))


def test_match_with_own_column_is_ordered_after_what_it_reads(tmp_path):
    ddl = """
    CREATE TABLE clients (client_id INT NOT NULL PRIMARY KEY);
    CREATE TABLE matters (matter_id INT NOT NULL PRIMARY KEY, client_id INT NOT NULL,
        CONSTRAINT fk_m_c FOREIGN KEY (client_id) REFERENCES clients (client_id));
    CREATE TABLE notes (
        note_id INT NOT NULL PRIMARY KEY,
        matter_id INT NOT NULL,
        owner_id INT NOT NULL,
        CONSTRAINT fk_n_m FOREIGN KEY (matter_id) REFERENCES matters (matter_id),
        CONSTRAINT fk_n_o FOREIGN KEY (owner_id) REFERENCES clients (client_id));
    """
    (tmp_path / "s.sql").write_text(textwrap.dedent(ddl), encoding="utf-8")
    (tmp_path / "c.yaml").write_text(textwrap.dedent("""\
        version: 1
        seed: 1
        schema: {ddl: s.sql}
        volumes: {clients: 10, matters: 40, notes: 100}
        tables:
          notes:
            columns:
              matter_id: {generator: foreign_key, match: "candidate.client_id = owner_id"}
        """), encoding="utf-8")
    ds = generate_dataset(load_config(tmp_path / "c.yaml"))
    mat = {r["matter_id"]: r["client_id"] for r in ds.tables["matters"].rows}
    # matter_id comes first in the table, but is drawn after owner_id because it reads it
    assert all(mat[n["matter_id"]] == n["owner_id"] for n in ds.tables["notes"].rows)


def test_circular_reads_between_keys_are_reported(tmp_path):
    ddl = """
    CREATE TABLE a (a_id INT NOT NULL PRIMARY KEY, v INT NOT NULL);
    CREATE TABLE b (b_id INT NOT NULL PRIMARY KEY, v INT NOT NULL);
    CREATE TABLE c (
        c_id INT NOT NULL PRIMARY KEY, a_id INT NOT NULL, b_id INT NOT NULL,
        CONSTRAINT fk_c_a FOREIGN KEY (a_id) REFERENCES a (a_id),
        CONSTRAINT fk_c_b FOREIGN KEY (b_id) REFERENCES b (b_id));
    """
    (tmp_path / "s.sql").write_text(textwrap.dedent(ddl), encoding="utf-8")
    (tmp_path / "c.yaml").write_text(textwrap.dedent("""\
        version: 1
        seed: 1
        schema: {ddl: s.sql}
        volumes: {a: 5, b: 5, c: 5}
        tables:
          c:
            columns:
              a_id: {generator: foreign_key, via: {other: fk_c_b}, match: "candidate.v = other.v"}
              b_id: {generator: foreign_key, via: {other: fk_c_a}, match: "candidate.v = other.v"}
        """), encoding="utf-8")
    with pytest.raises(GenerationError, match="cycle"):
        generate_dataset(load_config(tmp_path / "c.yaml"))


def test_match_is_deterministic(tmp_path):
    cfg = project(tmp_path)
    a = generate_dataset(load_config(cfg))
    b = generate_dataset(load_config(cfg))
    assert a.tables["lines"].rows == b.tables["lines"].rows


# --- post-hoc validation ----------------------------------------------------------------------


def test_validator_flags_a_broken_match_after_the_fact(tmp_path):
    ds = generate_dataset(load_config(project(tmp_path)))
    assert validate_rules(ds) == []
    bad = copy.deepcopy(ds)
    inv, mat = owners(bad)
    row = bad.tables["lines"].rows[3]
    other = next(m for m, c in mat.items() if c != inv[row["invoice_id"]])
    row["matter_id"] = other
    findings = validate_rules(bad)
    assert len(findings) == 1 and "match condition" in findings[0].message
    assert findings[0].rows == (4,)


def test_parent_columns_read_by_a_match_are_protected_from_edge_cases(tmp_path):
    cfg = project(tmp_path)
    cfg.write_text(cfg.read_text(encoding="utf-8")
                   + "edge_cases: {rate: 1.0, kinds: [boundary_number, null_value]}\n",
                   encoding="utf-8")
    ds = generate_dataset(load_config(cfg))
    assert validate_rules(ds) == []


# --- validate-config ---------------------------------------------------------------------------


@pytest.mark.parametrize(("column", "expected"), [
    ('{generator: foreign_key, via: {x: fk_nope}, match: "candidate.client_id = x.client_id"}',
     "no named foreign key 'fk_nope'"),
    ('{generator: foreign_key, via: {candidate: fk_line_inv}, match: "1 = 1"}', "reserved"),
    ('{generator: foreign_key, via: {inv: fk_line_mat}, match: "candidate.client_id = 1"}',
     "use `candidate`"),
    ('{generator: foreign_key, via: {inv: fk_line_inv}, match: "candidate.nope = inv.client_id"}',
     "unknown column(s): candidate.nope"),
    ('{generator: foreign_key, match: "candidate.client_id = inv.client_id"}',
     "unknown column(s): inv.client_id"),
    ('{generator: foreign_key, via: {inv: fk_line_inv}, match: "candidate.client_id ="}',
     "cannot parse match"),
])
def test_bad_match_or_via_is_reported(tmp_path, column, expected):
    assert expected in errors(project(tmp_path, matter_col=column))


def test_valid_match_passes_validation(tmp_path):
    assert errors(project(tmp_path)) == ""


def test_match_on_a_column_that_is_not_a_foreign_key_is_rejected(tmp_path):
    cfg = project(tmp_path)
    text = cfg.read_text(encoding="utf-8").replace(
        "matter_id: " + MATCH,
        "matter_id: {generator: foreign_key}\n      line_id: {generator: foreign_key, "
        'match: "1 = 1"}')
    cfg.write_text(text, encoding="utf-8")
    assert "match" in errors(cfg) or "foreign key" in errors(cfg)


# --- the shipped example ------------------------------------------------------------------------


@pytest.fixture(scope="module")
def legal():
    return generate_dataset(load_config(EXAMPLE))


def test_example_invoice_lines_belong_to_the_invoices_client(legal):
    inv = {r["invoice_id"]: r["client_id"] for r in legal.tables["invoices"].rows}
    mat = {r["matter_id"]: r["client_id"] for r in legal.tables["matters"].rows}
    assert all(mat[r["matter_id"]] == inv[r["invoice_id"]]
               for r in legal.tables["invoice_lines"].rows)


def test_example_time_entries_link_only_to_lines_of_their_own_matter(legal):
    lines = {r["invoice_line_id"]: r for r in legal.tables["invoice_lines"].rows}
    linked = [r for r in legal.tables["time_entries"].rows if r["invoice_line_id"] is not None]
    assert len(linked) > 1000
    assert all(lines[r["invoice_line_id"]]["matter_id"] == r["matter_id"] for r in linked)
