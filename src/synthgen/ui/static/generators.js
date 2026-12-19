// What a generator is for, with an example you can start from. Used under the generator dropdown in
// Settings > Columns and on the Generator reference page. The text comes from the code (the catalogue),
// so it always matches what the tool does. Everything is drawn as text.
import { api, clear, h } from './util.js';

const ALL_TYPES = 9;

// Text with `code` in backticks, drawn as text with code spans (never as markup).
export function inlineCode(text) {
  return String(text).split(/(`[^`]+`)/).filter(Boolean)
    .map((part) => (part.startsWith('`') && part.endsWith('`') && part.length > 2 ? h('code', {}, part.slice(1, -1)) : part));
}

export function fillsText(spec) {
  return spec.categories.length >= ALL_TYPES ? 'any type' : spec.categories.join(', ');
}

function valueText(value) {
  if (Array.isArray(value)) return `[${value.map(valueText).join(', ')}]`;
  if (value && typeof value === 'object') return `{${Object.entries(value).map(([k, v]) => `${k}: ${valueText(v)}`).join(', ')}}`;
  return String(value);
}

// A column setting as a few readable lines: one key per line.
export function exampleText(example) {
  return Object.entries(example || {}).map(([key, value]) => `${key}: ${valueText(value)}`).join('\n');
}

// "param (required, default 3): what it means" for the settings of a generator, in the order the code lists them.
export function settingRows(spec) {
  return Object.entries(spec.params).map(([name, schema]) => {
    const notes = [];
    if (schema.required) notes.push('required');
    if (schema.default !== undefined) notes.push(`default ${valueText(schema.default)}`);
    return { name, required: !!schema.required, notes: notes.join(', '), description: schema.description || '' };
  });
}

const sameJson = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const justApplied = new Set();      // columns whose example was just applied: say so once, after the page redraws

// Under the dropdown in Settings > Columns. `getCurrent` reads the column's settings as they are right now
// (they change as the person edits); `onUse` sets them to the example in the user's draft; `problems` are
// the settings check's current errors.
export function genHelp({ name, spec, key, getCurrent, onUse, problems, project }) {
  if (!spec.use_for && !spec.example) return null;
  const box = h('div', { class: 'genhelp' });
  const draw = (asking) => {
    const current = getCurrent() || {};
    const settings = Object.entries(current).filter(([k]) => k !== 'generator');
    const children = [];
    if (spec.use_for) children.push(h('p', { class: 'use' }, h('strong', {}, 'Use it for: '), inlineCode(spec.use_for)));
    if (spec.example) children.push(h('pre', { class: 'example' }, exampleText(spec.example)));
    if (spec.needs) children.push(h('p', { class: 'help' }, h('strong', {}, 'Needs: '), inlineCode(spec.needs)));
    if (asking) {
      children.push(h('div', { class: 'confirm' }, h('strong', {}, 'Replace this column’s settings with the example? '),
        `Your current ${settings.map(([k, v]) => `${k} (${valueText(v)})`).join(', ')} will be replaced. You can undo it from My changes.`,
        h('div', { class: 'actions-row' },
          h('button', { class: 'button btn-sm', onclick: async () => { await apply(); } }, 'Replace'),
          h('button', { class: 'button secondary btn-sm', onclick: () => draw(false) }, 'Cancel'))));
    } else {
      children.push(h('div', { class: 'actions-row' },
        spec.example ? h('button', { class: 'button secondary btn-sm',
          title: 'Set this column to the example, in your draft',
          onclick: () => {
            const now = getCurrent() || {};
            const has = Object.keys(now).some((k) => k !== 'generator');
            if (has && !sameJson(now, spec.example)) draw(true); else apply();
          } }, 'Use this example') : null,
        h('a', { class: 'button btn-sm', href: `#/generators/${encodeURIComponent(name)}` }, `Full entry: ${name} →`),
        spec.example ? h('span', { class: 'help' }, 'Replaces this column’s settings in your draft.') : null));
    }
    if (justApplied.has(key)) {
      justApplied.delete(key);
      children.push(h('div', { class: 'okline', role: 'status' },
        problems && problems.length
          ? '✓ Example applied to your draft. The settings check still reports a problem: see the message above.'
          : '✓ Example applied to your draft, and the settings still pass the check. Change the values to suit. ',
        project ? h('a', { href: `#/p/${encodeURIComponent(project)}/drafts` }, 'See My changes') : null));
    }
    box.replaceChildren(...children.flat().filter(Boolean));
  };
  async function apply() {
    justApplied.add(key);
    await onUse(spec.example);
  }
  draw(false);
  return box;
}

