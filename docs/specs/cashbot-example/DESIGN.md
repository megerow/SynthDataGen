# DESIGN: CashBot example project (a fictional schema that backs the CashBot chatbot)

**PRD:** Pending — no formal PRD yet (request from the owner, 2026-11-19)
**Branch:** feature/cashbot-example
**Status:** Implemented (2026-11-19)

## Problem and audience

CashBot is an internal finance chatbot. It never reads tables directly; it calls 25 stored procedures
(billing, collections, time, matters, templates, and chatbot settings). The real table design is not
available to us, and it must not be copied here. To demo CashBot, test it, or screenshot it, a team needs
a realistic database behind those procedures, built only from fictional data.

This feature adds a fourth shipped example project, `Example-CashBot`: a fictional relational schema
designed so that every result a CashBot stored procedure returns can be produced from it, plus a
config, a domain pack, and a set of reference queries that prove the schema is sufficient.

Audience: developers building a local CashBot demo or mock; analysts who want a CashBot-shaped dev
database; the SynthDataGen owner (a worked example of a finance and collections domain).

## Goals

1. A fictional schema (about 39 tables) that can supply every column CashBot reads from the 25
   stored procedures it calls (see *Contract coverage*).
2. A config that generates referentially correct, deterministic data for it, with a `demo` preset
   (small) and a full-size default.
3. Plausible finance behaviour: invoices built from fee and cost lines, payments that never exceed
   what they pay, unapplied cash, retainers, credit memos, write-offs, and enough aging spread to make
   "outstanding", "past 30 days" and "last payment" questions interesting.
4. Chatbot support data (keywords, fraud keywords, sample questions, per-user settings, page access,
   email templates), so the CashBot front end can run end to end.
5. **Cosmos-shaped data** (the query log behind the history grid, document log, promissory-note values,
   interest rates, bot error log), modelled as flat tables that export to JSON, so the whole CashBot data
   set exists in one project.
6. **Reference queries** (`queries/*.sql`, SQLite dialect) that reproduce each stored procedure's result
   shape from the generated data. A test runs them, so "the schema is sufficient" is checked, not claimed.
7. Passes the tool's own validation (integrity, rules, cross-table, distribution, leak check) and is
   byte-for-byte repeatable for a given seed.

## Non-goals

- Not a copy or reverse-engineering of the real database. Table and column names are invented; only the
  *shape of what CashBot reads* is matched.
- No real client, matter, personnel, or firm names; no real stored-procedure bodies.
- The stored procedures themselves are not recreated. The reference queries are the stand-in. Recreating them as T-SQL procedures (so the unchanged CashBot app could run against a SQL Server loaded with this data) is a recorded follow-up, not part of this change. *Update 2026-11-19: done, and kept out of this repo. The procedures, the
  LocalDB build script and the scripts that run CashBot locally are in CashBotLocalHelpers; SynthDataGen stays focused on
  generating data.*
- No change to the CashBot application. It is read only for this work.
- No change to how the generator works, except the one core addition the owner chose for fixed rows
  (see `docs/specs/fixed-rows/`).

## Constraints

- CLAUDE.md data-handling rules: fictional names only (the existing `company_name`, `person_name`,
  `email` (reserved domain), `phone` (555-01xx) generators and pack vocabularies), no LLM in the core.
- The tool can generate only from its 25 generators. It has **no way to define fixed rows**: `choice`
  picks with replacement and `sequence` and `pattern` only make counters. Curated lookup tables
  (keywords, sample questions, email templates, intents, lookup text) are therefore a problem. See
  *Key decisions*.
- Existing tests assert the exact set of shipped examples (`tests/test_docker_files.py`), so they
  change with this feature.
- Schema must load into SQLite (the target for a local demo) and be valid SQL Server DDL, like the
  other examples.

## Architecture

### Files

```
examples/cashbot/
  project.yaml            name: Example-CashBot
  schema.sql              the fictional DDL
  config.yaml             volumes, distributions, per-column generators, rules, presets
  packs/cashbot.yaml      domain pack: vocabularies, text templates, identifier formats
  queries/NN_<proc>.sql   one reference query per stored procedure (SQLite dialect)
  README.md               what is fictional, how the tables map to CashBot (short)
tests/test_cashbot_example.py
```

### Tables (about 38)

