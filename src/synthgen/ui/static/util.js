import { TERMS } from './glossary.js';

// Shared helpers. Nothing here builds markup from strings: all text goes in as text nodes, so data
// from a config or a generated row cannot become markup. (The page also forbids inline code.)

const TOKEN = document.querySelector('meta[name="synthgen-token"]').content;
// The public path this copy is served under ('' at the root, '/apps/x' behind a proxy). Every URL
// the page builds for the server goes through url(), so none is root-absolute.
export const BASE = document.querySelector('meta[name="synthgen-base"]').content;
export const url = (path) => BASE + path;

// " (alice, bob; members of WSGRDOM\Example Approvers)": who the approvers are, named people and groups,
// or `none` when nobody is set. Group names are settings, not data about a person.
export function approverList(info, none = '') {
  const people = info.approvers || [];
  const groups = info.approver_groups || [];
  if (!people.length && !groups.length) return none;
  const parts = [];
  if (people.length) parts.push(people.join(', '));
  if (groups.length) parts.push(`members of ${groups.join(', ')}`);
  return ` (${parts.join('; ')})`;
}

export async function api(path, { method = 'GET', json, form } = {}) {
  const headers = { 'X-Synthgen-Token': TOKEN };
  let body;
  if (json !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(json);
  } else if (form) {
    body = form;
  }
  let response;
  try {
    response = await fetch(url(path), { method, headers, body });
  } catch (err) {
    throw new Error('Cannot reach the tool. Is it still running in your terminal?');
  }
  const type = response.headers.get('content-type') || '';
  const data = type.includes('json') ? await response.json() : await response.text();
  if (response.status === 403 && data && /session token/.test(data.error || '')) {
    throw new Error('This page is out of date: the tool was restarted since you opened it. '
      + 'Reload the page (press F5) and try again.');
  }
  if (response.status === 404 && data && data.detail === 'Not Found') {
    throw new Error('The tool that is running does not have this feature yet (it was started before an update). '
      + 'Close the window it runs in, start it again, then reload this page.');
  }
  if (!response.ok) {
    const message = (data && data.error) || (data && data.detail && JSON.stringify(data.detail))
      || `Something went wrong (${response.status}).`;
    const failure = new Error(message);
    failure.status = response.status;
    failure.data = data;                 // lets a screen read extra fields, such as a list of problems
    throw failure;
  }
  return data;
}

// The screens use plain names ("button", "button secondary", "tab", "tabs"); this turns them into
// Bootstrap's classes in one place, so a styling change never means editing every screen.
function bootstrapClasses(value) {
  const tokens = String(value).split(/\s+/).filter(Boolean);
  const has = (t) => tokens.includes(t);
  const out = [];
  for (const t of tokens) {
    if (t === 'button') {
      out.push('btn', has('secondary') ? 'btn-outline-primary' : has('danger') ? 'btn-outline-danger' : 'btn-primary');
    } else if (t === 'tabs') {
      out.push('nav', 'nav-pills', 'tabs');
    } else if (t === 'tab') {
      out.push('nav-link');
    } else if (!(has('button') && (t === 'secondary' || t === 'danger'))) {
      out.push(t);
    }
  }
  return out.join(' ');
}

function formControlClass(el) {
  const type = (el.getAttribute('type') || 'text').toLowerCase();
  if (el.tagName === 'SELECT') return 'form-select';
  if (el.tagName === 'TEXTAREA') return 'form-control';
  if (el.tagName === 'INPUT' && type === 'checkbox') return 'form-check-input';
  if (el.tagName === 'INPUT' && ['text', 'number', 'search', 'file'].includes(type)) return 'form-control';
  return '';
}

// h('div', {class: 'x', onclick: fn}, 'text', childNode, ...)
export function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith('on') && typeof value === 'function') {
      el.addEventListener(key.slice(2), value);
    } else if (key === 'class') {
      el.className = bootstrapClasses(value);
    } else if (['value', 'checked', 'disabled', 'hidden', 'selected', 'multiple'].includes(key)) {
      el[key] = value;
    } else {
      el.setAttribute(key, value === true ? '' : String(value));
    }
  }
  const control = formControlClass(el);
  if (control) el.classList.add(control);
  append(el, children);
  return el;
}

