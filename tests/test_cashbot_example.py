"""The CashBot example project: it validates, is repeatable, is consistent, and every reference
query returns the columns of the stored procedure it stands in for."""

import json
import re
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from synthgen.cli import main
from synthgen.config import load_config
from synthgen.config.presets import apply_preset
from synthgen.engine import generate_dataset
from synthgen.safety import load_safety
from synthgen.validators import run_validators

EXAMPLE = Path(__file__).parent.parent / "examples" / "cashbot"
CONFIG = EXAMPLE / "config.yaml"
QUERIES = sorted((EXAMPLE / "queries").glob("*.sql"))

# The 25 stored procedures CashBot calls (inventoried from its source). Each needs a query.
PROCEDURES = {
    "_sp_ChatBot_LookupFiles", "_sp_ChatBot_GetResultsByIntent_RAG", "_sp_ChatBot_LookupClient",
    "_sp_ChatBot_LookupTimekeeper", "_sp_ChatBot_LookupMatter", "_sp_ChatBot_LookupDept",
    "_sp_ChatBot_LookupOffice", "_sp_ChatBot_LookupTimekeeperPosition", "_sp_ChatBot_GetTesters",
    "_sp_ChatBot_GetChatBot_Keywords", "_sp_ChatBot_GetRAGBypass", "_sp_ChatBot_GetFraudKeywords",
    "_sp_ChatBot_GetEmailTemplates", "_sp_Get_CreditMemoInfo", "_sp_Chatbot_GetLookupData",
    "_sp_ChatBot_GetKeywords", "_sp_ChatBot_GetSampleQuestions",
    "_sp_ChatBot_GetUserPersonalization", "_sp_ChatBot_GetWorkedHrsByMatter",
    "_sp_ChatBot_PromptLookupClient", "_sp_Get_DownloadedGooglePaymentDetails",
    "_sp_ChatBot_GetMatterUploadParameters", "_sp_ChatBot_GetMatterUploadedData",
    "_sp_ChatBot_GetToolsInfo", "_sp_ChatBot_CheckUserAccess",
}

FIXED = {"departments": 10, "positions": 7, "email_templates": 8, "lookup_data": 4,
         "chatbot_keywords": 46, "fraud_keywords": 13, "sample_question_types": 6,
         "sample_questions": 21, "user_personalization": 5, "testers": 3, "rag_bypass": 4,
         "user_access": 16, "matter_upload_fields": 12, "chatbot_intents": 22,
         "interest_rates": 3}


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("cashbot") / "demo.db"
    assert main(["load", str(CONFIG), "--sqlite", str(path), "--preset", "demo"]) == 0
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    yield connection
    connection.close()


def one(db, sql, *args):
    return db.execute(sql, args).fetchone()[0]


# --- generation ---------------------------------------------------------------------------------


def test_the_example_validates_in_every_group_with_no_warnings(tmp_path):
    assert main(["validate", str(CONFIG)]) == 0


def test_all_39_tables_are_created(demo_db):
    names = [r[0] for r in demo_db.execute("select name from sqlite_master where type='table'")]
    assert len(names) == 39


def test_the_same_seed_gives_the_same_data_and_another_seed_does_not():
    config, _ = apply_preset(load_config(CONFIG), "demo")
    a, b = generate_dataset(config), generate_dataset(config)
    assert {t: d.rows for t, d in a.tables.items()} == {t: d.rows for t, d in b.tables.items()}
    other = generate_dataset(replace(config, seed=config.seed + 1))
    assert other.tables["clients"].rows != a.tables["clients"].rows


def test_the_dataset_passes_every_validator():
    data = generate_dataset(load_config(CONFIG), load_safety())
    errors = [f for f in run_validators(data).findings if f.severity == "error"]
    assert errors == []


@pytest.mark.parametrize("preset", ["demo", "load-test"])
def test_fixed_tables_have_exactly_their_rows_whatever_the_preset(preset):
    config, _ = apply_preset(load_config(CONFIG), preset)
    assert {t: config.volume_for(t) for t in FIXED} == FIXED


