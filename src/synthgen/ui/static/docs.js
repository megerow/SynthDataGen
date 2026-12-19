// Documentation: a data dictionary, a data model document, a draft ontology and a pack for an LLM,
// all made from the project's table and column names, keys, settings and the descriptions written
// here. No data is used. Descriptions are saved to your own draft, like any other setting.
import { api, busy, clear, errorBox, h, intro, notice, tip, url } from './util.js';
import { saveFile, sizedSvg } from './erd.js';
import { assistantAllows, suggestDescriptions, suggestLabels } from './assist.js';
import { queriesPanel } from './queries.js';

const memory = {};              // per project and config: the last choices
const TEXT_MAX = 2000;          // the limits the settings schema enforces
const LABEL_MAX = 120;
const STARTUP_MS = 15000;       // how long to wait for the diagram drawer
const DOWNLOADS = [
  ['Data model document', [
    ['md', 'Markdown', 'The tables, columns, links and the diagram as Mermaid text'],
    ['html-diagram', 'Web page', 'One file with the drawn diagram, to open or share'],
    ['pdf', 'PDF', 'Opens the page in a new tab; choose “Save as PDF” in the print window'],
  ]],
  ['Data dictionary', [
    ['csv', 'CSV', 'One row per column'],
    ['xlsx', 'Excel', 'Columns, Tables and Links sheets'],
  ]],
  ['Draft ontology', [['ttl', 'Turtle (OWL)', 'A starting point for a modelling tool. Every inferred item is marked as a draft']]],
  ['For an LLM (text to SQL)', [
    ['llm-md', 'Prompt text', 'Table definitions, join paths and a glossary to paste into a prompt'],
    ['llm-json', 'JSON', 'The same facts as data, with a published JSON Schema'],
  ]],
];

// Draw the diagram in a hidden copy of the sandboxed viewer and hand back its SVG.
function renderDiagram(text) {
  return new Promise((resolve, reject) => {
    const id = Date.now();
    const frame = h('iframe', { src: url('/erd-view'), sandbox: 'allow-scripts', class: 'docs-offscreen',
      title: 'Diagram drawer', 'aria-hidden': 'true', tabindex: '-1' });
    const timer = setTimeout(() => finish(new Error('The diagram viewer did not start.')), STARTUP_MS);
    function finish(err, result) {
      clearTimeout(timer);
      window.removeEventListener('message', onMessage);
      frame.remove();
      if (err) reject(err); else resolve(result);
    }
    function onMessage(event) {
      if (event.source !== frame.contentWindow || !event.data) return;
      const data = event.data;
      if (data.type === 'erd-ready') {
        frame.contentWindow.postMessage({ type: 'erd-render', id, text, scale: 1 }, '*');
      } else if (data.type === 'erd-rendered' && data.id === id) {
        finish(null, { svg: data.svg, width: data.width, height: data.height });
      } else if (data.type === 'erd-error' && data.id === id) {
        finish(new Error(`The diagram could not be drawn: ${data.message}`));
      }
    }
    window.addEventListener('message', onMessage);
    document.body.append(frame);
  });
}

