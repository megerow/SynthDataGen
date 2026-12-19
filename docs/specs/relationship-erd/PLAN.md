# PLAN: Entity-relationship diagram (Mermaid) of the project

Design: docs/specs/relationship-erd/DESIGN.md

## Status
Approved

## Tasks
- [x] Spike: bundle Mermaid, render a sample `erDiagram` in a same-origin viewer under the proposed CSP, and confirm SVG and PNG export; record the pinned version and licence. Result: works with a narrower policy (`style-src-attr`), see DESIGN.md "Spike results"
- [x] Test (failing first): `build_erd` output for a small schema: entities, PK/FK markers, cardinality from nullability, declared links dashed
- [x] Test: name safety (schema-qualified names, spaces, quotes, parentheses, unicode, injected syntax); attribute names unquoted with the real name in the comment; stable output
- [x] Test: filters (schema, neighbourhood depth 1 and 2), keys-only versus all columns, cap and `truncated`
- [x] Implement `src/synthgen/erd.py`
- [x] Add `GET /api/projects/{name}/erd` in `ui/app.py` and `ui/service.py`, using the chosen config and the user's draft
- [x] API tests: draft links appear in the diagram; unknown table or schema gives a clear error; another user's draft is not used
- [x] Add the `/erd-view` viewer route: its own CSP and `X-Frame-Options: SAMEORIGIN` in place of the app's (the middleware must let this one route replace them); tests that the viewer's headers are exactly the narrow policy and that every other response keeps today's CSP and `DENY`
- [x] Add `ui/static/mermaid.min.js` (13.0.0) and `mermaid.LICENSE` beside the Bootstrap files; check the wheel and the Dockerfile include them and that a test fails if the pinned file is missing
- [x] Add the viewer script and `ui/static/erd.js` with the Diagram tab in `project.js`: sandboxed iframe fed by `postMessage`, controls, Copy, .mmd, SVG, PNG (pixel size taken from the `viewBox`), narrowing prompt, accessible text alternative
- [x] Headless-browser check script (Edge or Chrome, skipped when none is installed) that renders a sample under the real app and fails if the relationship lines are missing; rerun on every Mermaid upgrade
- [x] Update help text, glossary, the assistant guide, `docs/guide/USER-GUIDE.md` (and a screenshot)
- [x] Run the full test suite and the code-norms-review skill on the diff
