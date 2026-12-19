// Run: start the same command a terminal would, stream its output, and offer the results.
import { assistantAllows, explainFailure } from './assist.js';
import { api, bytes, busy, clear, download, field, h, intro, notice, termText, tip, url } from './util.js';

const enc = encodeURIComponent;
const FORMATS = [
  ['xlsx', 'Excel workbook (.xlsx)', 'One sheet per table, plus an About sheet. Best for looking at data in Excel.'],
  ['csv', 'CSV files', 'One plain file per table. Works everywhere and has no row limit.'],
  ['json', 'JSON', 'One file per table, for developers.'],
  ['sql', 'SQL INSERT script', 'A script of INSERT statements, for developers.'],
];
const AUTH = [['', 'Default (sign in with your browser)'], ['interactive', 'Browser sign-in'],
  ['devicecode', 'Device code (follow the instructions in the output)'],
  ['serviceprincipal', 'Service principal (from environment)'], ['managedidentity', 'Managed identity']];
const SQL_LOGIN = ['sql', 'SQL login (user name and password from the environment)'];
const WINDOWS_LOGIN = ['windows', 'Windows sign-in (your logged-on Windows account)'];
const ACTIONS = [
  ['validate', 'Check only (nothing is written)'],
  ['generate', 'Create files (Excel, CSV, ...)'],
  ['load_sqlite', 'Load into a local SQLite file'],
  ['load_sqlserver', 'Load into a sandbox SQL Server'],
];

// Tables that (directly or through others) point at the ones given: skipping a parent means
// skipping these too, because their rows would refer to parents that are never loaded.
function dependents(tables, chosen) {
  const set = new Set(chosen);
  let changed = true;
  while (changed) {
    changed = false;
    for (const [name, info] of Object.entries(tables)) {
      if (set.has(name)) continue;
      if (info.foreign_keys.some((fk) => set.has(fk.ref_table) && fk.ref_table !== name)) { set.add(name); changed = true; }
    }
  }
  return set;
}