| Group | Tables | Purpose |
|---|---|---|
| Organisation | `offices`, `departments`, `positions`, `employees` | Attorney and staff lookups; account managers; users (by e-mail) |
| Clients and matters | `clients`, `client_contacts`, `matters`, `matter_attorneys` | Client status and credit hold, collection attorney and account manager, billing contacts; attorney roles (originating, billing, responsible) |
| Work | `time_entries`, `cost_entries` | Hours by matter and week (hours chart), unbilled work (WIP fees and costs) |
| Billing | `invoices`, `invoice_lines`, `billing_documents` | Invoices with fee and cost lines per matter; file paths for "send me a copy of invoice X" |
| Cash | `payments`, `payment_allocations`, `retainer_deposits`, `retainer_applications`, `credit_memos`, `write_offs` | Receipts and unapplied cash, retainer balance, credit memos, write-offs |
| Documents | `netdocs_documents`, `engagement_letters` | Stand-in for the document system and engagement-letter approval |
| Templates | `email_templates`, `lookup_data` | HTML e-mail bodies by name; named text blocks (for example confidentiality wording) |
| Chatbot | `chatbot_keywords`, `fraud_keywords`, `sample_questions`, `sample_question_types`, `user_personalization`, `testers`, `rag_bypass`, `user_access`, `matter_upload_fields`, `chatbot_intents` | Settings and curated lists the bot and UI read |
| Cosmos-shaped | `query_logs`, `document_logs`, `promissory_note_values`, `promissory_note_lines`, `interest_rates`, `bot_error_logs` | Flat versions of the items CashBot keeps in Cosmos DB: history and feedback, credit-memo document log, promissory-note calculations (the nested list becomes a child table), interest-rate settings, bot errors. Export as JSON to seed a Cosmos-like store |

Derived figures are not stored: outstanding balance, AR fees and costs, aging buckets, WIP, retainer
balance, and unapplied balance are computed by the reference queries from base facts, as a real
stored procedure would.

### Contract coverage

Each stored procedure CashBot calls (inventoried from the source: parameters and result columns) maps to
tables as follows. This is the acceptance list for the reference queries.

| Stored procedure | Result needed | Tables |
|---|---|---|
| `_sp_ChatBot_LookupClient`, `_PromptLookupClient` | client code, name, uno, status | `clients` |
| `_sp_ChatBot_LookupMatter` | matter code, name, uno (by client) | `matters`, `clients` |
| `_sp_ChatBot_LookupTimekeeper` | employee name, code, display value | `employees` |
| `_sp_ChatBot_LookupDept`, `_LookupOffice`, `_LookupTimekeeperPosition` | name, code, display value | `departments`, `offices`, `positions` |
| `_sp_ChatBot_GetResultsByIntent_RAG` | one text answer per intent, by client, matter, dates, office, dept, employee, role, invoice number, position | all finance tables; see *Intents* |
| `_sp_ChatBot_LookupFiles` | file path, number, e-mail subject and body | `billing_documents`, `invoices`, `employees` |
| `_sp_ChatBot_GetWorkedHrsByMatter` | week, hours, timekeepers that week, total timekeepers | `time_entries` |
| `_sp_ChatBot_GetToolsInfo`, `_sp_Get_CreditMemoInfo` | AR fees and costs, WIP, retainer and unapplied balance, collection attorney, address; credit memo lines | `invoices`, `invoice_lines`, `payments`, `time_entries`, `cost_entries`, `retainer_deposits`, `retainer_applications`, `credit_memos`, `clients`, `employees` |
| `_sp_Get_DownloadedGooglePaymentDetails`, `_sp_ChatBot_GetMatterUploadedData`, `_GetMatterUploadParameters` | bulk payment-file and matter-upload look-ups | `payments`, `invoices`, `matters`, `matter_upload_fields` |
| `_sp_ChatBot_GetKeywords`, `_GetChatBot_Keywords`, `_GetFraudKeywords` | keyword lists | `chatbot_keywords`, `fraud_keywords` |
| `_sp_ChatBot_GetSampleQuestions` | sample questions, by client and matter | `sample_questions` |
| `_sp_ChatBot_GetUserPersonalization`, `_GetTesters`, `_GetRAGBypass`, `_CheckUserAccess` | per-user settings and access | `user_personalization`, `testers`, `rag_bypass`, `user_access` |
| `_sp_ChatBot_GetEmailTemplates`, `_sp_Chatbot_GetLookupData` | template name and body; named text block | `email_templates`, `lookup_data` |

### Intents

The answer text for each intent (`BillingOutstanding`, `InvoiceHistory`, `BillingRecent`, `SOA`, the
accrual, collection, reminder, demand and retainer templates, `ClientType` red hold, `EngagementLetter`,
`FileCopy`, `CreditMemoFileCopy`, and so on) is composed inside the real procedure, which we cannot see.
Our reference queries return the *facts* an intent needs (rows and totals), not the final wording.
`chatbot_intents` lists the intents the schema supports.

### Generation approach