export async function docsTab(root, ctx) {
  const enc = encodeURIComponent;
  const key = `${ctx.name}/${ctx.config}`;
  const state = memory[key] || (memory[key] = { schema: '', around: '', depth: '1', generation: false });
  const errors = h('div', { 'aria-live': 'polite' });
  const status = h('p', { class: 'muted', 'aria-live': 'polite' });
  const grid = h('div', {});
  const downloads = h('div', {});
  const SUGGEST_MAX = 5;          // tables per request: a proposal holds at most ten changes
  const suggestBtn = h('button', { class: 'button secondary', hidden: true,
    title: 'Ask the assistant for a label and a short definition for up to five tables that lack one. It is sent table and '
      + 'column names and the descriptions written here, never data. You decide whether to apply each suggestion.',
    onclick: () => {
      const wanted = data.dictionary.tables.filter((t) => !t.label || !t.description).slice(0, SUGGEST_MAX).map((t) => t.name);
      if (!wanted.length) { clear(errors, notice('info', 'Every table in view already has a label and a description.')); return; }
      clear(errors);
      suggestLabels(wanted);
    } }, 'Suggest names and definitions (AI)');
  let aiAllowed = false;
  assistantAllows('ontology_labels').then((ok) => {
    suggestBtn.hidden = !ok;
    aiAllowed = ok;
    document.querySelectorAll('.docs-suggest-cols').forEach((b) => { b.hidden = !ok; });
  });
  const COLUMNS_PER_ASK = 10;   // a proposal holds at most ten changes
  const ontology = h('pre', { class: 'erd-text', tabindex: '0' });
  let data = null;

  const scopeQuery = () => {
    const query = new URLSearchParams({ config: ctx.config });
    if (state.schema) query.set('schema', state.schema);
    if (state.around) { query.set('around', state.around); query.set('depth', state.depth); }
    return query;
  };
  // The LLM pack's files (and the export for MCP) can also say how each column is generated.
  const packQuery = () => {
    const query = scopeQuery();
    if (state.generation) query.set('generation', 'true');
    return query;
  };
  const generationBox = h('input', { type: 'checkbox', id: 'docs-generation', class: 'form-check-input',
    onchange: () => { state.generation = generationBox.checked; renderDownloads(); } });
  const base = `/api/projects/${enc(ctx.name)}/docs`;

  const schemaPick = h('select', { 'aria-label': 'Schema', onchange: () => { state.schema = schemaPick.value; load(); } });
  const aroundPick = h('select', { 'aria-label': 'Show one table and its neighbours', onchange: () => { state.around = aroundPick.value; load(); } });
  const depthPick = h('select', { 'aria-label': 'How many links away', onchange: () => { state.depth = depthPick.value; load(); } },
    ['1', '2', '3'].map((d) => h('option', { value: d }, `${d} link${d === '1' ? '' : 's'} away`)));
  function fillPicker(select, values, current, firstLabel) {
    select.replaceChildren(h('option', { value: '' }, firstLabel), ...values.map((v) => h('option', { value: v }, v)));
    select.value = values.includes(current) ? current : '';
  }

  async function guard(action) {
    clear(errors);
    try { await action(); } catch (err) { clear(errors, errorBox(err)); }
  }

  // --- saving descriptions to the user's own draft --------------------

  // The ops that make the draft hold `value` at `path`: set it, or remove it when emptied.
  function opFor(path, value, hadValue) {
    if (value) return [{ op: 'set', path, value }];
    return hadValue ? [{ op: 'delete', path }] : [];
  }
  async function send(ops) {
    if (!ops.length) return;
    await api(`/api/projects/${enc(ctx.name)}/config/${enc(ctx.config)}/edit`, { method: 'POST', json: { ops } });
    ctx.refreshDraftFlag(true);
  }
  function bumpCoverage(kind, was, now) {
    if (was === now) return;
    data.coverage[`${kind}_described`] += now ? 1 : -1;
    refreshCoverage();
  }
  function counter(box, max) {
    const note = h('span', { class: 'muted docs-count', 'aria-hidden': 'true' });
    const show = () => { note.textContent = `${box.value.length} / ${max}`; };
    box.addEventListener('input', show);
    show();
    return { note, show };
  }
  const firstLine = (text) => (text || '').split('\n')[0];

  // A table's own label and description, saved when the box loses focus after a change.
  function tableField(box, table, field, onSaved) {
    box.addEventListener('change', async () => {
      clear(errors);
      const value = box.value.trim();
      const had = !!table[field];
      try {
        await send(opFor(['tables', table.name, field], value, had));
        box.classList.remove('is-invalid');
        table[field] = value;
        if (field === 'description') bumpCoverage('tables', had, !!value);
        onSaved();
      } catch (err) {
        box.classList.add('is-invalid');
        clear(errors, errorBox(err));
      }
    });
    return box;
  }

  // --- the column dialog --------------------
  const dialogError = h('div', { 'aria-live': 'polite', class: 'docs-dialog-error' });
  const dialogFacts = h('dl', { class: 'docs-facts' });
  const labelBox = h('input', { type: 'text', maxlength: String(LABEL_MAX), id: 'docs-col-label' });
  const descBox = h('textarea', { rows: '8', maxlength: String(TEXT_MAX), id: 'docs-col-desc',
    placeholder: 'Describe in fictional words…' });
  const descCount = counter(descBox, TEXT_MAX);
  const dialogTitle = h('h2', { id: 'docs-col-title', class: 'h5' });
  const prevBtn = h('button', { type: 'button', class: 'button secondary', onclick: () => step(-1) }, 'Previous');
  const nextBtn = h('button', { type: 'button', class: 'button secondary', onclick: () => step(1) }, 'Next');
  const saveBtn = h('button', { type: 'button', class: 'button', onclick: () => saveAndClose() }, 'Save');
  const cancelBtn = h('button', { type: 'button', class: 'button secondary', onclick: () => dialog.close() }, 'Cancel');
  const dialog = h('dialog', { class: 'docs-dialog', 'aria-labelledby': 'docs-col-title' },
    dialogTitle, dialogFacts, dialogError,
    h('div', { class: 'docs-field' }, h('label', { for: 'docs-col-label' }, 'Label'), labelBox),
    h('div', { class: 'docs-field' }, h('label', { for: 'docs-col-desc' }, 'Description'), descBox, descCount.note),
    h('div', { class: 'docs-dialog-actions' }, prevBtn, nextBtn, h('span', { class: 'docs-spacer' }), cancelBtn, saveBtn));
  // { table, index, buttons, refreshers } of the column being edited: the Edit buttons and preview
  // updaters of the whole table, so Previous and Next can move along it.
  let current = null;
  dialog.addEventListener('close', () => {
    const open = current;
    current = null;
    if (open) open.buttons[open.index].focus();
  });

  function fact(term, value) {
    return [h('dt', {}, term), h('dd', {}, value)];
  }
  function showColumn(entry) {
    const { table, index } = entry;
    const col = table.columns[index];
    current = entry;
    dialogTitle.textContent = `${table.name}.${col.name}`;
    clear(dialogFacts,
      ...fact('Type', col.data_type + (col.nullable ? '' : ' not null') + (col.primary_key ? ', key' : '')),
      ...fact('Links to', col.links_to.length ? `${col.links_to.join(', ')}${col.link_declared ? ' (declared)' : ''}` : 'none'),
      ...fact('How it is generated', generatorText(col)));
    labelBox.value = col.label || '';
    descBox.value = col.description || '';
    descCount.show();
    clear(dialogError);
    prevBtn.disabled = index === 0;
    nextBtn.disabled = index === table.columns.length - 1;
  }
  const changed = (col) => labelBox.value.trim() !== (col.label || '') || descBox.value.trim() !== (col.description || '');

  // Save the open column in one request. False when nothing was saved because of an error.
  async function commit() {
    const { table, index, refreshers } = current;
    const col = table.columns[index];
    if (!changed(col)) return true;
    const label = labelBox.value.trim();
    const description = descBox.value.trim();
    const base = ['tables', table.name, 'column_docs', col.name];
    const ops = [...opFor([...base, 'label'], label, !!col.label),
      ...opFor([...base, 'description'], description, !!col.description)];
    try {
      await send(ops);
    } catch (err) {
      clear(dialogError, errorBox(err));
      return false;
    }
    bumpCoverage('columns', !!col.description, !!description);
    col.label = label;
    col.description = description;
    refreshers[index]();
    return true;
  }
  async function saveAndClose() { if (await commit()) dialog.close(); }
  async function step(by) {
    if (!(await commit())) return;
    showColumn({ ...current, index: current.index + by });
    descBox.focus();
  }
  function openColumn(entry) {
    showColumn(entry);
    dialog.showModal();
    descBox.focus();
  }
  function generatorText(col) {
    if (!col.generator) return 'default';
    const settings = Object.entries(col.settings).map(([k, v]) => `${k}: ${v}`).join(', ');
    return settings ? `${col.generator} (${settings})` : col.generator;
  }

  function tableBlock(table) {
    const rows = h('tbody', {});
    const detail = h('details', { class: 'docs-table' });
    const summaryNote = h('span', { class: 'muted' });
    const showSummary = () => { summaryNote.textContent = table.description ? ` — ${firstLine(table.description)}` : ''; };
    showSummary();
    const buttons = [];
    const refreshers = [];
    const fill = () => {
      if (rows.childElementCount) return;
      table.columns.forEach((col, index) => {
        const preview = h('span', { class: 'docs-preview' });
        const showPreview = () => {
          preview.textContent = firstLine(col.description) || 'Add a description';
          preview.classList.toggle('muted', !col.description);
        };
        showPreview();
        const labelCell = h('td', {});
        refreshers[index] = () => { showPreview(); labelCell.textContent = col.label || ''; };
        labelCell.textContent = col.label || '';
        const edit = h('button', { type: 'button', class: 'button secondary docs-edit',
          'aria-label': `Edit ${table.name}.${col.name}` }, 'Edit');
        buttons[index] = edit;
        edit.addEventListener('click', (event) => { event.stopPropagation(); openColumn({ table, index, buttons, refreshers }); });
        const row = h('tr', { class: 'docs-row' },
          h('th', { scope: 'row' }, col.name, col.primary_key ? h('span', { class: 'muted' }, ' (key)') : null),
          h('td', {}, col.data_type + (col.nullable ? '' : ' not null')),
          h('td', {}, col.links_to.length ? `→ ${col.links_to.join(', ')}${col.link_declared ? ' (declared)' : ''}` : ''),
          h('td', {}, col.generator ? generatorText(col) : h('span', { class: 'muted' }, 'default')),
          labelCell, h('td', { class: 'docs-desc-cell' }, preview), h('td', {}, edit));
        row.addEventListener('click', () => edit.click());
        rows.append(row);
      });
    };
    detail.addEventListener('toggle', () => { if (detail.open) fill(); });
    const labelBoxT = tableField(h('input', { type: 'text', maxlength: String(LABEL_MAX),
      'aria-label': `Label of ${table.name}` }), table, 'label', () => {});
    labelBoxT.value = table.label || '';
    const descBoxT = h('textarea', { rows: '4', maxlength: String(TEXT_MAX), 'aria-label': `Description of ${table.name}`,
      placeholder: 'Describe in fictional words…' });
    descBoxT.value = table.description || '';
    tableField(descBoxT, table, 'description', showSummary);
    const tableCount = counter(descBoxT, TEXT_MAX);
    detail.append(h('summary', {}, h('strong', {}, table.name), ` ${table.columns.length} columns`,
      reviewBadge(table), summaryNote),
      h('div', { class: 'docs-table-desc' },
        reviewControl(table),
        h('div', { class: 'docs-field' }, h('label', {}, 'Table label ', labelBoxT)),
        h('div', { class: 'docs-field' }, h('label', {}, 'Table description ', descBoxT), tableCount.note)),
      h('table', { class: 'table table-sm docs-grid' },
        h('thead', {}, h('tr', {}, ['Column', 'Type', 'Links to', 'How it is generated', 'Label', 'Description', ''].map((t) => h('th', { scope: 'col' }, t)))),
        rows));
    return detail;
  }

  // --- review marks --------------------
  // A table marked reviewed is shown to an LLM and in the ontology as checked by a person. The mark
  // is saved to your draft and counts only once it is adopted into the shared settings.
  const isMarked = (table) => data.marked_reviewed.includes(table.name);
  function reviewBadge(table) {
    if (table.reviewed) return h('span', { class: 'badge text-bg-success ms-2' }, 'reviewed');
    if (isMarked(table)) return h('span', { class: 'badge text-bg-secondary ms-2' }, 'marked reviewed, not yet adopted');
    return null;
  }
  function reviewControl(table) {
    const marked = isMarked(table);
    const button = h('button', { type: 'button', class: 'button secondary btn-sm',
      title: marked ? 'Take the reviewed mark off this table, in your draft.'
        : 'Say a person has checked this table’s label, description and columns. The mark is saved to your draft '
          + 'and counts once it is adopted.' }, marked ? 'Clear the reviewed mark' : 'Mark reviewed');
    button.addEventListener('click', () => guard(async () => {
      await busy(button, errors, async () => {
        await send(marked ? [{ op: 'delete', path: ['tables', table.name, 'reviewed'] }]
          : [{ op: 'set', path: ['tables', table.name, 'reviewed'], value: true }]);
        await load();
      });
    }));
    const suggest = h('button', { type: 'button', class: 'button secondary btn-sm docs-suggest-cols', hidden: !aiAllowed,
      title: 'Ask the assistant for short descriptions of up to ten columns of this table that have none. It is sent '
        + 'table and column names and the descriptions written here, never data, allowed values or example queries. '
        + 'You decide whether to apply each suggestion.' }, 'Suggest column descriptions (AI)');
    suggest.addEventListener('click', () => {
      const blank = table.columns.filter((c) => !c.description).slice(0, COLUMNS_PER_ASK).map((c) => c.name);
      if (!blank.length) { clear(errors, notice('info', `Every column of ${table.name} already has a description.`)); return; }
      clear(errors);
      suggestDescriptions(table.name, blank);
    });
    return h('p', { class: 'inline' }, button, suggest,
      h('span', { class: 'muted' }, table.reviewed ? ' Reviewed, in the adopted settings.'
        : marked ? ' Marked in your draft; it counts once the draft is adopted.' : ' Not reviewed: shown as a draft.'));
  }

  function refreshCoverage() {
    const c = data.coverage;
    const reviewed = data.dictionary.tables.filter((t) => t.reviewed).length;
    status.textContent = `${c.tables} table${c.tables === 1 ? '' : 's'}: ${c.tables_described} described, `
      + `${reviewed} reviewed. ${c.columns} columns: ${c.columns_described} described `
      + `(${c.columns ? Math.round((100 * c.columns_described) / c.columns) : 100}%). `
      + `${data.examples} example quer${data.examples === 1 ? 'y' : 'ies'} in view. The LLM prompt text is about `
      + `${data.pack_size.tokens.toLocaleString()} tokens.`;
  }

  // --- downloads --------------------
  async function pageHtml(print) {
    let svg = null;
    let skipped = '';
    if (data.erd && !data.erd_truncated) {
      try {
        const drawn = await renderDiagram(data.erd);
        svg = sizedSvg(drawn.svg, drawn.width, drawn.height);
      } catch (err) { skipped = `${err.message} The page was made without the diagram.`; }
    } else {
      skipped = 'There are too many tables to draw: the page was made without the diagram. Pick one schema, or one table and its neighbours.';
    }
    const body = { config: ctx.config, schema_name: state.schema || null, around: state.around || null,
      depth: Number(state.depth), svg };
    if (print) body.css_href = new URL(url('/static/docs-print.css'), location.href).href;
    const text = await api(`${base}/html`, { method: 'POST', json: body });
    if (skipped) clear(errors, notice('warn', skipped));
    return text;
  }

  function downloadButton([id, label, help]) {
    if (id === 'html-diagram') {
      return h('button', { class: 'button secondary', title: help, onclick: (e) => guard(async () => {
        e.currentTarget.disabled = true;
        try { saveFile(new Blob([await pageHtml(false)], { type: 'text/html' }), `${ctx.name}-data-model.html`); }
        finally { e.currentTarget.disabled = false; }
      }) }, label);
    }
    if (id === 'pdf') {
      return h('button', { class: 'button secondary', title: help, onclick: (e) => guard(async () => {
        const button = e.currentTarget;
        const win = window.open('', '_blank');           // opened now, while the click still counts
        if (!win) throw new Error('The browser blocked the new tab. Allow pop-ups for this page and try again.');
        button.disabled = true;
        try {
          const blob = new Blob([await pageHtml(true)], { type: 'text/html' });
          win.location = URL.createObjectURL(blob);
          setTimeout(() => win.print(), 1200);
          clear(errors, notice('info', 'If the print window does not open, press Ctrl+P in the new tab, then choose “Save as PDF”.'));
        } catch (err) { win.close(); throw err; } finally { button.disabled = false; }
      }) }, label);
    }
    const query = id.startsWith('llm-') ? packQuery() : scopeQuery();
    query.set('format', id);
    return h('a', { class: 'button secondary', title: help, href: url(`${base}/download?${query}`), download: '' }, label);
  }

  // Every file above, the example queries in view, the JSON Schemas and a manifest with each file's
  // hash, as one <source ID>.sdgdocs.zip that an MCP server can load. Fetched first, so a refusal is
  // shown here instead of being saved as a file.
  function mcpButton() {
    const button = h('button', { class: 'button',
      title: 'One .sdgdocs.zip with every document, the example queries in view and a manifest, for an MCP server or '
        + 'another tool. The same file as `synthgen docs --zip`.' }, 'Download for MCP');
    button.addEventListener('click', () => guard(async () => {
      await busy(button, errors, async () => {
        let response;
        try { response = await fetch(url(`${base}/archive?${packQuery()}`)); } catch (err) {
          throw new Error('Cannot reach the tool. Is it still running in your terminal?');
        }
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          throw new Error(body.error || `Something went wrong (${response.status}).`);
        }
        const name = /filename="([^"]+)"/.exec(response.headers.get('content-disposition') || '');
        saveFile(await response.blob(), name ? name[1] : `${data.source_id}.sdgdocs.zip`);
        clear(errors, notice('info', `Saved ${name ? name[1] : 'the export'}. Its manifest.json lists every file with its `
          + `hash. Source ID: ${data.source_id} (change it on the project’s Overview).`));
      });
    }));
    return button;
  }

  function renderDownloads() {
    generationBox.checked = state.generation;
    clear(downloads, DOWNLOADS.map(([group, items]) => h('div', { class: 'docs-group' },
      h('strong', {}, group), ' ', h('span', { class: 'inline' }, items.map(downloadButton)))),
    h('div', { class: 'docs-group form-check' }, generationBox,
      h('label', { for: 'docs-generation', class: 'form-check-label' },
        ' In the LLM pack, also say how each column is generated (useful only for this synthetic data)')),
    h('div', { class: 'docs-group' }, h('strong', {}, 'For an MCP server'), ' ', mcpButton()));
  }

  async function load() {
    clear(errors);
    let result;
    try {
      result = await api(`${base}?${scopeQuery()}`);
    } catch (err) {
      clear(errors, errorBox(err));
      return;
    }
    data = result;
    fillPicker(schemaPick, result.schemas, state.schema, 'All schemas');
    fillPicker(aroundPick, result.all_tables, state.around, 'No table chosen (every table)');
    depthPick.value = state.depth;
    depthPick.disabled = !state.around;
    refreshCoverage();
    renderDownloads();
    clear(grid, result.dictionary.tables.map(tableBlock));
    ontology.textContent = result.ontology;
  }

  clear(root,
    intro(h('strong', {}, 'Documents for this project. '),
      'A data dictionary, a data model document (tables, links and the diagram), a draft ontology, and a text pack that helps an LLM write SQL. ',
      'Only table and column names, types, keys, generator names and the descriptions you write here are used, never data. ',
      'Your descriptions are saved to your own draft, like other settings.'),
    h('div', { class: 'panel' },
      h('div', { class: 'inline' }, schemaPick, aroundPick, depthPick, tip('docs')),
      status, errors, downloads, h('div', { class: 'docs-group' }, suggestBtn),
      h('p', { class: 'muted' }, 'The ontology is a draft made by fixed rules from the schema: check every class and property. ',
        'The “one” and “many” ends come from the schema, not from data.')),
    notice('warn', h('strong', {}, 'Use fictional wording only. '),
      'Never type real client, matter or personnel details into a description. Text that looks like a real identifier is refused.'),
    h('div', { class: 'panel' }, h('h3', {}, 'Data dictionary'), grid, dialog),
    queriesPanel(ctx, () => load()),
    h('div', { class: 'panel' }, h('details', {}, h('summary', {}, 'Draft ontology (Turtle)'), ontology)));
  await load();
}
