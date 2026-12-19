# PLAN: Diagram viewer — full screen, mouse pan, zoom slider

Design: docs/specs/diagram-viewer/DESIGN.md

## Status
Approved

## Tasks
- [x] Viewer frame: scale clamp 0.1–4, `applyScale` with an anchor point that keeps it fixed, report `erd-scale-changed`
- [x] Viewer frame: drag-to-pan with pointer capture and a small drag threshold; grab cursor in `erd-view.css`
- [x] Viewer frame: Ctrl+wheel zoom around the pointer (non-passive listener); `+`, `-`, `0` keys
- [x] Viewer frame: `erd-fit` message that sizes the whole drawing to the frame
- [x] App page: replace the zoom select with a range slider, percentage output and Fit button; keep `state.scale` per project and config; follow `erd-scale-changed`
- [x] App page: Full screen button (Fullscreen API on a wrapper holding toolbar and frame), CSS overlay fallback, Esc and an Exit button, button label and `aria-pressed` kept in step
- [x] CSS in `app.css` for the stage, full-screen layout and the toolbar; no inline styles
- [x] Tests: viewer script messages (static checks in `tests/test_ui_erd_viewer.py`), page markup in `tests/test_ui_erd.py`
- [x] Browser check: extend `scripts/check_erd_render.py` (slider, Fit, drag, Ctrl+wheel, full screen and Esc); run it plus `check_docs_render.py`
- [x] Documentation: USER-GUIDE and `assist/guide.md` Diagram section, help/glossary text, screenshot refresh
- [x] Full suite and `ruff check src tests`; norms review of the diff
