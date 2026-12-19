# Example-CashBot

A **fictional** schema, config and set of reference queries shaped like the data a finance chatbot
reads: client, matter and attorney look-ups, invoices, payments, retainers, credit memos, write-offs,
hours, e-mail templates, keywords and per-user settings, plus flat versions of the items the bot keeps
in a document store (query log, interest rates, promissory-note values).

It is **not** the real CashBot database and copies nothing from it. Table and column names are
invented; only the *shape of what the bot reads* is matched. All names, numbers and text are generated
or written here, and use reserved or clearly fictional values (`example.com`, `employee0001@...`).

## What is in this folder

| File | What it is |
|---|---|
| `schema.sql` | 39 tables. Derived figures (outstanding, aging, WIP, retainer balance) are not stored. |
| `config.yaml` | Volumes, distributions, generators, rules, and presets `demo`, `load-test`, `one-big-client`. |
| `packs/cashbot.yaml` | Vocabulary, text templates and identifier formats. |
| `queries/*.sql` | One reference query per stored procedure the bot calls (SQLite dialect), plus the facts behind each intent. Each file's header names the procedure, its parameters and its result columns. `tests/test_cashbot_example.py` runs them all. |

This repo only generates the data. Loading it into a SQL Server LocalDB database, the 25 stored procedures simulated in
T-SQL over it, and the scripts that run the CashBot app against that database are in the separate
**CashBotLocalHelpers** repo.

Lookup tables (departments, positions, e-mail templates, keywords, sample questions, per-user
settings, intents, and so on) use **fixed rows**: they hold exactly the rows written in `config.yaml`
whatever the preset. Everything else is generated.

## Try it

```
synthgen validate examples/cashbot/config.yaml
synthgen load examples/cashbot/config.yaml --sqlite out/cashbot.db --preset demo
sqlite3 out/cashbot.db < examples/cashbot/queries/30_intent_billing_outstanding.sql   # set :client_code first
```

Use the `demo` preset for about 4,000 rows in a second; the default is about 37,000 rows.

## How the finance tables fit together

- An **invoice** has **lines** (fee or cost) for the client's matters. The invoice total and paid
  amount are sums of its lines.
- A **payment** is applied to individual invoice lines through `payment_allocations`: at most once per
  line, for no more than the line's amount, never before the line was posted, and only to the paying
  client's lines. So nothing is ever overpaid. Most paid lines are paid in part.
- **Unbilled work** (WIP) is time and cost entries not yet attached to an invoice line.
- **Retainer** deposits are used or refunded through `retainer_applications`: at most once per deposit and never for more than it, so a balance is never negative.

## Known limits

- The cosmos-shaped tables (`query_logs` and friends) are loosely coupled to the rest: their codes and
  e-mails are drawn from small fixed lists, not from the generated clients.
- `promissory_note_lines` figures are random; end balance is not computed from begin balance and interest.
- Some invoices (well under 1%) have no lines, so a total of 0. Queries that list money owed skip them.