function append(el, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
}

export function clear(el, ...children) {
  el.replaceChildren();
  append(el, children);
  return el;
}

// A message to show once on the next screen (for example after a delete).
export const flash = { message: null };

const ALERT = { ok: 'success', warn: 'warning', error: 'danger', info: 'info' };

export function notice(kind, ...text) {
  return h('div', { class: `alert alert-${ALERT[kind] || 'info'} py-2 px-3 my-2`,
    role: kind === 'error' ? 'alert' : 'status' }, text);
}

export function errorBox(err) {
  const message = err.message || String(err);
  const reload = /Reload the page/.test(message)
    ? h('button', { class: 'button secondary ms-2', onclick: () => location.reload() }, 'Reload now') : null;
  return notice('error', message, reload);
}

// Run an async action, showing a busy state on a button and any error in a target element.
export async function busy(button, target, action) {
  const label = button ? button.textContent : '';
  if (button) { button.disabled = true; button.textContent = 'Working...'; }
  if (target) clear(target);
  try {
    return await action();
  } catch (err) {
    if (target) target.append(errorBox(err));
    return undefined;
  } finally {
    if (button) { button.disabled = false; button.textContent = label; }
  }
}

export function fmt(n) {
  return typeof n === 'number' ? n.toLocaleString() : String(n);
}

export function bytes(n) {
  if (n < 1024) return `${n} B`;
  if (n < 1048576) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1048576).toFixed(1)} MB`;
}

export function cell(value) {
  if (value === null || value === undefined) return h('span', { class: 'null' }, 'NULL');
  return String(value);
}

export function table(columns, rows, { onSort, sort, desc } = {}) {
  const head = columns.map((c) => {
    if (!onSort) return h('th', {}, c);
    const arrow = sort === c ? (desc ? ' ▼' : ' ▲') : '';
    return h('th', { class: 'sortable', tabindex: 0, role: 'button',
      onclick: () => onSort(c),
      onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSort(c); } },
    }, c + arrow);
  });
  const body = rows.map((r) => h('tr', {}, columns.map((c) => h('td', {}, cell(r[c])))));
  return h('div', { class: 'table-responsive border rounded my-2' },
    h('table', { class: 'table table-sm table-hover align-middle mb-0' },
      h('thead', {}, h('tr', {}, head)), h('tbody', {}, body)));
}

// A "?" that explains a word. `keyOrText` is a glossary key (see glossary.js) or the text itself.
// Shown on hover, keyboard focus, and tap, so it works on phones too.
export function tip(keyOrText) {
  const text = TERMS[keyOrText] || keyOrText;
  return h('span', { class: 'tip', tabindex: '0', role: 'img', 'aria-label': text, 'data-tip': text }, '?');
}

export function termText(key) {
  return TERMS[key] || key;
}

// A short "what this screen is for" box.
export function intro(...children) {
  return h('div', { class: 'howto' },
    h('span', { class: 'howto-icon', 'aria-hidden': 'true' }, 'i'), h('div', {}, children));
}

export function field(label, control, help, tipKey) {
  return h('label', { class: 'field' },
    h('span', { class: 'label' }, label, tipKey ? tip(tipKey) : null), control,
    help ? h('span', { class: 'help' }, help) : null);
}

export function tabs(items, current, onPick) {
  return h('div', { class: 'tabs', role: 'tablist' }, items.map(([id, label, hint]) =>
    h('button', { role: 'tab', class: id === current ? 'tab active' : 'tab', title: hint || null,
      'aria-selected': id === current ? 'true' : 'false', onclick: () => onPick(id) }, label)));
}

export function download(href, label) {
  return h('a', { class: 'button secondary', href: url(href), download: '' }, label);
}