export async function runTab(root, ctx) {
  const base = `/api/projects/${enc(ctx.name)}`;
  const [safety, tables, cfg] = await Promise.all([api('/api/safety'), api(`${base}/tables?config=${enc(ctx.config)}`),
    api(`${base}/config/${enc(ctx.config)}`).catch(() => ({}))]);
  const configSkips = new Set((((cfg.data || {}).load || {}).skip_tables || []).map((n) => String(n).toLowerCase()));
  const inConfig = (name) => configSkips.has(name.toLowerCase()) || configSkips.has(name.toLowerCase().replace(/^[^.]*\./, ''));
  // Loading into SQL Server is only offered when the owner has permitted at least one server.
  const offered = ACTIONS.filter(([v]) => v !== 'load_sqlserver' || safety.allowed_sql_servers.length > 0);
  const action = h('select', { 'aria-label': 'What to do' },
    offered.map(([v, l]) => h('option', { value: v, selected: v === 'generate' }, l)));
  const actionHelp = h('span', { class: 'help' });
  const preset = h('select', { 'aria-label': 'Preset' }, h('option', { value: '' }, 'Full size (config as written)'),
    ctx.presets.map((p) => h('option', { value: p.name, selected: p.name === ctx.preset }, p.draft_only ? `${p.name} (in your draft)` : p.name)));
  const useDraft = h('input', { type: 'checkbox', checked: true });
  const formats = FORMATS.map(([id, label, hint]) => ({ id, label, hint,
    box: h('input', { type: 'checkbox', checked: id === 'xlsx' }) }));
  const server = h('select', { 'aria-label': 'SQL Server' }, h('option', { value: '' }, 'Choose...'),
    safety.allowed_sql_servers.map((s) => h('option', { value: s }, s)));
  const database = h('input', { type: 'text', placeholder: 'database name', pattern: '[A-Za-z0-9_.\\-]+' });
  // In the Docker image there is no browser and no Windows account: device code or a SQL login only.
  const docker = safety.in_docker;
  const authChoices = [...(docker ? [['', 'Default (device code: follow the instructions in the output)'],
    ['devicecode', 'Device code (follow the instructions in the output)'],
    ['serviceprincipal', 'Service principal (from environment)'], ['managedidentity', 'Managed identity']] : AUTH),
  ...(safety.windows_login_allowed && !docker ? [WINDOWS_LOGIN] : []),
  ...(safety.sql_login_allowed ? [SQL_LOGIN] : [])];
  const auth = h('select', { 'aria-label': 'Sign-in' }, authChoices.map(([v, l]) => h('option', { value: v }, l)));
  const sqlNote = h('p', { class: 'help', hidden: true },
    safety.sql_login_variables_set
      ? 'The SQL login variables are set in the environment this app was started from (the values are never shown).'
      : 'The SQL login variables SYNTHGEN_SQL_UID and SYNTHGEN_SQL_PWD are not set in the environment this app was started from, so this will fail.');
  auth.addEventListener('change', () => { sqlNote.hidden = auth.value !== 'sql'; });
  const dockerNote = docker ? h('p', { class: 'help' },
    'This copy runs in Docker, so Windows sign-in is not available. To use a SQL login, start the container with ',
    'SYNTHGEN_SQL_UID and SYNTHGEN_SQL_PWD set (docker run -e). Otherwise use device code.') : null;
  const replace = h('input', { type: 'checkbox' });
  const existing = h('input', { type: 'checkbox' });
  const emptyFirst = h('input', { type: 'checkbox', 'aria-label': 'Empty these tables first', disabled: true });
  const confirmDb = h('input', { type: 'text', placeholder: 'type the database name', autocomplete: 'off',
    'aria-label': 'Type the database name to confirm' });
  const planButton = h('button', { class: 'button secondary', title: 'List what would be deleted, with the current row counts. Nothing is changed.' },
    'Show the plan');
  const emptyPanel = h('div', { class: 'panel-inset', hidden: true },
    notice('warn', h('strong', {}, 'This deletes rows. '),
      'Before loading, every row in the tables this load fills is deleted (tables listed as protected are never touched). ',
      'It all happens in one step: if the load fails, the rows are put back. Click ', h('strong', {}, 'Show the plan'),
      ' to see which tables and how many rows, then type the database name to confirm.'),
    planButton,
    field('Confirm', confirmDb, 'Type the database name exactly to enable Start.'));
  const emptyHelp = h('small', { class: 'muted d-block' });

  // The database drop-down. It exists only when the owner has set a name prefix in the locked settings;
  // otherwise the Database box below is all there is, as before. Typing a name always still works.
  const picker = safety.database_picker || { enabled: false };
  const dbSelect = h('select', { 'aria-label': 'Existing databases' });
  const dbNote = h('p', { class: 'help', 'aria-live': 'polite' });
  const fillDatabases = (names) => {
    clear(dbSelect, h('option', { value: '' }, 'Choose a database...'),
      names.map((n) => h('option', { value: n, selected: n === database.value.trim() }, n)));
  };
  let listing = 0;
  const loadDatabases = async () => {
    if (!picker.enabled) return;
    const seq = ++listing;
    fillDatabases([]);
    if (!server.value) { dbNote.textContent = 'Choose a server to see its databases.'; return; }
    dbNote.textContent = 'Reading the list of databases...';
    let reply;
    try {
      reply = await api(`/api/sqlserver/databases?server=${enc(server.value)}&auth=${enc(auth.value)}`);
    } catch (err) {
      reply = { databases: [], message: err.message };
    }
    if (seq !== listing) return;                       // the server or sign-in changed meanwhile
    fillDatabases(reply.databases);
    dbNote.textContent = reply.message
      || (reply.databases.length ? '' : `No databases start with "${picker.prefix}" yet.`);
  };
  dbSelect.addEventListener('change', () => {
    if (dbSelect.value) { database.value = dbSelect.value; sync(); }
  });
  server.addEventListener('change', loadDatabases);
  auth.addEventListener('change', loadDatabases);
  // The list needs the SQL login, so start there when it is available and ready.
  if (picker.enabled && safety.sql_login_allowed && safety.sql_login_variables_set) {
    auth.value = 'sql';
    sqlNote.hidden = false;
  }

  // Tables to leave out of this load (those already skipped in Settings are shown ticked and fixed).
  const skipBoxes = Object.keys(tables).map((name) => {
    const fixed = inConfig(name);
    const box = h('input', { type: 'checkbox', checked: fixed, disabled: fixed, 'aria-label': `Skip ${name}` });
    return { name, fixed, box };
  });
  const skipNote = h('p', { class: 'help', 'aria-live': 'polite' });
  const chosenSkips = () => skipBoxes.filter((s) => s.box.checked).map((s) => s.name);
  const syncSkips = () => {
    const need = dependents(tables, chosenSkips());
    const added = [];
    for (const s of skipBoxes) if (need.has(s.name) && !s.box.checked) { s.box.checked = true; added.push(s.name); }
    skipNote.textContent = added.length
      ? `Also skipped, because they point to a skipped table: ${added.join(', ')}.` : '';
  };
  for (const s of skipBoxes) s.box.addEventListener('change', () => {
    if (!s.box.checked) {                       // a table needed by a skipped one stays skipped
      const others = skipBoxes.filter((o) => o !== s && o.box.checked).map((o) => o.name);
      if (dependents(tables, others).has(s.name)) { s.box.checked = true; skipNote.textContent = `${s.name} points to another skipped table, so it stays skipped.`; return; }
    }
    syncSkips();
  });
  const skipBox = h('fieldset', {}, h('legend', {}, 'Tables to skip', tip('skip_tables')),
    h('p', { class: 'help' }, 'Ticked tables are left out of this load entirely: not created, not emptied, not loaded. ',
      'Tables skipped in Settings are ticked already. Skipping a table also skips the tables that point to it.'),
    h('div', { class: 'checks-inline' }, skipBoxes.map((s) => h('label', { class: 'check' }, s.box,
      ` ${s.name}`, s.fixed ? h('small', { class: 'muted' }, ' (from settings)') : null))),
    skipNote);

  const formatsBox = h('fieldset', {}, h('legend', {}, 'Which files?', tip('formats')),
    formats.map((f) => h('label', { class: 'check', title: f.hint }, f.box,
      h('span', {}, f.label, h('small', { class: 'muted d-block' }, f.hint)))));
  const sqlBox = h('fieldset', {}, h('legend', {}, 'Sandbox SQL Server', tip('action_load_sqlserver')),
    safety.allowed_sql_servers.length ? null
      : notice('warn', 'No SQL Servers are on the permitted list for this installation, so loading is unavailable.'),
    field('Server', server, 'Only servers on the locked, permitted list are offered.', 'sqlserver'),
    field('Sign-in', auth, picker.enabled
      ? 'The list of databases needs the SQL login. Otherwise you sign in with your own account. Nothing is stored.'
      : 'You sign in with your own account. Nothing is stored.', 'auth'), sqlNote, dockerNote,
    picker.enabled ? field('Existing databases', dbSelect,
      `Databases on this server whose names start with "${picker.prefix}". Pick one to fill in the box below.`) : null,
    picker.enabled ? dbNote : null,
    field('Database', database, picker.enabled
      ? `The database to load into; it must start with "${picker.prefix}". Tables are created inside it.`
      : 'The name of the database to load into. Tables are created inside it.'),
    h('label', { class: 'check', title: termText('replace') }, replace, ' Replace tables this tool created earlier'),
    h('label', { class: 'check', title: termText('existing_schema') }, existing, ' The tables already exist; load rows only'),
    h('label', { class: 'check', title: termText('empty_first') }, emptyFirst, ' Empty these tables first (deletes their rows)'),
    emptyHelp, emptyPanel);
  const start = h('button', { class: 'button', title: 'Start the run. You can watch its output below.' }, 'Start');
  const sync = () => {
    formatsBox.hidden = action.value !== 'generate';
    sqlBox.hidden = action.value !== 'load_sqlserver';
    skipBox.hidden = !['load_sqlite', 'load_sqlserver'].includes(action.value);
    actionHelp.textContent = termText(`action_${action.value}`);
    // emptying needs the locked setting, and tables that already exist
    const allowed = safety.empty_tables_allowed;
    emptyFirst.disabled = !allowed || !existing.checked;
    if (emptyFirst.disabled) emptyFirst.checked = false;
    emptyHelp.textContent = !allowed
      ? 'Switched off. Only the owner can turn this on, in the locked safety settings.'
      : !existing.checked ? 'Tick “The tables already exist” first.' : '';
    emptyPanel.hidden = !(emptyFirst.checked && action.value === 'load_sqlserver');
    const needsConfirm = !emptyPanel.hidden;
    start.disabled = needsConfirm && (!database.value.trim() || confirmDb.value.trim() !== database.value.trim());
    start.title = start.disabled ? 'Type the database name to confirm the deletion' : 'Start the run. You can watch its output below.';
  };
  for (const el of [action, existing, emptyFirst]) el.addEventListener('change', sync);
  for (const el of [confirmDb, database]) el.addEventListener('input', sync);
  sync();
  loadDatabases();

  const errors = h('div', { 'aria-live': 'polite' });
  const live = h('div', {});

  const requestBody = (extra = {}) => {
    ctx.preset = preset.value || null;
    const loads = ['load_sqlite', 'load_sqlserver'].includes(action.value);
    return { project: ctx.name, config: ctx.config, action: action.value, preset: ctx.preset,
      use_draft: useDraft.checked, formats: formats.filter((f) => f.box.checked).map((f) => f.id),
      sqlserver: server.value || null, database: database.value || null, auth: auth.value || null,
      replace: replace.checked, existing_schema: existing.checked,
      skip_tables: loads ? skipBoxes.filter((s) => s.box.checked && !s.fixed).map((s) => s.name) : [],
      empty_first: emptyFirst.checked && action.value === 'load_sqlserver', ...extra };
  };
  start.addEventListener('click', async () => {
    const body = requestBody({ confirm_database: confirmDb.value.trim() || null });
    const run = await busy(start, errors, () => api('/api/runs', { method: 'POST', json: body }));
    if (run) follow(live, run.id, ctx);
  });
  planButton.addEventListener('click', async () => {
    const run = await busy(planButton, errors, () => api('/api/runs', { method: 'POST', json: requestBody({ plan_only: true }) }));
    if (run) follow(live, run.id, ctx);
  });

  clear(root,
    intro(h('strong', {}, 'Make the full data set. '), 'Choose what to do, then Start. ',
      h('strong', {}, 'To get Excel files:'), ' pick “Create files” and tick “Excel workbook”. ',
      'When the run finishes, your files are listed under ', h('em', {}, 'Results'),
      ' with download links (and kept under History). Want a quick look at a small sample first? Use ',
      h('a', { href: `#/p/${enc(ctx.name)}/preview` }, 'Preview'), '.'),
    h('div', { class: 'panel' },
      field('What to do', h('div', {}, action, actionHelp)),
      field('Size', preset, 'Presets are listed under Settings. Full size uses the row counts as written.', 'preset'),
      h('label', { class: 'check', title: termText('draft') }, useDraft, ' Include my unsaved draft'),
      formatsBox, sqlBox, skipBox, start),
    errors, live);
}

