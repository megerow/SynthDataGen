# DESIGN: Entity-relationship diagram (Mermaid) of the project

**PRD:** Pending — no formal PRD yet
**Branch:** feature/relationship-erd
**Status:** Approved

## Problem and audience
A project's data model is only visible as a list of tables and a Relationships table. For a schema like
Pitchbook (28 tables, no constraints in the DDL, links added by hand) there is no way to see which tables
connect, check that a declared link is what was meant, or show the model to someone else. Project owners and
drafters want a diagram built from the links the tool knows about (DDL keys plus declared links).

## Goals
- A new **Diagram** tab on the project screen that draws the project as a Mermaid `erDiagram`.
- Uses the links of the chosen configuration, including the user's draft, with DDL keys and declared
  links told apart (declared links drawn dashed).
- Table filter so a large schema stays readable: all tables, one schema (such as `PB`), or "this table
  and its neighbours (1 or 2 steps)". Default for a project over a set size is not "all".
- Column detail switch: keys only (primary key and linked columns; default) or all columns.
- Output: rendered in the page, **Copy Mermaid text**, **Download .mmd**, **Download SVG**, **Download PNG**.
- Works offline: the Mermaid library is bundled with the app, no network call.

## Non-goals
- No editing of links by clicking on the diagram; links stay on Settings → Relationships.
- No guessing of links from column names (tables with no links appear as separate boxes).
- No generated or preview data in the diagram: only table names, column names and types, keys.
- Nothing written to the DDL, the config, or any database. No new config keys.
- No diagram in the exported project bundle, and nothing sent to the AI assistant.

## Constraints
- Deterministic text: same schema and config give byte-identical Mermaid text (sorted tables, columns in
  DDL order), so it can be diffed and kept in docs.
- No LLM, no database connection (CLAUDE.md hard rules). Names only.
- Mermaid is MIT licensed: ship its LICENSE file next to it, as is done for Bootstrap and Bootstrap Icons.
- The app sends a strict CSP (`security.py`: `script-src 'self'; style-src 'self'`). See Risks.
- Identifiers in the text must be made safe for Mermaid (schema-qualified names such as `PB.Company`,
  names with spaces or punctuation like `"VC Name"`), and must never allow injected diagram syntax or HTML.

## Architecture
**Text generation (server, Python, tested).** New module `src/synthgen/erd.py`:
`build_erd(schema, *, tables=None, detail="keys") -> str`.
- One entity per table: `PB_Company["PB.Company"] { string CompanyID PK ... }`. Entity ids are the full name
  with non-alphanumerics replaced by `_` (collisions get a numeric suffix); the real name is the label.
- Column rows show type (reduced to a short Mermaid-safe token), name (quoted or sanitised), and `PK` / `FK`
  markers. Composite keys mark every column.
- One relationship per key: `PB_Company ||--o{ PB_Deal : "CompanyID"`. Parent side is exactly one when the
  child columns are NOT NULL, zero-or-one when nullable. Child side is zero-or-more (the usual case), and
  one-to-one when the child columns are the child's whole primary key. Declared links use `..` (dashed).
- Filtering by tables or neighbourhood is applied before emitting, so the text only holds what is shown.

**Endpoint.** `GET /api/projects/{name}/erd?config=&tables=&schema=&around=&depth=&detail=` returns
`{mermaid, tables, links, truncated}`. It reuses the schema with declared links already applied
(`UiService.tables` does this today). A cap (about 60 entities) returns `truncated: true` with the reason so
the page asks the user to narrow the filter instead of freezing the browser.

**UI.** New `ui/static/erd.js` (`erdTab`), added to `TABS` in `project.js`. Controls: scope, schema, depth,
detail. Renders with a bundled `ui/static/vendor/mermaid.min.js`, loaded only when the Diagram tab is first
opened. Mermaid runs with `securityLevel: 'strict'` and no HTML labels. SVG and PNG downloads are made in the
browser from the rendered SVG; Copy and .mmd use the server text.

**Hosting of the render (CSP).** Confirmed by the spike (below): Mermaid 13 colours its SVG through CSS
variables in an inline `style` *attribute*, which `style-src 'self'` blocks, so under today's policy the
relationship lines vanish and the labels turn black. The diagram is drawn inside a same-origin viewer
route (`/erd-view`) that is shown in `<iframe sandbox="allow-scripts">` (no `allow-same-origin`). The viewer
sends its own headers, in place of the app's (the middleware adds a CSP and `X-Frame-Options: DENY` to every
response, and two CSPs combine to the stricter one):
`default-src 'self'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' data:;
frame-ancestors 'self'; base-uri 'none'; form-action 'none'` and `X-Frame-Options: SAMEORIGIN`.
Only inline style *attributes* are allowed, only on that page; scripts and `<style>` elements stay blocked.
The page text reaches the viewer by `postMessage` from the parent (no API call from the sandbox, no token
inside it); the viewer posts the rendered SVG back, and the parent builds the SVG and PNG downloads.
Every other page keeps today's policy.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Delivery | Render in the app, plus text, .mmd, SVG and PNG exports | Text only | Chosen by the owner |
| Where the text is built | Python `erd.py` | Build in JavaScript | Testable with the existing pytest suite (no JS runner in the repo); same text for the API and any later CLI command |
| Large schemas | Filter (schema, neighbourhood) + cap + keys-only default | Always draw everything | 28 tables with ~40 columns each is unreadable and slow to lay out |
| Link source | DDL keys + declared links of the chosen config/draft | DDL keys only | The point is to show links the DDL lacks; draft included so the diagram checks a change before it is adopted |
| Mermaid library | Bundled, loaded on demand | CDN; a hand-written SVG layout | Offline and allowlisted environment; the owner asked for Mermaid |
| Render isolation | Separate same-origin viewer with its own CSP | Weaken the CSP for all pages; strip styles | Keeps the relaxation to one page and to styles only |