- Dimension tables first (offices, departments, positions, employees), then clients and matters, then
  time and cost, then invoices and their lines, then cash. Totals use the `aggregate` generator
  (invoice total = sum of its lines; line amounts = sums of the time and cost rows that feed them, as in
  `Example-Legal`).
- Dates depend on other dates (`date_offset`): matter opens after client, work after assignment, invoice
  after the work, payment after the invoice, credit memo and write-off after the invoice.
- Aging spread comes from invoice dates over about 3 years and a payment probability that falls with age.
- A domain pack supplies names, matter vocabulary, cost descriptions, memo and write-off reasons, and
  letter-style text.
- Presets: `demo` (about a tenth, small lookups stay at least a handful), `load-test` (five times), and
  `one-big-client` (one client with many matters, for demoing aging and collections).

## Key decisions and alternatives

| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Schema source | Invent a fictional schema from CashBot's data contract | Import the real DDL; copy table names | The real design is not in hand and must not leak; the contract is all CashBot needs. Importing real DDL is allowed by CLAUDE.md (DDL only) but is the owner's call, and would not change the plan much |
| Derived figures | Compute in reference queries | Store balances in tables | Stored balances can disagree with the facts; computing them keeps the data consistent and mirrors how procedures work |
| Payments vs invoices | **Decided by the spike (2026-11-19):** payments are applied to invoice *lines* through `payment_allocations`. A line's `amount` is plain. An allocation picks its line with `match: candidate.client_id = payment.client_id AND candidate.amount >= applied_amount AND candidate.posted_on <= payment.payment_date`, and one allocation per line (UNIQUE). Line and invoice `paid_amount`, and a payment's applied amount, are `aggregate` sums. Lines carry `client_id` (via `match` to the invoice's client), `line_type` (fee or cost) and `posted_on` (`date_offset` from the invoice date) | Rule `payment <= invoice total` (invoice totals are computed after their children, so a rule cannot see them); one payment per invoice; no cap | The prototype (5 tables, 770 rows) validated, and SQL checks found no overpaid line or invoice, no client mismatch, totals equal to their parts, no payment before the line it pays. Known limit: an allocation is at most its line, so most paid lines are paid in part and few exactly in full; the share paid is tuned by the allocation count |
| Fixed lookup rows (keywords, sample questions, templates, intents, lookup text) | **A: add "fixed rows" to the tool** (owner decision, 2026-11-19), in its own spec | B: ship them as a separate INSERT script. C: approximate with `choice` and pack templates | Exact, unique, validated rows in one command; useful to any project with lookups |
| Reference queries | SQLite dialect, one file per procedure, run by a test | Skip; document only | A test is the only proof the schema covers the contract |
| Cosmos-shaped data | In v1 (owner decision, 2026-11-19): flat tables, exported to JSON | Leave out; feed the history grid from a demo layer | One project covers all the data CashBot reads; the history grid and feedback screens need it |
| Name | `Example-CashBot`, folder `examples/cashbot` | `Example-Finance` | Says what it is for |

## Risks and open questions

1. **Fixed rows: decided.** Option A. The tool gains a table-level `rows:` list (see
   `docs/specs/fixed-rows/`). The lookup tables wait for that feature (plan task 2).
2. **Payment and invoice consistency** may not be achievable with row-level rules alone (see decisions).
   The spike in the plan settles it before anything else is built. Fallback: payments are generated
   per invoice from a bounded range and a rule rejects any overpayment.
3. **Size and runtime.** About 30 tables and 25k+ rows; validation cross-table rules are the slow part.
   The `demo` preset keeps the loop fast.
4. **Realism of the "answer" text.** Reference queries give facts, not CashBot's wording. Anyone building
   a mock must write the wording themselves.
5. **Cosmos-shaped data: decided.** Included. A nested value (the promissory-note lines) is a child
   table; export to JSON is flat, so a loader must nest it again if a Cosmos-like store needs that.
6. **Open question for the owner:** should the real DDL, if available, be compared to this schema later
   to refine it? (Only DDL, never data.)

## Success criteria

- `synthgen validate examples/cashbot/config.yaml` passes with 0 errors in every group, including the leak check.
- `synthgen load ... --sqlite` creates all tables; the `demo` preset runs in well under a minute.
- Two runs with the same seed produce identical output; a different seed produces different data.
- `tests/test_cashbot_example.py` runs every reference query against the demo dataset and checks each
  returns the columns listed in the contract table, with at least one row where data is expected.
- Spot checks hold: no invoice is paid beyond its total; unapplied cash is never negative; every
  credit memo and write-off points at a real invoice; hours-by-week queries return data for the busiest matter.
- The full test suite and `ruff` pass; the shipped-examples test lists `Example-CashBot`.
- README and docs mention the new example and state plainly that it is fictional and not CashBot's real schema.