// --- the Generator reference page (#/generators and #/generators/<name>) ---------------------------------------

function card(name, spec, target) {
  const rows = settingRows(spec);
  const el = h('div', { class: target ? 'gcard target' : 'gcard', id: `generator-${name}` },
    h('h3', {}, h('code', {}, name), fillsText(spec) === 'any type' ? h('span', { class: 'pill' }, 'any type')
      : spec.categories.map((c) => h('span', { class: 'pill' }, c))),
    h('p', { class: 'mb-1' }, inlineCode(spec.description)),
    spec.use_for ? h('p', { class: 'use mb-1' }, h('strong', {}, 'Use it for: '), inlineCode(spec.use_for)) : null,
    h('div', { class: 'grid2' },
      h('div', { class: 'settings' }, h('strong', {}, 'Settings'),
        rows.length ? rows.map((r) => h('div', {}, h('code', {}, r.name), r.required ? h('span', { class: 'req' }, ' *') : null,
          r.notes ? h('span', { class: 'muted' }, ` (${r.notes})`) : null, r.description ? h('span', { class: 'muted' }, ' ', inlineCode(r.description)) : null))
          : h('div', { class: 'muted' }, 'No settings.'),
        spec.needs ? h('p', { class: 'help mt-2' }, h('strong', {}, 'Needs: '), inlineCode(spec.needs)) : null),
      h('div', {}, h('strong', { class: 'small' }, 'Example'), spec.example ? h('pre', { class: 'example' }, exampleText(spec.example)) : null)));
  return el;
}

export async function generatorsScreen(root, target, project) {
  const catalogue = await api('/api/catalogue');
  const gens = catalogue.generators;
  const names = Object.keys(gens).sort();
  const types = [...new Set(names.flatMap((n) => gens[n].categories))].sort();
  const typeSel = h('select', { 'aria-label': 'Column type' }, h('option', { value: '' }, 'Any type'),
    types.map((t) => h('option', { value: t }, t)));
  const text = h('input', { type: 'search', 'aria-label': 'Search the generators', autocomplete: 'off',
    placeholder: 'for example: random, parent, file' });
  const count = h('span', { class: 'muted pb-2', 'aria-live': 'polite' });
  const list = h('div', {});
  const draw = () => {
    const q = text.value.trim().toLowerCase();
    const shown = names.filter((n) => (!typeSel.value || gens[n].categories.includes(typeSel.value) || fillsText(gens[n]) === 'any type')
      && (!q || `${n} ${gens[n].description} ${gens[n].use_for}`.toLowerCase().includes(q)));
    clear(list, shown.length ? shown.map((n) => card(n, gens[n], n === target))
      : h('p', { class: 'muted' }, 'No generator matches. Clear the filters to see them all.'));
    count.textContent = `${shown.length} of ${names.length} generators${typeSel.value ? ` fill a ${typeSel.value} column` : ''}`;
  };
  typeSel.addEventListener('change', draw);
  text.addEventListener('input', draw);
  clear(root,
    h('div', { class: 'crumbs' }, h('a', { href: '#/help' }, 'Help'), ' / ', h('strong', {}, 'Generator reference')),
    h('h1', {}, 'Generator reference'),
    h('p', { class: 'muted' }, 'Every way a column can be filled, with an example you can start from. In Settings > Columns, choose a generator and click ',
      h('em', {}, 'Use this example'), '. ',
      project ? h('a', { href: `#/p/${encodeURIComponent(project)}/settings/columns` }, `Open Settings › Columns of ${project}`) : null),
    h('div', { class: 'filters' },
      h('label', { class: 'field mb-0' }, h('span', { class: 'label' }, 'Column type'), typeSel),
      h('label', { class: 'field mb-0' }, h('span', { class: 'label' }, 'Search'), text), count),
    list);
  draw();
  if (target && gens[target]) {
    // after the router has put the page back at the top
    setTimeout(() => {
      const el = document.getElementById(`generator-${target}`);
      if (el) el.scrollIntoView({ block: 'start' });
    }, 60);
  }
}
