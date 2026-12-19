// Rule builder: row-level rules, and cross-table rules that read a parent row. The expression is
// shown as it will be saved, and "Test" checks it against a small preview dataset first.
import { api, busy, clear, field, h, intro, notice, table, tip } from './util.js';

const enc = encodeURIComponent;
const SNIPPETS = [
  ['column is empty or later than another', '{a} IS NULL OR {a} >= {b}'],
  ['column is between two values', '{a} BETWEEN 0 AND 100'],
  ['column is one of a list', "{a} IN ('x', 'y')"],
  ['column is not negative', '{a} >= 0'],
];

export async function rulesTab(root, ctx) {
  const base = `/api/projects/${enc(ctx.name)}`;
  const [payload, tables] = await Promise.all([
    api(`${base}/config/${enc(ctx.config)}`), api(`${base}/tables?config=${enc(ctx.config)}`)]);
  const state = { rules: ((payload.data || {}).rules || []).map((r) => ({ ...r })), editing: null };
  const list = h('div', {});
  const editor = h('div', {});
  const status = h('div', {});

  async function save() {
    try {
      const updated = await api(`${base}/config/${enc(ctx.config)}/edit`, { method: 'POST',
        json: { ops: [{ op: 'set', path: ['rules'], value: state.rules }] } });
      ctx.refreshDraftFlag(updated.has_draft);
      clear(status, notice('info', 'Draft saved.'), updated.errors.length
        ? notice('warn', updated.errors.join(' ')) : null);
    } catch (err) {
      clear(status, notice('error', err.message));
    }
  }

  function drawList() {
    clear(list, h('h2', {}, 'Rules', tip('rule')), state.rules.length ? state.rules.map((rule, i) => h('div', { class: 'card static' },
      h('strong', {}, rule.name), h('small', {}, ` on ${rule.table}`),
      rule.description ? h('p', {}, rule.description) : null,
      h('code', {}, rule.via && Object.keys(rule.via).length
        ? `${rule.expression}   [reads: ${Object.entries(rule.via).map(([a, f]) => `${a} via ${f}`).join(', ')}]`
        : rule.expression),
      h('div', { class: 'inline' },
        h('button', { class: 'button secondary', title: 'Change this rule', onclick: () => { state.editing = i; drawEditor(); } }, 'Edit'),
        h('button', { class: 'button danger', title: 'Remove this rule', onclick: async () => {
          state.rules.splice(i, 1); drawList(); await save();
        } }, 'Delete'))))
      : h('p', { class: 'muted' }, 'No rules yet.'),
    h('button', { class: 'button', title: 'Write a new rule', onclick: () => { state.editing = -1; drawEditor(); } }, 'New rule'));
  }

  function drawEditor() {
    if (state.editing === null) { clear(editor); return; }
    const rule = state.editing === -1 ? { name: '', table: Object.keys(tables)[0], expression: '', description: '', via: {} }
      : { via: {}, ...state.rules[state.editing] };
    const name = h('input', { type: 'text', value: rule.name, required: true, pattern: '[A-Za-z0-9_\\-]+' });
    const tableSel = h('select', { onchange: () => { rule.table = tableSel.value; rule.via = {}; drawParents(); drawColumns(); } },
      Object.keys(tables).map((t) => h('option', { value: t, selected: t === rule.table }, t)));
    const description = h('input', { type: 'text', value: rule.description || '' });
    const expression = h('textarea', { rows: 3, spellcheck: 'false', value: rule.expression,
      'aria-label': 'Rule expression' });
    const parents = h('div', {});
    const columnsHelp = h('p', { class: 'help' });
    const result = h('div', { 'aria-live': 'polite' });
    const preview = h('div', {});

    function drawParents() {
      const fks = tables[rule.table].foreign_keys;
      clear(parents, fks.length ? h('fieldset', {}, h('legend', {}, 'Read a parent row (cross-table)', tip('parent')),
        fks.map((fk) => {
          const alias = Object.entries(rule.via).find(([, f]) => f === fk.name);
          const box = h('input', { type: 'checkbox', checked: Boolean(alias), onchange: () => {
            if (box.checked) rule.via[aliasInput.value || fk.ref_table] = fk.name;
            else for (const [a, f] of Object.entries(rule.via)) if (f === fk.name) delete rule.via[a];
            drawColumns();
          } });
          const aliasInput = h('input', { type: 'text', value: alias ? alias[0] : fk.ref_table, pattern: '[A-Za-z_][A-Za-z0-9_]*',
            'aria-label': `Name for ${fk.ref_table}`, onchange: () => {
              for (const [a, f] of Object.entries(rule.via)) if (f === fk.name) delete rule.via[a];
              if (box.checked) rule.via[aliasInput.value] = fk.name;
              drawColumns();
            } });
          return h('div', { class: 'inline' }, h('label', { class: 'check' }, box, ` ${fk.ref_table} (via ${fk.name}) as `), aliasInput);
        })) : null);
    }

    function drawColumns() {
      const own = tables[rule.table].columns.map((c) => c.name);
      const parentCols = Object.entries(rule.via).flatMap(([alias, fkName]) => {
        const fk = tables[rule.table].foreign_keys.find((f) => f.name === fkName);
        return fk && tables[fk.ref_table] ? tables[fk.ref_table].columns.map((c) => `${alias}.${c.name}`) : [];
      });
      columnsHelp.textContent = `Columns you can use: ${[...own, ...parentCols].join(', ')}`;
    }

    const snippets = h('select', { 'aria-label': 'Insert a pattern', onchange: () => {
      if (snippets.value) { expression.value = snippets.value; snippets.value = ''; }
    } }, h('option', { value: '' }, 'Start from a pattern...'),
    SNIPPETS.map(([label, text]) => h('option', { value: text }, label)));

    const testBtn = h('button', { type: 'button', class: 'button secondary',
      title: 'Check the condition against a small generated sample, without saving' }, 'Test against a preview');
    testBtn.addEventListener('click', async () => {
      const out = await busy(testBtn, result, async () => {
        if (!ctx.shared.previewId) {
          const built = await api('/api/preview', { method: 'POST',
            json: { project: ctx.name, config: ctx.config, preset: ctx.preset || null } });
          ctx.shared.previewId = built.id;
        }
        const run = () => api(`/api/preview/${ctx.shared.previewId}/rule-test`, { method: 'POST',
          json: { table: rule.table, expression: expression.value, via: rule.via } });
        try { return await run(); } catch (err) {
          ctx.shared.previewId = null;   // the preview expired; build a new one and retry once
          const built = await api('/api/preview', { method: 'POST',
            json: { project: ctx.name, config: ctx.config, preset: ctx.preset || null } });
          ctx.shared.previewId = built.id;
          return run();
        }
      });
      if (!out) return;
      if (!out.ok) { clear(result, notice('error', out.error)); clear(preview); return; }
      clear(result, notice(out.failed ? 'warn' : 'ok',
        `${out.checked} rows checked: ${out.passed} pass, ${out.failed} break the rule` +
        (out.unknown ? `, ${out.unknown} unknown (an empty value; a database CHECK lets these through).` : '.')));
      clear(preview, out.examples.length ? [h('h4', {}, 'Rows that break the rule'),
        table(Object.keys(out.examples[0]), out.examples)] : null);
    });

    const saveBtn = h('button', { type: 'submit', class: 'button', title: 'Save this rule to your draft' }, 'Save rule');
    const form = h('form', { class: 'panel', onsubmit: async (e) => {
      e.preventDefault();
      const next = { name: name.value.trim(), table: rule.table, expression: expression.value.trim() };
      if (description.value.trim()) next.description = description.value.trim();
      if (Object.keys(rule.via).length) next.via = { ...rule.via };
      if (!next.expression) { clear(result, notice('error', 'Write the condition every row must satisfy.')); return; }
      const clash = state.rules.some((r, i) => r.name === next.name && i !== state.editing);
      if (clash) { clear(result, notice('error', 'Another rule already has that name.')); return; }
      if (state.editing === -1) state.rules.push(next); else state.rules[state.editing] = next;
      state.editing = null; drawEditor(); drawList(); await save();
    } },
    h('h3', {}, state.editing === -1 ? 'New rule' : 'Edit rule'),
    field('Name', name), field('Table the rule applies to', tableSel),
    field('What it means (optional)', description), parents,
    field('Condition every row must satisfy', h('div', {}, snippets, expression),
      'Written like a SQL CHECK constraint. Empty values (NULL) pass unless you say otherwise. Example: closed_on IS NULL OR closed_on >= opened_on', 'condition'),
    columnsHelp,
    h('div', { class: 'inline' }, testBtn, saveBtn,
      h('button', { type: 'button', class: 'button secondary', onclick: () => { state.editing = null; drawEditor(); } }, 'Cancel')),
    result, preview);
    clear(editor, form);
    drawParents(); drawColumns();
  }

  clear(root,
    intro(h('strong', {}, 'Rules say what must always be true. '), 'For example \u201ca matter cannot close before it opens\u201d. ',
      'A rule can compare columns in the same row, or read a ', h('strong', {}, 'parent row'),
      ' (a matter reading its client). Click ', h('strong', {}, 'New rule'), ', write the condition, then ',
      h('strong', {}, 'Test against a preview'), ' to see how many rows break it before you save. ',
      'Rules are saved to your private draft; every finished dataset is checked against them again.'),
    status, list, editor);
  drawList();
}
