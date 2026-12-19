# DESIGN: Diagram viewer — full screen, mouse pan, zoom slider

**PRD:** Pending — no formal PRD yet
**Branch:** feature/diagram-viewer (started from feature/data-docs, which is not yet merged to `development`)
**Status:** Draft

## Problem and audience
Reviewers open the Diagram tab to read the table links of a project. Large projects (the Pitchbook workspace
has 28 tables) draw wider than the 70vh panel. Today the only ways to move are the frame's scroll bars and a
select with five fixed zoom steps (50, 75, 100, 150, 200%). The panel cannot be enlarged. Audience: anyone
who reviews or presents a project's data model.

## Goals
- Expand the diagram to full screen and leave it again (button, and Esc).
- Move around with the mouse: drag the picture to pan; the plain wheel scrolls as normal.
- Ctrl+wheel (and trackpad pinch) zooms around the pointer.
- A zoom slider (10% to 400%) with the percentage shown, replacing the fixed select.
- A Fit button that sizes the whole drawing to the panel.
- Keep zoom per project and config, as now.

## Non-goals
- No minimap, no clicking a table to highlight it, no editing the diagram.
- No change to the Mermaid text, the exports (SVG, PNG, Mermaid, the Documentation tab's HTML/PDF) or the server.
- No new dependency.

## Constraints
- The drawing lives in a sandboxed frame (`/erd-view`, opaque origin, `script-src` only the viewer script, no
  inline styles). Pan and zoom must run inside that frame; it must still never call the server API.
- Messages between the page and the frame carry numbers and diagram text only (names, never data).
- The Documentation tab reuses the viewer as a hidden frame to draw SVG: that must keep working unchanged.
- Keyboard users and screen readers must be able to zoom and leave full screen (no mouse-only features).

## Architecture
- **Viewer frame (`erd-view.js`, `erd-view.css`)** owns interaction. The frame body is the scroll area.
  - Drag: pointer events on the body set `scrollLeft/scrollTop`; pointer capture; `grab`/`grabbing` cursor.
    A drag shorter than a few pixels is ignored so text selection and clicks are not hijacked.
  - Zoom: `applyScale(scale, anchor)` keeps the point under the pointer (or the frame centre) fixed by adjusting
    the scroll offsets after the size change. Ctrl+wheel calls it with `preventDefault` (passive: false); the
    scale is clamped to 0.1–4. After any change the frame posts `{type:'erd-scale-changed', scale}` to the page.
  - Fit: new message `erd-fit`; the frame computes `min(clientWidth/width, clientHeight/height)`, clamps it,
    applies and reports it.
  - Keys when the frame has focus: `+`/`-` zoom, `0` fit, arrow keys scroll (native).
- **App page (`erd.js`)** replaces the `<select>` with `<input type="range">` (linear, 10 to 400 in steps of 5), an `<output>` with the percentage, a Fit button and a Full screen button.
  The slider sends `erd-scale`; `erd-scale-changed` from the frame updates the slider and `state.scale`.
- **Full screen:** the frame and its toolbar share a wrapper `div`; the Fullscreen API (`requestFullscreen` on
  the wrapper) is used so the toolbar stays available. If the API is missing or refused, a fixed-position CSS
  overlay (`.erd-stage.is-full`) does the same job; Esc closes it. The frame needs no `allow="fullscreen"`
  because the wrapper, not the frame, goes full screen. In full screen the frame fills the viewport
  (`height: calc(100vh - toolbar)`).
- The hidden Documentation frame is unaffected: it never sends `erd-scale` and ignores the new messages.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Where pan/zoom runs | Inside the sandboxed frame | Page-side CSS transform on the iframe; replace the frame with inline SVG | The frame is a security boundary (Mermaid output never touches the app page); keeping it avoids loosening the CSP |
| Wheel behaviour | Wheel scrolls, Ctrl+wheel zooms | Wheel zooms | Plain-wheel zoom traps the page scroll when the pointer is over the diagram; chosen with the user |
| Full screen method | Fullscreen API on a wrapper, CSS overlay fallback | CSS overlay only; open in a new window | The API gives true full screen and Esc handling; the fallback covers browsers or policies that refuse it |
| Zoom control | Range 10–400% + Fit | Keep the select and add steps | Requested; Fit handles the "see everything" case a slider makes fiddly |
| Pan implementation | Scroll offsets of the frame body | CSS transform translate | Scroll offsets keep native scroll bars, keyboard scrolling and touch scrolling working |

## Risks and open questions
- Ctrl+wheel inside a sandboxed iframe: the browser's page-zoom shortcut may still fire in some browsers unless
  the listener is non-passive and calls `preventDefault`; verify in Edge and Chrome (the browser check script).
- Very large diagrams at 400% make a huge SVG; the frame only resizes attributes, so cost is repaint, but test
  with the Pitchbook "all columns" drawing.
- Trackpad pinch arrives as Ctrl+wheel in Chromium; Safari/Firefox may differ. Not verified there.
- Fullscreen API may be blocked by an enterprise policy: the overlay fallback covers it, but is untested under
  such a policy.
- Moving the zoom to a slider changes the guide and glossary text, and the assistant guide copy; keep it short
  to avoid disturbing the assistant's search-ranking tests.

## Success criteria
- In a real browser (extend `scripts/check_erd_render.py`): the slider changes the drawn width; Fit makes the
  whole drawing visible; a simulated drag moves the scroll offsets; Ctrl+wheel changes the scale and the
  slider follows; Full screen enlarges the frame to the viewport and Esc restores it.
- Existing exports and the Documentation tab's HTML/PDF still pass their checks (`check_erd_render.py`,
  `check_docs_render.py`, and the test suite, ruff clean).
- The viewer still makes no request to the server and the CSP is unchanged.