## Spike results (2026-12-17)
Headless Edge against a throwaway server that applied each policy; Mermaid 13.0.0 (MIT, `dist/mermaid.min.js`,
2.66 MB, self-contained, no `eval`, no network calls) from the npm package.
| Policy for the viewer | Result |
|---|---|
| App's current (`style-src 'self'`) | Renders boxes only: no relationship lines or markers, edge labels solid black. Not usable |
| `style-src 'self' 'unsafe-inline'` | Correct, including dashed declared links |
| `style-src 'self'; style-src-attr 'unsafe-inline'` | Correct, identical. Chosen: narrower, `<style>` elements stay blocked |
| Narrow policy in a sandboxed iframe, text in by `postMessage`, SVG out by `postMessage` | Correct; no script violations; parent built a PNG from the SVG with colours and lines intact |
| Viewer sent with `X-Frame-Options: SAMEORIGIN` and `frame-ancestors 'self'` | Frames correctly |
Also learned, to carry into `erd.py` and `erd.js`:
- The SVG has no `<style>` element and no `foreignObject`, so SVG and PNG export work.
- ER attribute names cannot be quoted: `string "VC Name"` is a syntax error in Mermaid 13. Write a sanitised name
  (`VC_Name`) and put the real name in the trailing comment (`string VC_Name "VC Name"`).
- The rendered SVG is sized `100%` in some modes; set a pixel width and height from the `viewBox` before
  turning it into a PNG, or the image comes out thumbnail-sized.
- The browser did not report the blocked style attributes as violation events, so tests must check the
  rendered result (a headless-browser check), not wait for a violation.

## Implementation findings (2026-12-17)
Learned while building it, against the real app (headless Edge, `scripts/check_erd_render.py`):
- **Why `style-src-attr` is kept.** The spike inserted the SVG with `innerHTML`; inline style attributes in
  *markup* are what the policy blocks. The shipped viewer builds nodes (`DOMParser` into `importNode`), and
  Chromium (Edge) then paints the diagram correctly even under the strict `style-src 'self'`. The narrow
  relaxation is therefore not needed in Chromium, but it is kept as a safety net because Firefox and Safari
  were not tested. If those browsers are confirmed to work without it, remove it from `VIEWER_CSP`. The
  browser check was shown to fail (0 of 3 lines painted) when the viewer inserts markup and the relaxation is
  absent, so that regression would be caught.
- **Classic scripts only in the viewer.** The sandboxed frame has an opaque origin; a module script is
  fetched with CORS and would not load.
- **Hosted mode is untested.** A sandboxed frame without `allow-same-origin` makes its sub-requests
  cross-site, so a sign-in proxy that relies on a `SameSite=Lax` cookie may not receive it for the viewer's
  script requests. Not testable here; the tab shows "the diagram viewer did not start" after 10 seconds and the
  text version still works. If it happens, add `allow-same-origin` to the frame's sandbox (the viewer's CSP
  still blocks inline script) after weighing the loss of isolation.
- **`--virtual-time-budget` is unusable** for this check (it does not wait for an out-of-process sandboxed
  frame), so the check drives the browser in real time over the DevTools protocol with a small standard-library
  client, and also clicks the three download buttons and checks the files.
- **Line selector.** In Mermaid 13 the relationship lines are `.edgePaths > g > path`; the markers are paths
  inside `g.marker`. The viewer reports how many lines are painted (computed `stroke`) so the check can see them.

## Risks and open questions
- **CSP vs Mermaid styles:** resolved by the spike for Mermaid 13.0.0; a later Mermaid upgrade must repeat
  the check (keep the harness steps in the user guide's developer notes or a script).
- **Library size and updates:** about 2.7 MB added to the wheel and Docker image; pin 13.0.0 and record the
  licence. Put `mermaid.min.js` and its `LICENSE` directly in `ui/static/` next to Bootstrap: the package-data
  entry `ui/static/*` does not reach subfolders.
- **Mermaid limits:** ER layout gets slow and tangled beyond about 40 entities; the cap and filters are the
  mitigation, not a fix. Wide tables in "all columns" mode will be very tall.
- **Name safety:** schema-qualified names, spaces, quotes and unicode must not break or inject syntax. Needs
  a table of tests (including `"VC Name"` and `Contact(s) Email Address` from the Pitchbook DDL).
- **Cardinality is inferred** from nullability and keys, not from data; the page should say so.
- Open: does the owner want the tab visible to every role, or only owners and drafters? (Assumed: everyone
  who can open the project, as it shows only names the Overview already shows.)

## Success criteria
- On the Pitchbook project, the Diagram tab draws `PB.Company`, `PB.Deal`, `PB.DealInvestorRelation` and
  `PB.Investor` connected by the links declared in Settings, with declared links dashed, and the text
  pastes into a Mermaid viewer with no syntax error.
- Adding or removing a link in Settings → Relationships changes the diagram after the tab is reopened, with
  no adoption needed (draft is used).
- A schema with 60+ tables shows the narrowing prompt, not a frozen page.
- Same schema and config give identical Mermaid text on every call.
- No request leaves the machine; the CSP of other pages is unchanged; names with spaces and quotes render.
