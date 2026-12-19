// The diagram viewer: runs inside a sandboxed frame (no access to the app page, its token or its
// storage). It receives diagram text from the app page by postMessage, draws it with Mermaid, and
// sends the finished SVG back. It never calls the server's API.
//
// A classic script, not a module: this page has an opaque origin, so a module script (fetched with
// CORS) could not load.
(function () {
  'use strict';
  const out = document.getElementById('out');
  let svg = null;           // the drawn <svg> element
  let natural = null;       // its size in pixels, from the viewBox

  mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', htmlLabels: false,
    er: { useMaxWidth: false } });

  function send(message) {
    // The frame's origin is opaque, so the target cannot be named; the text holds names only.
    window.parent.postMessage(message, '*');
  }

  function size(element) {
    const box = (element.getAttribute('viewBox') || '').trim().split(/[\s,]+/).map(Number);
    if (box.length === 4 && box[2] > 0 && box[3] > 0) return { width: box[2], height: box[3] };
    const rect = element.getBoundingClientRect();
    return { width: rect.width || 600, height: rect.height || 400 };
  }

  const MIN_SCALE = 0.1;
  const MAX_SCALE = 4;
  const DRAG_PIXELS = 4;    // a shorter movement is a click, not a drag
  let scale = 1;
  const scroller = () => document.scrollingElement || document.documentElement;

  function clamp(value) {
    return Math.min(MAX_SCALE, Math.max(MIN_SCALE, value));
  }

  // Resize the drawing. The point (x, y) of the window, the pointer or the centre, stays where it is.
  function applyScale(next, x, y, quiet) {
    if (!svg || !natural) return;
    const view = scroller();
    const before = scale;
    scale = clamp(next);
    const px = x === undefined ? window.innerWidth / 2 : x;
    const py = y === undefined ? window.innerHeight / 2 : y;
    const ratio = scale / before;
    const left = (view.scrollLeft + px) * ratio - px;
    const top = (view.scrollTop + py) * ratio - py;
    svg.setAttribute('width', String(Math.round(natural.width * scale)));
    svg.setAttribute('height', String(Math.round(natural.height * scale)));
    view.scrollLeft = left;
    view.scrollTop = top;
    if (!quiet) send({ type: 'erd-scale-changed', scale });
  }

  // The whole drawing, with its margin, inside the window.
  function fit() {
    if (!svg || !natural) return;
    const room = 16;
    const across = (window.innerWidth - room) / natural.width;
    const down = (window.innerHeight - room) / natural.height;
    applyScale(Math.min(across, down), 0, 0);
    scroller().scrollTo(0, 0);
  }

  // Drag the picture to move it. Only the primary button, and only past a few pixels, so a click
  // or a text selection is left alone.
  let drag = null;
  document.addEventListener('pointerdown', (event) => {
    if (event.button !== 0 || !svg) return;
    const view = scroller();
    drag = { x: event.clientX, y: event.clientY, left: view.scrollLeft, top: view.scrollTop, moved: false };
  });
  document.addEventListener('pointermove', (event) => {
    if (!drag) return;
    const dx = event.clientX - drag.x;
    const dy = event.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < DRAG_PIXELS) return;
    if (!drag.moved) {
      drag.moved = true;
      document.body.classList.add('dragging');
      document.documentElement.setPointerCapture(event.pointerId);
    }
    const view = scroller();
    view.scrollLeft = drag.left - dx;
    view.scrollTop = drag.top - dy;
    event.preventDefault();
  });
  function endDrag() {
    drag = null;
    document.body.classList.remove('dragging');
  }
  document.addEventListener('pointerup', endDrag);
  document.addEventListener('pointercancel', endDrag);

  // Ctrl+wheel (a trackpad pinch arrives the same way) zooms around the pointer; the plain wheel scrolls.
  document.addEventListener('wheel', (event) => {
    if (!event.ctrlKey || !svg) return;
    event.preventDefault();
    applyScale(scale * Math.exp(-event.deltaY * 0.01), event.clientX, event.clientY);
  }, { passive: false });

  document.addEventListener('keydown', (event) => {
    // Keys pressed in this frame do not reach the page, so Esc is passed up to leave full screen.
    if (event.key === 'Escape') { send({ type: 'erd-escape' }); return; }
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.key === '+' || event.key === '=') applyScale(scale * 1.25);
    else if (event.key === '-' || event.key === '_') applyScale(scale / 1.25);
    else if (event.key === '0') fit();
    else return;
    event.preventDefault();
  });

  // How many relationship lines the browser really paints. Under a policy that blocks Mermaid's
  // inline style attributes the lines have no stroke, so this count is how that failure is noticed.
  function paintedLines() {
    const lines = Array.from(svg.querySelectorAll('.edgePaths > g > path'));
    const painted = lines.filter((line) => {
      const look = window.getComputedStyle(line);
      return look.stroke !== 'none' && parseFloat(look.strokeWidth) > 0;
    });
    return { lines: lines.length, painted: painted.length };
  }

  async function draw(id, text, requested) {
    const elementId = `erd${id}`;
    try {
      const result = await mermaid.render(elementId, text);
      // Parse the SVG text into nodes instead of assigning markup to the page.
      const parsed = new DOMParser().parseFromString(result.svg, 'text/html').querySelector('svg');
      if (!parsed) throw new Error('The drawing came back empty.');
      svg = document.importNode(parsed, true);
      natural = size(svg);
      out.replaceChildren(svg);
      const plain = new XMLSerializer().serializeToString(svg);   // at natural size, for export
      scale = 1;
      applyScale(requested, 0, 0, true);
      send({ type: 'erd-rendered', id, svg: plain, width: natural.width, height: natural.height,
        scale, ...paintedLines() });
    } catch (err) {
      const leftover = document.getElementById(`d${elementId}`);
      if (leftover) leftover.remove();
      out.replaceChildren();
      svg = null;
      send({ type: 'erd-error', id, message: String((err && err.message) || err) });
    }
  }

  window.addEventListener('message', (event) => {
    if (event.source !== window.parent || !event.data) return;
    const data = event.data;
    if (data.type === 'erd-render' && typeof data.text === 'string') {
      draw(data.id, data.text, Number(data.scale) || 1);
    } else if (data.type === 'erd-clear') {
      svg = null;
      out.replaceChildren();
    } else if (data.type === 'erd-scale') {
      applyScale(Number(data.scale) || 1, undefined, undefined, true);
    } else if (data.type === 'erd-fit') {
      fit();
    }
  });

  send({ type: 'erd-ready' });
})();