def test_fixed_lookup_content_is_as_written(demo_db):
    assert one(demo_db, "select group_concat(template_name, ',') from "
                        "(select template_name from email_templates order by template_name)") \
        == "ClientType,CollectionTemplate,DemandLetter,OutstandingDue,ReminderTemplate," \
           "RetainerTemplate,SOA,TranchTemplate"
    assert one(demo_db, "select count(distinct keyword) from chatbot_keywords") == 46
    assert one(demo_db, "select department_name from departments order by department_id limit 1") \
        == "Corporate"


# --- consistency --------------------------------------------------------------------------------

MUST_BE_ZERO = {
    "no line is paid for more than its amount":
        "select count(*) from invoice_lines where paid_amount > amount",
    "no invoice is paid for more than its total":
        "select count(*) from invoices where paid_amount > total_amount",
    "an invoice total is the sum of its lines":
        "select count(*) from invoices i where abs(total_amount - (select coalesce(sum(amount), 0)"
        " from invoice_lines l where l.invoice_id = i.invoice_id)) > 0.005",
    "an allocation uses a line of the paying client":
        "select count(*) from payment_allocations a join payments p using (payment_id) "
        "join invoice_lines l using (invoice_line_id) where l.client_id <> p.client_id",
    "a payment is never before the line it pays":
        "select count(*) from payment_allocations a join payments p using (payment_id) "
        "join invoice_lines l using (invoice_line_id) where p.payment_date < l.posted_on",
    "a line belongs to its invoice's client":
        "select count(*) from invoice_lines l join invoices i using (invoice_id) "
        "where l.client_id <> i.client_id",
    "a line's matter belongs to the client":
        "select count(*) from invoice_lines l join matters m using (matter_id) "
        "where m.client_id <> l.client_id",
    "a credit memo's invoice, client and matter agree":
        "select count(*) from credit_memos c join invoices i using (invoice_id) "
        "join matters m on m.matter_id = c.matter_id "
        "where c.client_id <> i.client_id or m.client_id <> c.client_id",
    "a write-off's client is the invoice's client":
        "select count(*) from write_offs w join invoices i using (invoice_id) "
        "where w.client_id <> i.client_id",
    "unapplied cash is never negative":
        "select count(*) from payments where unapplied_amount < 0",
    "billed time and cost sit on a line of the same matter and type":
        "select count(*) from (select t.matter_id mid, l.matter_id lid, l.line_type lt, 'fee' want "
        "from time_entries t join invoice_lines l on l.invoice_line_id = t.invoice_line_id "
        "union all select e.matter_id, l.matter_id, l.line_type, 'cost' from cost_entries e "
        "join invoice_lines l on l.invoice_line_id = e.invoice_line_id) "
        "where mid <> lid or lt <> want",
    "a person who left is not active":
        "select count(*) from employees where left_on is not null and is_active = 1",
    "a retainer balance is never negative":
        "select count(*) from (select d.client_id, sum(d.amount) - coalesce(sum(a.amount), 0) b "
        "from retainer_deposits d left join retainer_applications a using (deposit_id) "
        "group by d.client_id) where b < 0",
    "a retainer application is not before its deposit":
        "select count(*) from retainer_applications a join retainer_deposits d using (deposit_id) "
        "where a.applied_on < d.deposit_date or a.amount > d.amount",
    "every client has a matter":
        "select count(*) from clients c where not exists "
        "(select 1 from matters m where m.client_id = c.client_id)",
}


@pytest.mark.parametrize("check", sorted(MUST_BE_ZERO))
def test_the_data_is_consistent(demo_db, check):
    assert one(demo_db, MUST_BE_ZERO[check]) == 0


def test_the_data_has_the_variety_the_demo_needs(demo_db):
    assert one(demo_db, "select count(*) from clients where credit_status = 'red_hold'") > 0
    assert one(demo_db, "select count(*) from invoices where total_amount > paid_amount") > 0
    assert one(demo_db, "select count(*) from invoices where paid_amount > 0") > 0
    assert one(demo_db, "select count(*) from time_entries where invoice_line_id is null") > 0
    assert one(demo_db, "select count(*) from payments where unapplied_amount > 0") > 0
    empty = one(demo_db, "select count(*) from invoices where total_amount = 0")
    assert empty <= 0.03 * one(demo_db, "select count(*) from invoices")


