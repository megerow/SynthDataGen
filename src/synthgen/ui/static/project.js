// A project's page: one config at a time, with a tab for each job.
import { assistantButton } from './assist.js';
import { suggestionsPanel } from './hints.js';
import { api, busy, bytes, clear, download, errorBox, flash, h, intro, notice, tabs, tip } from './util.js';
import { reportView } from './report.js';
import { settingsTab } from './settings.js';
import { rulesTab } from './rules.js';
import { erdTab } from './erd.js';
import { docsTab } from './docs.js';
import { previewTab } from './preview.js';
import { runTab } from './run.js';
import { historyTab } from './history.js';
import { draftsTab } from './drafts.js';
import { poolsTab } from './pools.js';
import { samplesTab } from './samples.js';
import { listsTab } from './lists.js';

const TABS = [
  ['overview', 'Overview', 'What was read from your schema, and what to do next'],
  ['settings', 'Settings', 'Row counts, how each column is filled, distributions and presets'],
  ['erd', 'Diagram', 'The tables and the links between them, as a diagram you can copy or save'],
  ['docs', 'Documentation', 'A data dictionary, data model document, draft ontology and an LLM schema pack, with descriptions you write'],
  ['rules', 'Rules', 'Conditions every row must satisfy, with a test'],
  ['pools', 'Text pools', 'Build, read and approve AI-written text for long text columns'],
  ['samples', 'Samples', 'Fictional files for binary columns: this project’s own files, and tags'],
  ['lists', 'Lists', 'Your own lists of values, such as job titles, for choice columns'],
  ['preview', 'Preview', 'Make a small sample, check it, browse it, download it as Excel'],
  ['run', 'Run', 'Create the full data set as Excel/CSV files, or load a database'],
  ['history', 'History', 'Your past runs, with their output and files'],
  ['drafts', 'My changes', 'Your private draft: review it, discard it, or send it for review'],
];
const memory = {}; // per project: chosen config, shared preview id

// The description is a shared note about the project (not part of any config), edited in place.
function descriptionLine(name, text, onSaved) {
  const box = h('div', { class: 'description' });
  const errors = h('div', { 'aria-live': 'polite' });
  const show = () => clear(box,
    h('p', { class: 'muted mb-1' }, text || 'No description yet. ',
      h('button', { class: 'button secondary btn-sm ms-2', title: 'Change the description shown under the project name.',
        onclick: edit }, text ? 'Edit description' : 'Add a description')), errors);
  function edit() {
    const area = h('textarea', { rows: 2, maxlength: 500, 'aria-label': 'Project description' });
    area.value = text || '';
    const save = h('button', { class: 'button' }, 'Save');
    save.addEventListener('click', async () => {
      const done = await busy(save, errors, () => api(`/api/projects/${encodeURIComponent(name)}/description`,
        { method: 'PUT', json: { description: area.value } }));
      if (done) onSaved(done.description || '');
    });
    clear(box, area, h('small', { class: 'muted d-block' },
      'Shared with everyone who opens this project (up to 500 characters).'),
    h('div', { class: 'inline mt-1' }, save, h('button', { class: 'button secondary', onclick: show }, 'Cancel')), errors);
    area.focus();
  }
  show();
  return box;
}

// The source ID: how documentation exports (the .sdgdocs.zip for MCP) name this project. A tool
// that loaded an export keeps its items under this ID, so changing it later makes a new source.
function sourceIdPanel(name, project) {
  const box = h('div', { class: 'panel' });
  const errors = h('div', { 'aria-live': 'polite' });
  const input = h('input', { type: 'text', id: 'source-id', maxlength: 63, autocomplete: 'off',
    pattern: '[a-z][a-z0-9-]{2,62}', value: project.source_id || '' });
  const save = h('button', { class: 'button secondary' }, 'Save source ID');
  const last = project.last_docs_export;
  save.addEventListener('click', async () => {
    const wanted = input.value.trim();
    if (wanted === project.source_id) { clear(errors, notice('info', 'That is already the source ID.')); return; }
    if (last && last.source_id && last.source_id !== wanted
        && !confirm(`A documentation export was already downloaded as ${last.source_id}. A tool that loaded it `
          + 'will see the new ID as a different source. Change it anyway?')) return;
    const done = await busy(save, errors, () => api(`/api/projects/${encodeURIComponent(name)}/source-id`,
      { method: 'PUT', json: { source_id: wanted } }));
    if (!done) return;
    project.source_id = done.source_id;
    project.source_id_set = done.source_id_set;
    clear(errors, notice(done.warning ? 'warn' : 'info', done.warning || `Saved. Exports are now named ${done.source_id}.sdgdocs.zip.`));
  });
  box.append(h('h3', {}, 'Source ID for documentation exports'),
    h('p', { class: 'muted' }, 'An MCP server or other tool that loads this project’s documentation export keeps it under this ID. ',
      'Use 3 to 63 lower-case letters, digits and “-”, starting with a letter. ',
      project.source_id_set ? '' : 'This one is made from the project name until you save one. ',
      'Change it only before the first export: a tool sees a new ID as a new source.'),
    h('div', { class: 'inline' }, h('label', { for: 'source-id' }, 'Source ID '), input, save),
    last && last.source_id ? h('p', { class: 'muted small' }, `Last downloaded for MCP as ${last.source_id} (${last.utc}).`) : null,
    errors);
  return box;
}

