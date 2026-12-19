// Schema builder: add tables, and columns on existing tables, in the project's settings (`schema.added`).
// Nothing here edits the DDL file. Every change is checked by the server first (a dry run, so a problem is
// shown in the dialog and nothing is saved) and then saved to the user's own draft like any other setting.
import { api, clear, download, errorBox, h, notice, tip } from './util.js';

const TYPES = ['INT', 'BIGINT', 'SMALLINT', 'TINYINT', 'BIT', 'DECIMAL', 'NUMERIC', 'MONEY', 'FLOAT', 'REAL',
  'CHAR', 'VARCHAR', 'NCHAR', 'NVARCHAR', 'DATE', 'DATETIME', 'DATETIME2', 'SMALLDATETIME', 'TIME', 'UNIQUEIDENTIFIER'];
const LENGTH_TYPES = ['CHAR', 'VARCHAR', 'NCHAR', 'NVARCHAR'];
const PRECISION_TYPES = ['DECIMAL', 'NUMERIC'];
const INTEGER_TYPES = ['INT', 'BIGINT', 'SMALLINT', 'TINYINT'];
const DEFAULT_VOLUME = 25;                    // rows for a new table in a project with no default volume
const NAME = /^[A-Za-z_][A-Za-z0-9_]{0,127}$/;

const rowsOf = (obj) => Object.entries(obj || {});

