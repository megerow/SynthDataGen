// Example queries: question-and-SQL pairs that show an LLM how this schema is queried. They go in
// the LLM pack and in the export for MCP. Each pair is a file in the project's queries/ folder,
// shared with everyone who opens the project. A pair is saved only when it passes every check, and
// its text is never sent to the AI assistant.
import { api, busy, clear, errorBox, h, notice } from './util.js';

const NAME_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,59}$/;

// The panel. `onChanged` runs after a save or delete, so the tab can recount the pack.
export function queriesPanel(ctx, onChanged) {
  const enc = encodeURIComponent;
  const base = `/api/projects/${enc(ctx.name)}/queries`;
  const cfg = `config=${enc(ctx.config)}`;
  const errors = h('div', { 'aria-live': 'polite' });
  const list = h('div', {});
  let limits = { max_sql_chars: 4000, max_text_chars: 300, dialects: { tsql: 'T-SQL', sqlite: 'SQLite' } };

  // --- the dialog --------------------
  const title = h('h2', { id: 'docs-q-title', class: 'h5' });
  const dialogErr = h('div', { 'aria-live': 'polite', class: 'docs-dialog-error' });
  const nameBox = h('input', { type: 'text', id: 'docs-q-name', maxlength: '60', autocomplete: 'off',
    placeholder: 'open_matters_by_group' });
  const question = h('input', { type: 'text', id: 'docs-q-question', placeholder: 'Which clients have unpaid invoices?' });
  const dialect = h('select', { id: 'docs-q-dialect' });
  const note = h('input', { type: 'text', id: 'docs-q-note', placeholder: 'Optional: what the query assumes' });
  const sql = h('textarea', { id: 'docs-q-sql', rows: '10', spellcheck: 'false', class: 'docs-sql',
    placeholder: 'SELECT …' });
  const extraNote = h('p', { class: 'muted small', hidden: true });
  const fictional = h('input', { type: 'checkbox', id: 'docs-q-fictional' });
  const checkBtn = h('button', { type: 'button', class: 'button secondary' }, 'Check');
  const saveBtn = h('button', { type: 'button', class: 'button' }, 'Save');
  const cancelBtn = h('button', { type: 'button', class: 'button secondary', onclick: () => dialog.close() }, 'Cancel');
  const nameField = h('div', { class: 'docs-field' }, h('label', { for: 'docs-q-name' }, 'Name (the file name)'), nameBox);
  const dialog = h('dialog', { class: 'docs-dialog', 'aria-labelledby': 'docs-q-title' },
    title, dialogErr, nameField,
    h('div', { class: 'docs-field' }, h('label', { for: 'docs-q-question' }, 'Question'), question),
    h('div', { class: 'docs-field' }, h('label', { for: 'docs-q-dialect' }, 'SQL dialect'), dialect),
    h('div', { class: 'docs-field' }, h('label', { for: 'docs-q-sql' }, 'SQL (one read-only query)'), sql),
    h('div', { class: 'docs-field' }, h('label', { for: 'docs-q-note' }, 'Note'), note),
    extraNote,
    h('div', { class: 'docs-field form-check' }, fictional,
      h('label', { for: 'docs-q-fictional', class: 'form-check-label' },
        ' This pair is fictional: it holds no real client, matter, personnel or other real data.')),
    h('div', { class: 'docs-dialog-actions' }, checkBtn, h('span', { class: 'docs-spacer' }), cancelBtn, saveBtn));
  let editing = null;          // { name, sha256, extra } when changing a pair; null when adding one
  let opener = null;
  dialog.addEventListener('close', () => { if (opener) opener.focus(); opener = null; });

  function body() {
    return { question: question.value, sql: sql.value, dialect: dialect.value, note: note.value,
      extra: editing ? editing.extra : {} };
  }
  checkBtn.addEventListener('click', async () => {
    const name = editing ? editing.name : (nameBox.value.trim() || 'check');
    const result = await busy(checkBtn, dialogErr, () => api(`${base}/check?${cfg}`, { method: 'POST', json: { ...body(), name } }));
    if (!result) return;
    clear(dialogErr, result.ok
      ? notice('info', `It passes every check. It reads ${result.tables.join(', ')}.`)
      : notice('warn', `Not usable yet: ${result.problem}.`));
  });
  saveBtn.addEventListener('click', async () => {
    if (!editing && !NAME_RE.test(nameBox.value.trim())) {
      clear(dialogErr, notice('warn', 'A name starts with a letter or digit and uses letters, digits, “-” and “_” (at most 60).'));
      nameBox.focus();
      return;
    }
    const done = await busy(saveBtn, dialogErr, () => (editing
      ? api(`${base}/${enc(editing.name)}?${cfg}`, { method: 'PUT',
        json: { ...body(), base_sha256: editing.sha256, confirm_fictional: fictional.checked } })
      : api(`${base}?${cfg}`, { method: 'POST',
        json: { ...body(), name: nameBox.value.trim(), confirm_fictional: fictional.checked } })));
    if (!done) return;
    dialog.close();
    clear(errors, notice('info', editing ? `Saved ${editing.name}.` : `Added ${done.added}.`));
    await load();
    onChanged();
  });

  function openDialog(pair, button) {
    opener = button;
    editing = pair ? { name: pair.name, sha256: pair.sha256, extra: pair.extra || {} } : null;
    title.textContent = pair ? `Edit ${pair.name}` : 'Add an example query';
    nameField.hidden = !!pair;
    nameBox.value = '';
    question.value = pair ? pair.question : '';
    question.maxLength = limits.max_text_chars;
    note.value = pair ? pair.note : '';
    note.maxLength = limits.max_text_chars;
    sql.value = pair ? pair.sql : '';
    sql.maxLength = limits.max_sql_chars;
    dialect.replaceChildren(...Object.entries(limits.dialects).map(([k, label]) => h('option', { value: k }, label)));
    dialect.value = pair ? pair.dialect : 'tsql';
    const extra = Object.entries(editing ? editing.extra : {});
    extraNote.hidden = !extra.length;
    extraNote.textContent = extra.length
      ? `Kept as they are: ${extra.map(([k, v]) => `${k}: ${v || '(none)'}`).join('; ')}.` : '';
    fictional.checked = false;
    clear(dialogErr, pair && pair.problem ? notice('warn', `This pair is not used yet: ${pair.problem}.`) : null);
    dialog.showModal();
    (pair ? question : nameBox).focus();
  }

  async function edit(row, button) {
    const pair = await busy(button, errors, () => api(`${base}/${enc(row.name)}?${cfg}`));
    if (pair) openDialog(pair, button);
  }
  async function remove(row, button) {
    if (!confirm(`Delete the example query ${row.name}? It is kept aside in the project's queries/.removed folder.`)) return;
    const query = row.sha256 ? `?base_sha256=${enc(row.sha256)}` : '';
    const done = await busy(button, errors, () => api(`${base}/${enc(row.name)}${query}`, { method: 'DELETE' }));
    if (!done) return;
    clear(errors, notice('info', `Deleted ${row.name}.`));
    await load();
    onChanged();
  }

  function rowFor(row) {
    const editBtn = h('button', { type: 'button', class: 'button secondary btn-sm', 'aria-label': `Edit ${row.name}` }, 'Edit');
    const delBtn = h('button', { type: 'button', class: 'button danger btn-sm', 'aria-label': `Delete ${row.name}` }, 'Delete');
    editBtn.addEventListener('click', () => edit(row, editBtn));
    delBtn.addEventListener('click', () => remove(row, delBtn));
    return h('tr', {},
      h('th', { scope: 'row' }, row.name),
      h('td', {}, row.question || h('span', { class: 'muted' }, '—')),
      h('td', {}, row.tables.join(', ')),
      h('td', {}, row.problem ? h('span', { class: 'text-danger' }, `Not used: ${row.problem}`) : 'Used'),
      h('td', { class: 'inline' }, editBtn, delBtn));
  }

  async function load() {
    let result;
    try { result = await api(`${base}?${cfg}`); } catch (err) { clear(errors, errorBox(err)); return; }
    limits = result;
    const add = h('button', { type: 'button', class: 'button secondary' }, 'Add an example query');
    add.addEventListener('click', () => openDialog(null, add));
    clear(list,
      result.pairs.length
        ? h('table', { class: 'table table-sm docs-grid' },
          h('thead', {}, h('tr', {}, ['Name', 'Question', 'Tables', 'Status', ''].map((t) => h('th', { scope: 'col' }, t)))),
          h('tbody', {}, result.pairs.map(rowFor)))
        : h('p', { class: 'muted' }, 'No example queries yet.'),
      h('p', { class: 'inline' }, add,
        h('span', { class: 'muted' }, ` ${result.pairs.length} of at most ${result.max_pairs}.`)));
  }

  const panel = h('div', { class: 'panel' },
    h('h3', {}, 'Example queries'),
    h('p', { class: 'muted' }, 'A question and the SQL that answers it show an LLM how this schema is queried. ',
      'Each pair must be one read-only query that names only tables in the schema. A pair goes in the pack ',
      'only when every table it reads is in view. Pairs are shared with everyone who opens this project, ',
      'and their text is never sent to the AI assistant.'),
    errors, list, dialog);
  load();
  return panel;
}