// Export: one zip with the project's definition (never drafts, runs or denylist files).
function exportPanel(name) {
  const enc = encodeURIComponent;
  const box = h('div', {});
  const errors = h('div', { 'aria-live': 'polite' });
  const open = h('button', { class: 'button secondary',
    title: 'See what the file would hold, then download it' }, 'Export this project...');
  open.addEventListener('click', async () => {
    const info = await busy(open, errors, () => api(`/api/projects/${enc(name)}/export-summary`));
    if (!info) return;
    clear(box,
      notice('warn', h('strong', {}, 'Check before you share it. '), info.reminder),
      h('p', {}, `The file holds ${info.files.length} files (${bytes(info.bytes)}): the schema, the shared settings, `,
        'this project’s own sample files and its approved text pools. It never holds drafts, run output or denylist files.'),
      info.pools.length ? h('p', {}, `Approved pools included: ${info.pools.join(', ')}. They must be approved again where the file is imported.`) : null,
      info.pools_left_out.length ? notice('info', `Left out: ${info.pools_left_out.join(', ')}.`) : null,
      info.notes.map((n) => notice('info', n)),
      h('details', {}, h('summary', {}, 'Files in the export'),
        h('ul', { class: 'muted' }, info.files.map((f) => h('li', {}, `${f.path} (${bytes(f.bytes)})`)))),
      download(`/api/projects/${enc(name)}/export`, 'Download the project file'));
  });
  return h('div', { class: 'panel' }, h('h2', {}, 'Export this project'),
    h('p', { class: 'muted' }, 'Make one file with this project’s definition, to back it up, move it to another workspace, ',
      'or give it to a colleague (who imports it from the Projects page).'),
    open, box, errors);
}

// Deleting moves the project to a .trash folder (nothing is erased) and needs the name typed in.
function deletePanel(name) {
  const enc = encodeURIComponent;
  const box = h('div', {});
  const errors = h('div', { 'aria-live': 'polite' });
  const open = h('button', { class: 'button danger',
    title: 'Move this project to the trash. You will be asked to confirm.' }, 'Delete this project...');

  open.addEventListener('click', async () => {
    const info = await busy(open, errors, () => api(`/api/projects/${enc(name)}/footprint`));
    if (!info) return;
    const who = Object.entries(info.users).map(([user, c]) =>
      `${user}: ${c.drafts} draft${c.drafts === 1 ? '' : 's'}, ${c.runs} run${c.runs === 1 ? '' : 's'}`);
    const typed = h('input', { type: 'text', placeholder: name, autocomplete: 'off',
      'aria-label': 'Type the project name to confirm' });
    const confirmBtn = h('button', { class: 'button danger', disabled: true }, 'Delete project');
    typed.addEventListener('input', () => { confirmBtn.disabled = typed.value !== name; });
    confirmBtn.addEventListener('click', async () => {
      const done = await busy(confirmBtn, errors, () => api(`/api/projects/${enc(name)}`,
        { method: 'DELETE', json: { confirm: typed.value } }));
      if (!done) return;
      delete memory[name];
      flash.message = `Project ${name} was deleted. It was moved to the .trash folder in your workspace, `
        + 'so the owner can restore it.';
      location.hash = '#/';
    });
    clear(box,
      notice('warn', h('strong', {}, 'This removes the project from the app, '),
        'with its settings, rules, drafts and run files. It is moved to a .trash folder, not erased, so ',
        'the owner can restore it.'),
      info.others.length ? notice('error', h('strong', {}, 'Other people\u2019s work is in this project: '),
        info.others.join(', '), '. Their drafts and runs go with it.') : null,
      who.length ? h('ul', { class: 'muted' }, who.map((line) => h('li', {}, line))) : null,
      h('label', { class: 'field' }, h('span', { class: 'label' }, `Type ${name} to confirm`), typed),
      h('div', { class: 'inline' }, confirmBtn,
        h('button', { class: 'button secondary', onclick: () => clear(box) }, 'Cancel')));
  });

  return h('div', { class: 'panel danger-zone' }, h('h2', {}, 'Delete this project'),
    h('p', { class: 'muted' }, 'No longer needed? Deleting moves the project out of the app. You can only do this ',
      'when no run is in progress, and you will see what else is affected before you confirm.'),
    open, box, errors);
}