export function follow(root, runId, ctx) {
  const log = h('pre', { class: 'log', tabindex: 0, 'aria-label': 'Run output' });
  const head = h('div', {});
  const files = h('div', {});
  const cancel = h('button', { class: 'button danger', title: 'Stop this run' }, 'Cancel');
  clear(root, h('div', { class: 'panel' }, h('h2', {}, 'Run'), head, log, files));
  let next = 0;
  let timer;
  let explainable = false;      // may the person ask the assistant to explain a failure? (the owner decides)
  assistantAllows('explain_failure').then((yes) => { explainable = yes; });

  cancel.addEventListener('click', async () => { await api(`/api/runs/${runId}/cancel`, { method: 'POST' }); });

  const poll = async () => {
    let r;
    try {
      r = await api(`/api/runs/${runId}?after=${next}`);
    } catch (err) {
      clear(head, notice('error', err.message)); return;
    }
    if (r.lines.length) {
      const atEnd = log.scrollTop + log.clientHeight >= log.scrollHeight - 20;
      log.append(document.createTextNode(`${r.lines.join('\n')}\n`));
      if (atEnd) log.scrollTop = log.scrollHeight;
    }
    next = r.next;
    const running = r.status === 'running' || r.status === 'cancelling';
    clear(head, running ? [notice('info', h('span', { class: 'spinner' }),
      r.status === 'running' ? 'Running...' : 'Cancelling...'),
    r.status === 'running' ? cancel : null]
      : [notice(r.status === 'succeeded' ? 'ok' : 'error',
        r.status === 'succeeded' ? 'Finished.' : `Did not finish (${r.status}). The output below says why.`),
        r.status === 'failed' && explainable ? h('button', { class: 'button secondary btn-sm', title: 'Ask the assistant to explain this in plain words',
          onclick: () => explainFailure(runId) }, 'Explain this failure') : null]);
    if (running) { timer = setTimeout(poll, 700); return; }
    clear(files, filesView(runId, r.files));
  };
  poll();
  return () => clearTimeout(timer);
}

export function filesView(runId, files) {
  if (!files.length) return null;
  const hasExcel = files.some((f) => f.path.endsWith('.xlsx'));
  const list = files.map((f) => h('li', {},
    h('a', { href: url(`/api/runs/${enc(runId)}/files/${f.path.split('/').map(enc).join('/')}`), download: '' }, f.path),
    h('small', {}, ` ${bytes(f.bytes)}`)));
  return h('div', {}, h('h3', {}, 'Results'),
    h('p', { class: 'muted' }, hasExcel
      ? 'Download dataset.xlsx and open it in Excel: each table is a sheet. '
      : 'Click a file to download it, or take everything as one zip.',
    ' These files stay in your project folder and under History.'),
    h('ul', {}, list), download(`/api/runs/${enc(runId)}/download`, 'Download everything (zip)'));
}