export function schemaPanel(model, edit, redraw) {
  const enc = encodeURIComponent;
  const base = `/api/projects/${enc(model.project)}`;
  const config = enc(model.config);
  const added = () => (((model.payload.data || {}).schema || {}).added) || {};
  const data = () => model.payload.data || {};
  const errors = h('div', { 'aria-live': 'polite' });

  async function refreshTables() {
    model.tables = await api(`${base}/tables?config=${config}`);
  }

  // Check the ops on the server without saving; a problem the draft did not already have is returned.
  async function problemsOf(ops) {
    const reply = await api(`${base}/config/${config}/edit`, { method: 'POST', json: { ops, dry_run: true } });
    const known = new Set(model.payload.errors || []);
    return (reply.errors || []).filter((e) => !known.has(e));
  }
  async function apply(ops, into) {
    clear(into);
    try {
      const fresh = await problemsOf(ops);
      if (fresh.length) {
        clear(into, notice('error', 'This cannot be saved yet: ', h('ul', {}, fresh.map((e) => h('li', {}, e)))));
        return false;
      }
      await edit(ops);
      await refreshTables();
      return true;
    } catch (err) {
      clear(into, errorBox(err));
      return false;
    }
  }

  // The settings that mention a table or column the builder is about to remove, so none is left pointing at it.
  function cleanup(table, column) {
    const ops = [];
    const d = data();
    const dots = (name) => name.toLowerCase();
    if (!column) {
      if (d.volumes && table in d.volumes) ops.push({ op: 'delete', path: ['volumes', table] });
      if (d.tables && table in d.tables) ops.push({ op: 'delete', path: ['tables', table] });
      const out = (d.exclude_tables || []).filter((n) => dots(n) !== dots(table));
      if ((d.exclude_tables || []).length !== out.length) {
        ops.push(out.length ? { op: 'set', path: ['exclude_tables'], value: out } : { op: 'delete', path: ['exclude_tables'] });
      }
      return ops;
    }
    const overlay = (d.tables || {})[table] || {};
    for (const section of ['columns', 'column_docs']) {
      if (overlay[section] && column in overlay[section]) ops.push({ op: 'delete', path: ['tables', table, section, column] });
    }
    const out = (overlay.exclude_columns || []).filter((n) => dots(n) !== dots(column));
    if ((overlay.exclude_columns || []).length !== out.length) {
      ops.push(out.length ? { op: 'set', path: ['tables', table, 'exclude_columns'], value: out }
        : { op: 'delete', path: ['tables', table, 'exclude_columns'] });
    }
    return ops;
  }

  // --- the dialog: one table, or extra columns for an existing table ----------------------
  const dialog = h('dialog', { class: 'docs-dialog schema-dialog', 'aria-labelledby': 'schema-title' });
  const titleEl = h('h2', { id: 'schema-title', class: 'h5' });
  const body = h('div', {});
  const note = h('div', { 'aria-live': 'polite' });
  const saveBtn = h('button', { type: 'button', class: 'button' }, 'Save');
  const cancelBtn = h('button', { type: 'button', class: 'button secondary', onclick: () => dialog.close() }, 'Cancel');
  dialog.append(titleEl, body, note, h('div', { class: 'docs-dialog-actions' }, h('span', { class: 'docs-spacer' }, ''), cancelBtn, saveBtn));
  let opener = null;
  dialog.addEventListener('close', () => { if (opener) opener.focus(); });

  function columnRow(spec, locked, forNewTable) {
    const name = h('input', { type: 'text', 'aria-label': 'Column name', value: spec.name || '', readOnly: locked,
      maxlength: '128', placeholder: 'ColumnName' });
    const type = h('select', { 'aria-label': 'Type', disabled: locked }, TYPES.map((t) => h('option', { value: t }, t)));
    type.value = spec.type || 'INT';
    const size = h('input', { type: 'text', 'aria-label': 'Length, or precision and scale', class: 'schema-size',
      value: sizeText(spec), disabled: locked });
    const nullable = h('input', { type: 'checkbox', 'aria-label': 'May be empty', checked: spec.nullable !== false, disabled: locked });
    const def = h('input', { type: 'text', 'aria-label': 'Default', value: spec.default || '', placeholder: 'none',
      disabled: locked, maxlength: '200' });
    const identity = h('input', { type: 'checkbox', 'aria-label': 'Counts up by itself (identity)', checked: !!spec.identity,
      disabled: locked || !forNewTable });
    const key = h('input', { type: 'checkbox', 'aria-label': 'Primary key', checked: !!spec.key, disabled: !forNewTable });
    const unique = h('input', { type: 'checkbox', 'aria-label': 'Unique', checked: !!spec.unique, disabled: !forNewTable });
    const drop = h('button', { type: 'button', class: 'button secondary', 'aria-label': 'Remove this column',
      disabled: locked }, 'Remove');
    const row = h('tr', { class: 'schema-row' },
      h('td', {}, name), h('td', {}, type), h('td', {}, size), h('td', {}, nullable), h('td', {}, def),
      ...(forNewTable ? [h('td', {}, identity), h('td', {}, key), h('td', {}, unique)] : []), h('td', {}, drop));
    const hint = () => {
      const t = type.value;
      size.disabled = locked || !(LENGTH_TYPES.includes(t) || PRECISION_TYPES.includes(t));
      size.placeholder = LENGTH_TYPES.includes(t) ? 'length or MAX' : PRECISION_TYPES.includes(t) ? 'precision, scale' : '';
      if (size.disabled) size.value = '';
      identity.disabled = locked || !forNewTable || !INTEGER_TYPES.includes(t);
      if (identity.disabled) identity.checked = false;
    };
    type.addEventListener('change', hint);
    hint();
    row.read = () => {
      const out = { name: name.value.trim(), type: type.value };
      const sz = size.value.trim();
      if (LENGTH_TYPES.includes(out.type) && sz) out.length = /^max$/i.test(sz) ? 'MAX' : Number(sz);
      if (PRECISION_TYPES.includes(out.type) && sz) {
        const [p, s] = sz.split(/[ ,]+/).map(Number);
        out.precision = p;
        if (s !== undefined && !Number.isNaN(s)) out.scale = s;
      }
      if (!nullable.checked) out.nullable = false;
      if (def.value.trim()) out.default = def.value.trim();
      if (identity.checked) out.identity = true;
      return { spec: out, key: key.checked, unique: unique.checked };
    };
    row.onDrop = (fn) => drop.addEventListener('click', fn);
    return row;
  }

  function sizeText(spec) {
    if (spec.length !== undefined) return String(spec.length);
    if (spec.precision !== undefined) return `${spec.precision}${spec.scale !== undefined ? `, ${spec.scale}` : ''}`;
    return '';
  }

  function header(forNewTable) {
    const cols = ['Column', 'Type', 'Length / precision', 'May be empty', 'Default',
      ...(forNewTable ? ['Counts up', 'Key', 'Unique'] : []), ''];
    return h('thead', {}, h('tr', {}, cols.map((c) => h('th', { scope: 'col' }, c))));
  }

  // Add or change one new table.
  function openTable(existing, trigger) {
    opener = trigger;
    const isNew = !existing;
    const spec = existing ? existing[1] : { columns: [{ name: '', type: 'INT' }] };
    titleEl.textContent = isNew ? 'Add a table' : `Table ${existing[0]}`;
    const name = h('input', { type: 'text', id: 'schema-name', maxlength: '257', readOnly: !isNew, value: existing ? existing[0] : '',
      placeholder: 'TableName or schema.TableName' });
    const grid = h('tbody', {});
    const keyed = new Set(spec.primary_key || []);
    const uniqueCols = new Set((spec.unique || []).filter((u) => u.length === 1).map((u) => u[0]));
    const rows = [];
    const addRow = (col, locked) => {
      const row = columnRow({ ...col, key: keyed.has(col.name), unique: uniqueCols.has(col.name) }, locked, true);
      row.onDrop(() => { rows.splice(rows.indexOf(row), 1); row.remove(); });
      rows.push(row);
      grid.append(row);
    };
    spec.columns.forEach((c) => addRow(c, !isNew));
    const addCol = h('button', { type: 'button', class: 'button secondary', onclick: () => addRow({ name: '', type: 'INT' }, false) },
      'Add a column');
    const links = [];
    const linkBox = h('div', {});
    const addLink = (link) => {
      const own = h('input', { type: 'text', 'aria-label': 'Link columns here (comma separated)', value: link ? link.columns.join(', ') : '',
        placeholder: 'ClientID' });
      const parent = h('select', { 'aria-label': 'Points to table' }, [h('option', { value: '' }, '(choose a table)'),
        ...Object.keys(model.tables).filter((t) => t !== (existing ? existing[0] : name.value.trim()))
          .map((t) => h('option', { value: t }, t))]);
      const theirs = h('input', { type: 'text', 'aria-label': 'Their columns (comma separated)',
        value: link ? link.references.columns.join(', ') : '', placeholder: 'ClientID' });
      if (link) parent.value = link.references.table;
      const drop = h('button', { type: 'button', class: 'button secondary' }, 'Remove link');
      const row = h('div', { class: 'schema-link inline' }, 'Columns ', own, ' point to ', parent, ' columns ', theirs, drop);
      drop.addEventListener('click', () => { links.splice(links.indexOf(row), 1); row.remove(); });
      row.read = () => ({ columns: own.value.split(/\s*,\s*/).filter(Boolean),
        references: { table: parent.value, columns: theirs.value.split(/\s*,\s*/).filter(Boolean) } });
      links.push(row);
      linkBox.append(row);
    };
    (spec.links || []).forEach(addLink);
    const addLinkBtn = h('button', { type: 'button', class: 'button secondary', onclick: () => addLink(null) }, 'Add a link');
    clear(body,
      h('div', { class: 'docs-field' }, h('label', { for: 'schema-name' }, 'Table name'), name),
      isNew ? null : h('p', { class: 'muted' }, 'A table’s name and its existing columns cannot be changed here: remove the table and add it again.'),
      h('table', { class: 'table table-sm schema-grid' }, header(true), grid), addCol,
      h('h3', { class: 'h6' }, 'Links to other tables', tip('declared_fks')), linkBox, addLinkBtn);
    saveBtn.onclick = async () => {
      const tname = name.value.trim();
      const problems = [];
      if (!/^([A-Za-z_][A-Za-z0-9_]{0,127}\.)?[A-Za-z_][A-Za-z0-9_]{0,127}$/.test(tname)) problems.push('Give the table a name: letters, digits and underscores, with an optional schema prefix.');
      const read = rows.map((r) => r.read());
      if (!read.length) problems.push('A table needs at least one column.');
      if (read.some((r) => !NAME.test(r.spec.name))) problems.push('Every column needs a name: letters, digits and underscores.');
      if (new Set(read.map((r) => r.spec.name.toLowerCase())).size !== read.length) problems.push('Two columns have the same name.');
      if (problems.length) { clear(note, notice('error', h('ul', {}, problems.map((p) => h('li', {}, p))))); return; }
      const value = { columns: read.map((r) => r.spec) };
      const pk = read.filter((r) => r.key).map((r) => r.spec.name);
      if (pk.length) value.primary_key = pk;
      const uniq = read.filter((r) => r.unique).map((r) => [r.spec.name]);
      if (uniq.length) value.unique = uniq;
      const lk = links.map((l) => l.read()).filter((l) => l.columns.length || l.references.table);
      if (lk.length) value.links = lk;
      const ops = [{ op: 'set', path: ['schema', 'added', 'tables', tname], value }];
      const d = data();
      if (isNew && d.default_volume === undefined && !(d.volumes && tname in d.volumes)) {
        ops.push({ op: 'set', path: ['volumes', tname], value: DEFAULT_VOLUME });
      }
      if (await apply(ops, note)) { dialog.close(); redraw(); }
    };
    clear(note);
    dialog.showModal();
    (isNew ? name : addCol).focus();
  }

  // Add columns to a table the DDL (or an earlier addition) already defines.
  function openColumns(trigger) {
    opener = trigger;
    titleEl.textContent = 'Add columns to an existing table';
    const addedTables = new Set(Object.keys(added().tables || {}));
    const choices = Object.keys(model.tables).filter((t) => !addedTables.has(t));
    const pick = h('select', { id: 'schema-existing' }, choices.map((t) => h('option', { value: t }, t)));
    const grid = h('tbody', {});
    const rows = [];
    const addRow = () => {
      const row = columnRow({ name: '', type: 'INT' }, false, false);
      row.onDrop(() => { rows.splice(rows.indexOf(row), 1); row.remove(); });
      rows.push(row);
      grid.append(row);
    };
    addRow();
    clear(body,
      h('div', { class: 'docs-field' }, h('label', { for: 'schema-existing' }, 'Table'), pick),
      h('p', { class: 'muted' }, 'A column added to a table that already holds rows in a database must be allowed to be empty or have a default.'),
      h('table', { class: 'table table-sm schema-grid' }, header(false), grid),
      h('button', { type: 'button', class: 'button secondary', onclick: addRow }, 'Add a column'));
    saveBtn.onclick = async () => {
      const read = rows.map((r) => r.read().spec);
      const problems = [];
      if (!choices.length) problems.push('There is no table to add columns to.');
      if (!read.length || read.some((s) => !NAME.test(s.name))) problems.push('Every column needs a name: letters, digits and underscores.');
      if (read.some((s) => s.nullable === false && !s.default)) problems.push('A column that cannot be empty needs a default.');
      if (problems.length) { clear(note, notice('error', h('ul', {}, problems.map((p) => h('li', {}, p))))); return; }
      const table = pick.value;
      const have = (added().columns || {})[table] || [];
      if (!await apply([{ op: 'set', path: ['schema', 'added', 'columns', table], value: [...have, ...read] }], note)) return;
      dialog.close();
      redraw();
    };
    clear(note);
    dialog.showModal();
    pick.focus();
  }

  async function removeTable(name) {
    const ops = [{ op: 'delete', path: ['schema', 'added', 'tables', name] }, ...cleanup(name)];
    if (await apply(ops, errors)) redraw();
  }
  async function removeColumn(table, column) {
    const left = ((added().columns || {})[table] || []).filter((c) => c.name !== column);
    const ops = [left.length ? { op: 'set', path: ['schema', 'added', 'columns', table], value: left }
      : { op: 'delete', path: ['schema', 'added', 'columns', table] }, ...cleanup(table, column)];
    if (await apply(ops, errors)) redraw();
  }

  // --- the list -------------------------------------------------------------------------
  const tables = rowsOf(added().tables);
  const extra = rowsOf(added().columns);
  const addTable = h('button', { type: 'button', class: 'button', onclick: (e) => openTable(null, e.currentTarget) }, 'Add a table');
  const addColumns = h('button', { type: 'button', class: 'button secondary', onclick: (e) => openColumns(e.currentTarget) },
    'Add columns to an existing table');
  const script = download(`${base}/ddl?config=${config}`, 'Download DDL');
  const tableCards = tables.map(([name, spec]) => {
    const edit_ = h('button', { type: 'button', class: 'button secondary', 'aria-label': `Edit table ${name}`,
      onclick: (e) => openTable([name, spec], e.currentTarget) }, 'Edit');
    const drop = h('button', { type: 'button', class: 'button secondary', 'aria-label': `Remove table ${name}`,
      onclick: () => removeTable(name) }, 'Remove');
    return h('div', { class: 'tables-row' }, h('strong', {}, name), ` ${spec.columns.length} column${spec.columns.length === 1 ? '' : 's'}`,
      h('span', { class: 'muted' }, ` — ${spec.columns.map((c) => c.name).join(', ')}`), h('div', { class: 'inline' }, edit_, drop));
  });
  const columnCards = extra.flatMap(([table, cols]) => cols.map((c) => {
    const drop = h('button', { type: 'button', class: 'button secondary', 'aria-label': `Remove column ${c.name} from ${table}`,
      onclick: () => removeColumn(table, c.name) }, 'Remove');
    return h('div', { class: 'tables-row' }, h('strong', {}, `${table}.${c.name}`), h('span', { class: 'muted' }, ` ${c.type}`), ' ', drop);
  }));
  return h('div', { class: 'panel' }, h('h2', {}, 'Schema', tip('schema_added')),
    h('p', { class: 'muted' }, 'Add tables and columns that the imported SQL does not have, or build a whole schema from nothing. ',
      'The SQL file is never changed: what you add is saved in your draft, goes through review like other settings, and behaves like ',
      'any other table or column (generators, rules, diagram, documents, runs and loads). Download DDL gives a script of the schema.'),
    h('div', { class: 'inline' }, addTable, addColumns, script), errors,
    tables.length ? h('h3', { class: 'h6' }, 'Tables you added') : null, ...tableCards,
    columnCards.length ? h('h3', { class: 'h6' }, 'Columns you added to existing tables') : null, ...columnCards,
    !tables.length && !columnCards.length ? h('p', { class: 'muted' }, 'Nothing added yet.') : null, dialog);
}
