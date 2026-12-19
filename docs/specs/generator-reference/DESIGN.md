# DESIGN: Generator reference (an entry, example and one-click use for every generator)

**PRD:** Pending — no formal PRD yet
**Branch:** feature/generator-reference
**Status:** Implemented

## Problem and audience
There are 25 column generators. The user guide describes them in one hand-written table, Settings > Columns shows a one-line
description, and the Help page mentions only a few. Nothing ties the table to the code, so it can drift, and a search for one
generator (for example `date_offset`) lands on the whole table. People choosing how to fill a column (analysts, project owners)
need, for each generator: what it is for, what it needs, and a working example they can start from.

## Goals
- **One source of truth in the code.** Each generator carries its description, a short "use it for" note, its settings, and an
  example column setting. The guide, the app and the search all read from it.
- **The guide gets an entry per generator** (its own section, so a search lands on it) plus an overview table, both
  **generated from the code**, with a test that fails if the guide differs from the code.
- **Settings > Columns** shows, under the generator dropdown: the description, the "use it for" note, the example and a link to
  the full entry, with a **Use this example** button.
- **A Generator reference page** lists every generator with its example, filterable by column type and by text, linked from
  Settings and the Help page.
- **Found by the guide search** (and so by the assistant, which reads the same guide).
- A **test fails when a new generator has no example or note**, so the reference cannot fall behind again.

## Non-goals
- No change to how any generator works, to the config format, or to the generated data.
- Examples use invented placeholder values only (reserved or fictional ranges); no real names, no screenshots per generator, no
  video.
- No in-page "try it" that generates sample values (the Preview tab already does that).
- The rules authoring guide is not rewritten; it gets a pointer to the reference.

## Constraints
- CLAUDE.md data rules: examples contain only placeholders (for example `C-{n:06d}`, `example.com`, 555-01xx); a test checks the
  examples against the same reserved-range rules the generators follow where applicable.
- Strict CSP and text-only drawing in the page (no `innerHTML`, no inline styles). The example is shown as text.
- Existing configs behave identically. "Use this example" is an ordinary Settings edit to the user's own draft.

## Architecture
- **Code (`config/generators.py`):** `GeneratorSpec` gains `use_for: str` and `example: dict`. The example is a complete column
  setting, such as `{generator: int_range, min: 1, max: 100}`; it must pass the config's own schema. `GENERATORS` stays the one
  list. The catalogue endpoint (`/api/catalogue`) returns the two new fields with the description and settings it already returns.
- **Guide generation (`scripts/build_generator_reference.py`):** writes the section between `<!-- generators:start -->` and
  `<!-- generators:end -->` in `docs/guide/USER-GUIDE.md`: one overview table, the settings every generator accepts, then per
  generator a `#####` entry (what it fills, what it does, when to use it, its settings with defaults and which are required, and
  the example in a YAML block). A test regenerates it and compares; the existing sync script and test keep the package's copy
  of the guide identical.
- **Search:** the guide splitter reads headings to level five, so each entry is its own section, with the route of the Columns
  settings. Search tests gain questions that must find a generator's entry.
- **Settings > Columns:** the description line is followed by the "use it for" note, the example (drawn as text), the **Use this
  example** button and a link to the entry. The button sets the column's settings to the example in the user's draft (it
  replaces what is there, and says so); it is undone like any change, from My changes.
- **Generator reference page (`#/generators`, `#/generators/<name>`):** reads the catalogue; one card per generator (name, what
  it fills, description, use-for note, settings, example); a filter by column type and a text filter; the page for a name
  scrolls to its card. Linked from the Columns tab and the Help page, not added to the main navigation.

## Mockups
Drawn in the app's own styling with real generator data from the code. The final screens may differ in detail. The editable
pages are in `mockups/*.html`.

**1. Settings > Columns.** Under the dropdown, the description is followed by when to use the generator, the example, a **Use this
example** button and a link to the full entry.

![Settings > Columns](mockups/01-settings-columns.png)

**2. The Generator reference page** (`#/generators`, here opened at `#/generators/date_offset`). Filter by column type and by
text; each generator is a card with what it fills, what it does, when to use it, its settings (* required) and an example.

![Generator reference page](mockups/02-generator-reference.png)

**3. Search finds the entry.** Each generator is its own guide section, so searching for what you want to do lands on the right
one, with Open, a link to the reference, and the entry's text on the spot.

![Search finds the entry](mockups/03-search-finds-the-entry.png)

**4. What "Use this example" does.** If the column already has settings the button asks first and says what will be replaced; after
it is applied it says the settings still pass the check and links to My changes. A generator that depends on something else (a
text pool, here) says what it needs.

![Using an example](mockups/04-use-this-example.png)

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Source of truth | The generator definitions in code | Hand-written guide only; a separate data file | The code already holds each generator's description and settings, and the app reads them; adding the example there means one edit updates every place |
| The guide | Generated between markers, with a test | Hand-maintained | The existing table drifts silently; a test makes drift a failure |
| Search granularity | One `#####` section per generator | Keep one table | Search should land on the generator asked about |
| In-app places | Columns tab, a reference page and search | Only one of them | Chosen: help where you work, a place to browse, and a way to find |
| Using an example | A button that sets the column's settings in the draft | Read-only text | Saves typing setting names; it is a normal reversible draft edit |
| Navigation | Links from Columns and Help | A new main nav item | Keeps the top bar short; the page is a reference, not a step in the workflow |
| Example values | Neutral placeholders | Realistic-looking values | Data rules; an example must never look like real data |

## Risks and open questions
- **Losing detail:** the hand-written table may say more than the code's one-line descriptions for some generators. The build
  compares old and new and moves anything lost into the "use it for" note or the description before the table is replaced.
- **Examples that look valid but fail** (for example a generator that needs a pool or a sample file): the test validates every
  example against the config schema and generates data with it where the generator is self-contained; the rest are listed in the
  test with the reason, and are checked by the schema only.
- **Replacing settings with one click:** the button overwrites that column's current settings. The label says so and the change
  can be undone from My changes. If this is too easy to do by mistake, a confirmation can be added.
- **The guide gets longer** (25 entries), which also makes the assistant's retrieval slightly different; the search question set
  is re-run and extended.
- **Heading depth:** extending the guide splitter to level five could change how other sections split; the existing search tests
  guard it.

## Success criteria
- A search for a generator's name (for example `date_offset`, `pattern`, `foreign_key`) returns that generator's entry first.
- Every one of the 25 generators has a description, a "use it for" note, its settings and a valid example, and adding a generator
  without them fails a test.
- The generated guide section equals the one in the file, and the package's copy of the guide equals `docs/guide/USER-GUIDE.md`.
- In Settings > Columns, choosing a generator shows its note and example; **Use this example** puts exactly that setting in the
  user's draft, the settings still pass the check, and it appears in My changes.
- The reference page shows all generators, filters by column type and text, and a link to `#/generators/<name>` opens at that
  generator.
- No example contains anything that could be a real name, number or address; existing tests still pass and generated data is
  unchanged.
