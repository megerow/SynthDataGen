# Authoring configs and rules

A config is a YAML file that tells SynthDataGen how to build one synthetic dataset. You edit it
like code: change a file, check it, look at the result, get it reviewed.

> **Data rule.** Configs, rules, and examples contain only invented values and cleared
> aggregate figures (ranges, medians, percentiles). Never paste real client, matter, or
> personnel names, numbers, or text into a config, a rule, or an issue.

## One-time setup

1. Install the **YAML** extension (`redhat.vscode-yaml`). VS Code offers it when you open the
   repo (see `.vscode/extensions.json`).
2. Open any file under `examples/` or `config/`. The repo's `.vscode/settings.json` attaches
   `schema/config.schema.json` to it, so you get autocomplete, hover help, and red squiggles
   as you type.
3. A config outside those folders can opt in with this first line:
   `# yaml-language-server: $schema=<relative path>/schema/config.schema.json`

## The loop

```
edit YAML  ->  synthgen validate-config my.yaml  ->  synthgen validate my.yaml
           ->  synthgen generate my.yaml --out out/try  ->  look at the data
           ->  commit on a branch, open a pull request
```

> Analysts can do most of this in the web app (see [user-guide.md](user-guide.md)); this guide is
> for editing the config file directly. `synthgen summarize my.yaml` shows samples and how the
> result compares with your settings.

`validate` generates the dataset in memory and runs every check: integrity, rules, cross-table
rules, distributions, the leak check, and approved text pools. A failed check stops `generate`
and `load` before anything is written.

`validate-config` goes beyond what the editor can check. It parses your DDL, then confirms that
volumes, columns, distribution names, and rule expressions refer to things that exist. Every
problem is reported as `file:line: message`. Use `--strict` to fail on warnings too.

## Anatomy of a config

```yaml
# yaml-language-server: $schema=../../schema/config.schema.json
version: 1                 # config format version, always 1 for now
seed: 20261112             # same seed + same config = same dataset

schema:
  ddl: schema.sql          # T-SQL DDL, path relative to this file
  break_fks: []            # only to break a table cycle (see below)

default_volume: 100        # rows for tables not listed below (optional)
volumes:                   # rows per table
  clients: 200
  matters: 600
```

Every table in the DDL needs a row count, either in `volumes` or through `default_volume`.

### Column generators

Every generator, with what it is for and an example, is in the user guide under Generators and on the Generator
reference page in the app (Help).

Under `tables:` you choose how a column is filled. Columns you don't mention get a default
based on their type: foreign keys pick an existing parent row, an integer primary key counts up,
a column with a `CHECK (col IN (...))` list picks from that list, and anything else gets a
placeholder value you will probably want to replace.

```yaml
tables:
  clients:
    columns:
      client_number: {generator: pattern, pattern: "C-{n:06d}"}   # C-000001, C-000002, ...
      name:          {generator: company_name}
      status:                                                      # weights, not percentages
        generator: choice
        values: {active: 0.7, inactive: 0.2, archived: 0.1}
      opened_on:     {generator: date_range, start: "2005-01-01", end: "2024-12-31"}
```

The editor lists every generator and its settings. The generator must suit the column: for
example `int_range` fills integer columns, and `date_range` fills date columns. The validator
tells you when they don't match.

Quote anything YAML might misread: dates (`"2005-01-01"`), and patterns containing `{`.

### Fixed rows (`rows`)

Lookup tables need exact values. Give the table a `rows` list instead of generators:

```yaml
tables:
  statuses:
    rows:
      - {code: NEW,    label: New}
      - {code: ACTIVE, label: Active, since: "2021-06-30"}
```

The row count is the length of the list (no `volumes` entry needed). Columns left out are generated as usual.
A fixed table is not scaled by presets and is not touched by edge cases. Do not set a column in both `rows` and
`columns`, and do not set a foreign-key column here. The `listed` generator (`values: [...]`) fixes one column.

### Distributions

Name a shape once, then reference it. Use cleared aggregates only.

```yaml
distributions:
  matters_per_client: {type: lognormal, median: 2, p90: 9}   # p90 must exceed median

tables:
  matters:
    columns:
      client_id: {generator: foreign_key, distribution: matters_per_client}
```

### Rules

A rule is a condition every generated row must satisfy. It is written as a T-SQL predicate over
the columns of one table, the same style as a `CHECK` constraint.

```yaml
rules:
  - name: matter_closed_after_opened       # unique within the file
    table: matters
    expression: closed_on IS NULL OR closed_on >= opened_on
    description: A matter cannot close before it opens.
```

The validator parses the expression and rejects unknown columns. Rules that restate a `CHECK`
constraint in the DDL are harmless but redundant; use rules for conditions the database
doesn't enforce.

### Rules that read a parent row

A rule can look at the row a foreign key points to. Name the foreign key under `via` (give it an
alias) and use `alias.column`:

```yaml
rules:
  - name: matter_opens_after_client
    table: matters
    via: {client: fk_matters_client}           # alias -> a named foreign key on `matters`
    expression: opened_on >= client.opened_on  # a matter cannot open before its client
```