# --- the reference queries ----------------------------------------------------------------------


def header(path):
    found = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"-- (\w+): ?(.*)$", line)
        if match:
            found[match.group(1)] = match.group(2).strip()
    return found


@pytest.fixture(scope="module")
def params(demo_db):
    client = demo_db.execute(
        "select c.client_code, c.client_id from clients c "
        "where exists (select 1 from invoices i where i.client_id = c.client_id "
        "              and i.total_amount > i.paid_amount) "
        "and exists (select 1 from time_entries t join matters m using (matter_id) "
        "            where m.client_id = c.client_id) "
        "and exists (select 1 from payments p where p.client_id = c.client_id) "
        "and exists (select 1 from retainer_deposits r where r.client_id = c.client_id) "
        "and exists (select 1 from engagement_letters e where e.client_id = c.client_id) "
        "and exists (select 1 from credit_memos m where m.client_id = c.client_id) "
        "order by c.client_id limit 1").fetchone()
    assert client is not None, "no client has every kind of data the queries need"
    matter = demo_db.execute(
        "select m.matter_code, m.matter_id from matters m join time_entries t using (matter_id) "
        "where m.client_id = ? group by m.matter_id order by count(*) desc limit 1",
        (client["client_id"],)).fetchone()
    billed = one(demo_db, "select i.invoice_number from billing_documents d join invoices i "
                          "using (invoice_id) where d.document_type = 'invoice' "
                          "order by d.document_id limit 1")
    owed = demo_db.execute(
        "select invoice_number, total_amount - paid_amount from invoices "
        "where total_amount > paid_amount order by invoice_id limit 3").fetchall()
    return {
        "text": "", "user_email": "employee0001@example.com", "client_code": client["client_code"],
        "matter_code": matter["matter_code"], "matter_uno": matter["matter_id"],
        "as_of": "2026-11-19", "start_date": "2020-01-01", "end_date": "2026-12-31",
        "module_name": "CreditMemo", "category_name": "ConfidentialVerbiage",
        "file_number_text": billed, "file_type": None, "employee_code": None, "dept_code": None,
        "office_code": None, "position_name": None,
        "credit_memo_number": one(demo_db, "select credit_memo_number from credit_memos "
                                           "where client_id = ? limit 1", client["client_id"]),
        "payment_json": json.dumps([{"invoice_number": r[0], "amount": round(r[1], 2)}
                                    for r in owed]),
        "matter_json": json.dumps([r[0] for r in demo_db.execute(
            "select matter_code from matters order by matter_id limit 3")]),
    }


def test_every_stored_procedure_has_a_reference_query():
    covered = {header(p)["proc"].split(" ")[0] for p in QUERIES}
    assert PROCEDURES <= covered, sorted(PROCEDURES - covered)


def test_every_query_declares_its_proc_params_and_columns():
    for path in QUERIES:
        head = header(path)
        assert {"proc", "params", "columns"} <= set(head), path.name


@pytest.mark.parametrize("path", QUERIES, ids=[p.stem for p in QUERIES])
def test_the_query_returns_the_declared_columns(demo_db, params, path):
    head = header(path)
    wanted = [c.strip() for c in head["columns"].split(",")]
    sql = path.read_text(encoding="utf-8")
    used = set(re.findall(r":(\w+)", re.sub(r"--.*", "", sql)))
    declared = {p.strip() for p in head["params"].split(",") if p.strip()}
    assert used <= declared, f"{path.name} uses undeclared parameters {sorted(used - declared)}"
    cursor = demo_db.execute(sql, {k: params[k] for k in used})
    assert [d[0] for d in cursor.description] == wanted
    rows = cursor.fetchall()
    if head.get("may_be_empty") != "true":
        assert rows, f"{path.name} returned no rows for {params['client_code']}"


def test_every_reference_query_is_a_valid_example_pair():
    from synthgen.docs.examples import load

    found = load(EXAMPLE, load_config(CONFIG).schema, load_safety())
    assert found.problems == []
    assert len(found.examples) == len(QUERIES)
    assert all(e.question and e.dialect == "sqlite" for e in found.examples)
