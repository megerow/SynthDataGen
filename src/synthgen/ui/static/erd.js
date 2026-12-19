// Diagram: the project's tables and links as an entity-relationship diagram.
//
// The text comes from the server (names, types and keys only, never data). It is drawn by Mermaid
// inside a sandboxed frame (/erd-view) that has its own, narrow security policy; this page sends the
// text in by postMessage and gets the finished SVG back, from which it builds the SVG and PNG files.
import { api, clear, errorBox, h, intro, notice, tip, url } from './util.js';

const LARGE = 30;               // above this many tables, start on one schema instead of all
const STARTUP_MS = 10000;       // how long to wait for the viewer before saying it did not start
const ZOOM_MIN = 10;            // percent, the ends of the slider (the viewer clamps to the same range)
const ZOOM_MAX = 400;
const ZOOM_STEP = 5;
const PNG_MAX = 12000;          // longest side of the PNG in pixels
const memory = {};              // per project and config: the last choices

let stopListening = null;       // removes the previous tab's message listener

export function saveFile(blob, filename) {
  const link = h('a', { href: URL.createObjectURL(blob), download: filename });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

// A copy of the SVG with an explicit pixel size taken from its viewBox, so it opens at a sensible
// size outside the page and a canvas does not draw it thumbnail-sized.
export function sizedSvg(svgText, width, height) {
  const doc = new DOMParser().parseFromString(svgText, 'image/svg+xml');
  const root = doc.documentElement;
  if (root.nodeName !== 'svg') throw new Error('The drawing is not available to save yet.');
  root.setAttribute('width', String(Math.ceil(width)));
  root.setAttribute('height', String(Math.ceil(height)));
  return new XMLSerializer().serializeToString(root);
}

async function pngBlob(svgText, width, height) {
  const factor = Math.min(2, PNG_MAX / Math.max(width, height));
  const w = Math.ceil(width * factor);
  const h2 = Math.ceil(height * factor);
  const image = new Image();
  image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(sizedSvg(svgText, w, h2))}`;
  await image.decode();
  const canvas = h('canvas', { width: w, height: h2 });
  const context = canvas.getContext('2d');
  context.fillStyle = '#ffffff';
  context.fillRect(0, 0, w, h2);
  context.drawImage(image, 0, 0, w, h2);
  return new Promise((resolve, reject) => canvas.toBlob(
    (blob) => (blob ? resolve(blob) : reject(new Error('The picture could not be made.'))), 'image/png'));
}

function relationRows(relations) {
  if (!relations.length) return h('p', { class: 'muted' }, 'No links between the tables shown.');
  return h('ul', {}, relations.map((r) => h('li', {},
    `${r.parent} has many ${r.child}, through ${r.child} (${r.columns.join(', ')})`,
    r.optional ? ', which may be empty' : '', r.declared ? ' (declared in the settings)' : '')));
}

export async function erdTab(root, ctx) {
  if (stopListening) stopListening();
  const enc = encodeURIComponent;
  const key = `${ctx.name}/${ctx.config}`;
  const state = memory[key] || (memory[key] = { schema: '', around: '', depth: '1', detail: 'keys', scale: 1,
    chosen: false });
  const errors = h('div', { 'aria-live': 'polite' });
  const status = h('p', { class: 'muted', 'aria-live': 'polite' });
  const text = h('pre', { class: 'erd-text', tabindex: '0' });
  const links = h('div', {});
  const frame = h('iframe', { src: url('/erd-view'), sandbox: 'allow-scripts', class: 'erd-frame',
    title: 'Diagram of the project’s tables and the links between them. A text version is below.' });
  const warning = h('div', { 'aria-live': 'polite' });

  let ready = false;
  let pending = null;           // the render request waiting for the viewer to be ready
  let latest = 0;               // id of the newest request: older answers are ignored
  let drawn = null;             // { svg, width, height } of the current drawing
  let mermaidText = '';
  let tableCount = 0;

  const startupTimer = setTimeout(() => {
    if (!ready) {
      clear(warning, notice('error', 'The diagram viewer did not start. The text version below still works. ',
        'If this tool is run behind a sign-in page, ask the owner whether the diagram viewer page is reachable.'));
    }
  }, STARTUP_MS);

  function onMessage(event) {
    if (!frame.isConnected) { stopListening(); return; }
    if (event.source !== frame.contentWindow || !event.data) return;
    const data = event.data;
    if (data.type === 'erd-ready') {
      ready = true;
      clearTimeout(startupTimer);
      clear(warning);
      if (pending) { frame.contentWindow.postMessage(pending, '*'); pending = null; }
    } else if (data.type === 'erd-rendered' && data.id === latest) {
      drawn = { svg: data.svg, width: data.width, height: data.height };
      if (data.scale) setScale(data.scale);
      // Read by the browser check (scripts/check_erd_render.py): lines in the drawing, and how many are painted.
      frame.dataset.lines = String(data.lines);
      frame.dataset.painted = String(data.painted);
      setDownloads(true);
    } else if (data.type === 'erd-escape') {
      if (overlay) { overlay = false; showFull(); }
    } else if (data.type === 'erd-scale-changed' && Number.isFinite(data.scale)) {
      setScale(data.scale);
    } else if (data.type === 'erd-error' && data.id === latest) {
      drawn = null;
      setDownloads(false);
      clear(errors, notice('error', `The diagram could not be drawn: ${data.message}. `,
        'The text version below is unchanged and can be pasted into another Mermaid tool.'));
    }
  }
  window.addEventListener('message', onMessage);
  stopListening = () => {
    window.removeEventListener('message', onMessage);
    document.removeEventListener('keydown', onKey);
    document.removeEventListener('fullscreenchange', onFullChange);
    clearTimeout(startupTimer);
  };

  function sendToViewer(message) {
    if (ready) frame.contentWindow.postMessage(message, '*');
    else pending = message;
  }

  // --- controls --------------------
  const schemaPick = h('select', { 'aria-label': 'Schema', onchange: () => { state.schema = schemaPick.value; state.chosen = true; load(); } });
  const aroundPick = h('select', { 'aria-label': 'Show one table and its neighbours', onchange: () => { state.around = aroundPick.value; state.chosen = true; load(); } });
  const depthPick = h('select', { 'aria-label': 'How many links away', onchange: () => { state.depth = depthPick.value; load(); } },
    ['1', '2', '3'].map((d) => h('option', { value: d }, `${d} link${d === '1' ? '' : 's'} away`)));
  const detailPick = h('select', { 'aria-label': 'Columns shown', onchange: () => { state.detail = detailPick.value; load(); } },
    h('option', { value: 'keys' }, 'Key columns only'), h('option', { value: 'all' }, 'All columns'));
  const zoomValue = h('output', { class: 'erd-zoom-value', 'aria-hidden': 'true' });
  const zoomPick = h('input', { type: 'range', min: ZOOM_MIN, max: ZOOM_MAX, step: ZOOM_STEP, class: 'erd-zoom',
    'aria-label': 'Zoom',
    oninput: () => { setScale(Number(zoomPick.value) / 100); sendToViewer({ type: 'erd-scale', scale: state.scale }); } });
  const fitBtn = h('button', { class: 'button secondary', title: 'Zoom so the whole diagram fits the panel',
    onclick: () => sendToViewer({ type: 'erd-fit' }) }, 'Fit');
  const fullBtn = h('button', { class: 'button secondary', 'aria-pressed': 'false',
    title: 'Fill the screen with the diagram. Esc goes back.', onclick: () => toggleFull() }, 'Full screen');
  const stage = h('div', { class: 'erd-stage' });
  let overlay = false;           // full screen by the page itself, when the browser refuses the real one

  function setScale(scale) {
    state.scale = scale;
    const percent = Math.round(scale * 100);
    zoomPick.value = String(percent);
    zoomPick.setAttribute('aria-valuetext', `${percent} percent`);
    zoomValue.textContent = `${percent}%`;
  }
  setScale(state.scale);

  function isFull() { return document.fullscreenElement === stage || overlay; }
  function showFull() {
    const on = isFull();
    stage.classList.toggle('is-full', on);
    fullBtn.setAttribute('aria-pressed', String(on));
    fullBtn.textContent = on ? 'Exit full screen' : 'Full screen';
  }
  async function toggleFull() {
    if (isFull()) {
      overlay = false;
      if (document.fullscreenElement) await document.exitFullscreen();
      showFull();
      return;
    }
    try {
      if (!stage.requestFullscreen) throw new Error('not supported');
      await stage.requestFullscreen();
    } catch (err) {
      overlay = true;           // the browser or a policy refused: fill the window instead
    }
    showFull();
    frame.focus();
  }
  function onKey(event) {
    if (event.key === 'Escape' && overlay) { overlay = false; showFull(); }
  }
  function onFullChange() { if (!document.fullscreenElement) overlay = false; showFull(); }
  document.addEventListener('keydown', onKey);
  document.addEventListener('fullscreenchange', onFullChange);

  const copyBtn = h('button', { class: 'button secondary', title: 'Copy the Mermaid text to paste into a document or another Mermaid tool',
    onclick: async () => {
      try { await navigator.clipboard.writeText(mermaidText); flashButton(copyBtn, 'Copied'); }
      catch (err) { clear(errors, notice('warn', 'Copying was blocked by the browser. Select the text version below and copy it by hand.')); }
    } }, 'Copy Mermaid text');
  const mmdBtn = h('button', { class: 'button secondary', title: 'Save the Mermaid text as a .mmd file',
    onclick: () => saveFile(new Blob([mermaidText], { type: 'text/plain' }), `${ctx.name}-erd.mmd`) }, 'Download .mmd');
  const svgBtn = h('button', { class: 'button secondary', title: 'Save the drawing as an SVG picture',
    onclick: () => guard(() => saveFile(new Blob([sizedSvg(drawn.svg, drawn.width, drawn.height)], { type: 'image/svg+xml' }), `${ctx.name}-erd.svg`)) }, 'Download SVG');
  const pngBtn = h('button', { class: 'button secondary', title: 'Save the drawing as a PNG picture',
    onclick: () => guard(async () => saveFile(await pngBlob(drawn.svg, drawn.width, drawn.height), `${ctx.name}-erd.png`)) }, 'Download PNG');

  function flashButton(button, label) {
    const old = button.textContent;
    button.textContent = label;
    setTimeout(() => { button.textContent = old; }, 1500);
  }
  async function guard(action) {
    clear(errors);
    try { await action(); } catch (err) { clear(errors, errorBox(err)); }
  }
  function setDownloads(on) {
    svgBtn.disabled = !on;
    pngBtn.disabled = !on;
  }
  function fillPicker(select, values, current, firstLabel) {
    select.replaceChildren(h('option', { value: '' }, firstLabel), ...values.map((v) => h('option', { value: v }, v)));
    select.value = values.includes(current) ? current : '';
  }

  async function load() {
    clear(errors);
    setDownloads(false);
    drawn = null;
    const query = new URLSearchParams({ config: ctx.config, detail: state.detail });
    if (state.schema) query.set('schema', state.schema);
    if (state.around) { query.set('around', state.around); query.set('depth', state.depth); }
    let result;
    try {
      result = await api(`/api/projects/${enc(ctx.name)}/erd?${query}`);
    } catch (err) {
      clear(errors, errorBox(err));
      return;
    }
    if (!state.chosen && !state.schema && !state.around && result.all_tables.length > LARGE
        && result.schemas.length > 1) {
      state.schema = result.schemas[0];       // a big project starts on one schema, not on everything
      state.chosen = true;
      return load();
    }
    fillPicker(schemaPick, result.schemas, state.schema, 'All schemas');
    fillPicker(aroundPick, result.all_tables, state.around, 'No table chosen (show every table)');
    depthPick.value = state.depth;
    detailPick.value = state.detail;
    depthPick.disabled = !state.around;
    mermaidText = result.mermaid;
    tableCount = result.tables.length;
    for (const button of [copyBtn, mmdBtn]) button.disabled = result.truncated;
    clear(links, h('h3', {}, 'The links, as text'), relationRows(result.relations));
    text.textContent = result.mermaid;
    if (result.truncated) {
      status.textContent = '';
      clear(errors, notice('warn', h('strong', {}, 'Too many tables to draw. '), result.reason));
      sendToViewer({ type: 'erd-clear' });
      return;
    }
    const declared = result.relations.filter((r) => r.declared).length;
    status.textContent = `${tableCount} table${tableCount === 1 ? '' : 's'}, ${result.links} link${result.links === 1 ? '' : 's'}`
      + (declared ? ` (${declared} declared in the settings, drawn dashed)` : '') + '.';
    sendToViewer({ type: 'erd-render', id: ++latest, text: result.mermaid, scale: state.scale });
  }

  clear(stage,
    h('div', { class: 'inline erd-zoom-bar' }, h('span', { 'aria-hidden': 'true' }, 'Zoom'), zoomPick, zoomValue, fitBtn, fullBtn),
    frame);
  clear(root,
    intro(h('strong', {}, 'The project’s tables and the links between them. '),
      'Links come from the schema and from the relationships in your settings (including your unsaved changes), ',
      'so you can check a link before you send it for review. Declared links are drawn dashed. ',
      'Only table and column names are used, never data.'),
    h('div', { class: 'panel' },
      h('div', { class: 'inline' }, schemaPick, aroundPick, depthPick, detailPick, tip('erd')),
      status, errors, warning,
      stage,
      h('div', { class: 'inline' }, copyBtn, mmdBtn, svgBtn, pngBtn),
      h('p', { class: 'muted' }, 'The “one” and “many” ends are worked out from the schema (a column that may be empty makes the ',
        'parent optional), not measured from any data.')),
    h('div', { class: 'panel' }, h('details', {}, h('summary', {}, 'Text version'),
      links, h('h3', {}, 'Mermaid text'), text)));
  setDownloads(false);
  await load();
}