If the foreign key is NULL the parent columns are NULL, and (as in SQL) the rule is then neither
true nor false, so it passes. The foreign key must have a name in the DDL
(`CONSTRAINT fk_matters_client FOREIGN KEY ...`).

### Picking parents that fit (`match`)

A plain foreign key picks any parent. When a child must pick a *particular kind* of parent, give
the key a `match` condition. The parent being chosen is called `candidate`:

```yaml
tables:
  invoice_lines:
    columns:
      matter_id:
        generator: foreign_key
        via: {invoice: fk_invoice_lines_invoice}      # the invoice this line belongs to
        match: "candidate.client_id = invoice.client_id"   # only that client's matters
```

Conditions made of equalities are indexed, so this stays fast even when only one parent in a
hundred qualifies. If no parent qualifies, a NOT NULL key makes the row be redrawn, and a nullable
key stays NULL (so it can have *more* NULLs than its `null_rate`). A match can also read columns
of the same row (`candidate.matter_id = matter_id`); those are drawn first.

### Dates that depend on other dates (`date_offset`)

```yaml
tables:
  matters:
    columns:
      opened_on:                                   # on or after the client relationship starts
        generator: date_offset
        from: client.opened_on                     # alias.column (needs `via`) or a column name
        via: {client: fk_matters_client}
        min_days: 0
        max_days: 2500
        not_after: "2025-06-30"                    # optional: never later than this
      closed_on:                                   # 30 to 1500 days after the matter opened
        {generator: date_offset, from: opened_on, min_days: 30, max_days: 1500, null_rate: 0.5}
```

`not_after` shortens the range rather than clamping, so dates do not pile up on the limit. If
the source is NULL the result is NULL. `min_days` can be negative (a conflict check before the
matter opens).

### Totals computed from child rows (`aggregate`)

```yaml
tables:
  invoice_lines:
    columns:
      amount:                                      # sum of hours x rate of this line's entries
        generator: aggregate
        function: sum                              # sum | count | min | max | avg
        table: time_entries                        # the child table
        fk: fk_time_entries_line                   # the child's foreign key to this table
        expression: hours * rate                   # not needed for count
  invoices:
    columns:
      total_amount:                                # sum of the line amounts, which are themselves
        {generator: aggregate, function: sum,      # aggregates; the engine orders them correctly
         table: invoice_lines, fk: fk_invoice_lines_invoice, expression: amount}
```

Aggregates follow SQL: NULL values are ignored, and a row with no children gets 0 (use
`empty: null_value` on a nullable column to get NULL instead; write `null_value`, not `null`).
They are computed after all rows exist and then checked against NOT NULL, column precision,
CHECKs, and rules; a derived value that breaks one stops the run with the table and row.
Rules that read an aggregate column are checked after it is computed, not while rows are drawn.

**Protected columns.** Edge-case injection never touches a column that another value is derived
from (the source of a `date_offset`, the columns an aggregate reads, parent columns read by a
rule or `match`), or the derived column itself. That keeps relationships intact.

### Edge cases

```yaml
edge_cases:
  rate: 0.01                                 # 1% of eligible values
  kinds: [null_value, long_string, unicode, boundary_date]
```

Write `null_value`, not `null`: YAML reads a bare `null` as "nothing", and the validator rejects
it.

### Breaking a table cycle

If table A references B and B references A, the validator names the foreign keys involved.
Pick one whose columns allow NULL and list its name under `schema.break_fks`. That key is
filled in a second pass.

### Safety settings

Built-in safety settings (the denylist, allowed targets, approved AI providers) are not in your
config and can't be changed from it. You can only **add** terms to be blocked:

```yaml
safety:
  extra_denylist_files: [terms/extra-blocked-names.txt]   # relative to this file
```

## Common errors

| Message | Fix |
|---|---|
| `unknown setting 'x' under 'y'` | Typo, or a setting that doesn't exist; use autocomplete. |
| `'max' is required` | The generator needs that setting; hover the generator name. |
| `generator 'sequence' cannot fill a NVARCHAR column` | Pick a generator that suits the column type. |
| `no volume for table(s): ...` | Add them under `volumes` or set `default_volume`. |
| `foreign-key cycle between tables ...` | Add a nullable foreign key to `schema.break_fks`. |
| `rule ... uses unknown column(s)` | Check spelling; rules see only their own table's columns. |
| `invalid YAML` | Usually indentation or an unclosed bracket; the line number is given. |
| `... has no named foreign key 'fk_x'` | `via`, `match`, `fk` use the constraint name from the DDL. |
| `... uses unknown column(s): client.nope` | The alias is defined under `via`; check the column name. |
| `... columns read each other in a cycle` | Two columns each need the other first; remove one read. |
| `... a derived value breaks a constraint` | An aggregate produced a value a CHECK/rule rejects. |
| `no valid row after 50 attempts` | A rule or `match` can almost never be met; relax it or widen the data it depends on. |

## Review checklist for a config change

- Only invented values and cleared aggregates, with no real names or figures.
- `synthgen validate-config --strict` passes.
- Small run generated and the Data Preview looks plausible.
- Distribution changes cite the source of the cleared aggregate in the pull request.