export async function projectScreen(root, name, tab, sub) {
  const project = await api(`/api/projects/${encodeURIComponent(name)}`);
  const mem = memory[name] || (memory[name] = { config: null, shared: {} });
  if (!project.configs.some((c) => c.name === mem.config)) mem.config = (project.configs[0] || {}).name;
  const configInfo = project.configs.find((c) => c.name === mem.config);
  const content = h('div', {});
  const draftFlag = h('span', { class: 'badge rounded-pill text-bg-warning' }, 'draft');
  draftFlag.hidden = !(configInfo && configInfo.has_draft);

  const ctx = {
    name, config: mem.config, sub, presets: configInfo ? configInfo.presets : [],
    shared: mem.shared,
    refreshDraftFlag: (has) => { draftFlag.hidden = !has; mem.shared.previewId = null; },
    // after a Settings edit: the presets in the Preview and Run lists follow the draft
    setPresets: (presets) => {
      const shared = new Set((configInfo ? configInfo.presets : []).filter((p) => !p.draft_only).map((p) => p.name));
      ctx.presets = Object.entries(presets || {}).map(([pname, v]) => ({ name: pname, draft_only: !shared.has(pname),
        description: (v && v.description) || '' }));
    },
    // the chosen preset is remembered per project across tabs
    get preset() { return mem.preset || null; },
    set preset(value) { mem.preset = value; },
  };

  ctx.tab = tab;
  ctx.reload = () => projectScreen(root, name, tab, sub);
  const ask = await assistantButton(ctx);

  const picker = project.configs.length > 1
    ? h('select', { 'aria-label': 'Configuration', onchange: () => { mem.config = picker.value; mem.shared.previewId = null; projectScreen(root, name, tab); } },
      project.configs.map((c) => h('option', { value: c.name, selected: c.name === mem.config }, c.name)))
    : null;

  clear(root,
    h('div', { class: 'crumbs' }, h('a', { href: '#/' }, 'Projects'), ' / ', h('strong', {}, name), ' ', draftFlag, tip('project'), ask),
    descriptionLine(name, project.description, () => projectScreen(root, name, tab)),
    picker ? h('p', {}, 'Configuration: ', picker) : null,
    tabs(TABS, tab, (id) => { location.hash = `#/p/${encodeURIComponent(name)}/${id}`; }),
    content);

  if (!configInfo) { content.append(errorBox(new Error('This project has no configuration file.'))); return; }
  try {
    const screens = { settings: settingsTab, erd: erdTab, docs: docsTab, rules: rulesTab, pools: poolsTab, samples: samplesTab, lists: listsTab, preview: previewTab,
      run: runTab, history: historyTab, drafts: draftsTab };
    if (tab === 'overview' || !screens[tab]) {
      const report = await api(`/api/projects/${encodeURIComponent(name)}/report`);
      const go = (id, label) => h('a', { href: `#/p/${encodeURIComponent(name)}/${id}` }, label);
      clear(content,
        intro(h('strong', {}, 'Where to start. '), 'This page shows what was read from your schema. The usual path is:',
          h('ol', {},
            h('li', {}, go('settings', 'Settings'), ': check how each column is filled and set the row counts.'),
            h('li', {}, go('rules', 'Rules'), ': say what must always be true (optional).'),
            h('li', {}, go('preview', 'Preview'), ': look at a small sample, check it, and download it as Excel.'),
            h('li', {}, go('run', 'Run'), ': create the full set as Excel or CSV files, or load a database.'))),
        await suggestionsPanel(name, mem.config, !!mem.shared.previewId),
        reportView(report), sourceIdPanel(name, project), exportPanel(name), deletePanel(name));
    } else {
      await screens[tab](content, ctx);
    }
  } catch (err) {
    clear(content, errorBox(err));
  }
}
