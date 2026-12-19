// Settings: forms for the parts of a config an analyst may change. Every change is sent as a small
// edit and saved as the user's own draft; the DDL, packs, and safety settings are never offered.
import { api, clear, field, h, intro, notice, tabs, tip } from './util.js';
import { genHelp, inlineCode } from './generators.js';
import { schemaPanel } from './schemabuilder.js';

const UNSET = Symbol('unset');
const SECTIONS = [
  ['general', 'General', 'The seed and the awkward-values (edge case) settings'],
  ['schema', 'Schema', 'Add tables and columns that the imported SQL does not have'],
  ['tables', 'Tables', 'Tables and columns to leave out of the project'],
  ['volumes', 'Row counts', 'How many rows to create in each table'],
  ['columns', 'Columns', 'How each column is filled'],
  ['distributions', 'Distributions', 'The shapes of numbers, such as hours per entry'],
  ['presets', 'Presets', 'Named shortcuts such as a small demo set'],
  ['relationships', 'Relationships', 'Links between tables that the database does not state'],
  ['loading', 'Loading', 'Tables a database load leaves out'],
];
const DIST_FIELDS = { lognormal: ['median', 'p90'], normal: ['mean', 'stddev'], uniform: ['min', 'max'] };
const section = {}; // remembered sub-tab per project
const openTables = new Set(); // tables left open in the Columns list, kept across redraws
const DIST_SHAPES = {
  lognormal: 'Most values are small with a long tail of large ones. Typical for hours and amounts.',
  normal: 'A bell curve around an average value.',
  uniform: 'Every value between the minimum and maximum is equally likely.',
};
const DIST_HELP = {
  median: 'The middle value: half of all values are below it.',
  p90: 'Nine in ten values are below this.',
  mean: 'The average.',
  stddev: 'How spread out values are around the average.',
  min: 'The smallest value.',
  max: 'The largest value.',
};
const KIND_HELP = {
  null_value: 'leaves a value empty (only where the column allows it)',
  long_string: 'fills a text column to its maximum length',
  unicode: 'accented and non-Latin characters',
  boundary_date: 'very early or very late dates',
  boundary_number: 'the smallest, largest, or zero values a column can hold',
};

export async function settingsTab(root, ctx) {
  const enc = encodeURIComponent;
  const base = `/api/projects/${enc(ctx.name)}`;
  const [payload, tables, catalogue, poolList] = await Promise.all([
    api(`${base}/config/${enc(ctx.config)}`), api(`${base}/tables?config=${enc(ctx.config)}`), api('/api/catalogue'),
    api(`${base}/pools`).catch(() => ({ pools: [] }))]);
  const sampleInfo = await api(`${base}/samples`).catch(() => ({ types: [] }));
  const listInfo = await api(`${base}/lists`).catch(() => ({ lists: [] }));
  const approvedPools = poolList.pools.filter((p) => p.valid && p.approved).map((p) => p.name);
  const model = { payload, tables, catalogue, approvedPools, sampleTypes: sampleInfo.types,
    sampleTags: sampleInfo.tags || [], projectLists: listInfo.lists.filter((l) => !l.problem).map((l) => l.file),
    project: ctx.name, config: ctx.config };
  if (ctx.sub && SECTIONS.some(([id]) => id === ctx.sub)) section[ctx.name] = ctx.sub;   // a link to one section
  const body = h('div', {});
  const status = h('div', { class: 'status', 'aria-live': 'polite' });

  async function edit(ops) {
    try {
      model.payload = await api(`${base}/config/${enc(ctx.config)}/edit`, { method: 'POST', json: { ops } });
      ctx.refreshDraftFlag(model.payload.has_draft);
      ctx.setPresets((model.payload.data || {}).presets);
      showStatus();
    } catch (err) {
      clear(status, notice('error', err.message));
    }
  }

  // Adding or removing a link also sets or clears the child columns, so the server does it all in one save.
  async function link(action, body) {
    try {
      const reply = await api(`${base}/config/${enc(ctx.config)}/links${action}`, { method: 'POST', json: body });
      model.payload = reply;
      ctx.refreshDraftFlag(reply.has_draft);
      ctx.setPresets((reply.data || {}).presets);
      model.linkNote = reply.changes ? linkNote(reply.changes) : removedNote();
      showStatus();
      draw();
    } catch (err) {
      clear(status, notice('error', err.message));
    }
  }

  function showStatus() {
    const p = model.payload;
    clear(status,
      p.has_draft ? notice('info', 'Draft saved. Only you can see it until you export it for review.') : null,
      p.errors.length ? notice('warn', 'This draft has problems: ', h('ul', {}, p.errors.map((e) => h('li', {}, e)))) : null);
  }

  const draw = () => {
    const current = section[ctx.name] || 'general';
    clear(body, tabs(SECTIONS, current, (id) => { section[ctx.name] = id; draw(); }),
      { general, schema: schemaPanel, tables: tablesPanel, volumes, columns, distributions, presets, relationships, loading }[current](model, edit, draw, link));
  };
  clear(root,
    intro(h('strong', {}, 'Settings change how data is generated. '), 'Pick a section below. Every change saves ',
      'automatically as your own ', h('strong', {}, 'draft'), tip('draft'), ' (nothing shared changes), and ',
      h('strong', {}, 'Preview'), ' shows the effect. Hover over a ',
      h('span', { class: 'tip', 'data-tip': 'Like this: it explains the word next to it.' }, '?'),
      ' for an explanation of a term.'),
    status, body);
  showStatus();
  draw();
}

// --- generic inputs ---

function paramInput(schema, value, onChange, label) {
  const type = schema.type;
  if (schema.enum) {
    const select = h('select', { 'aria-label': label, onchange: () => onChange(select.value === '' ? UNSET : select.value) },
      h('option', { value: '' }, '(not set)'),
      schema.enum.map((v) => h('option', { value: v, selected: v === value }, v)));
    return select;
  }
  if (type === 'boolean') {
    const box = h('input', { type: 'checkbox', checked: value === true, 'aria-label': label,
      onchange: () => onChange(box.checked) });
    return box;
  }
  if (type === 'integer' || type === 'number') {
    const input = h('input', { type: 'number', step: type === 'integer' ? '1' : 'any', 'aria-label': label,
      value: value === undefined ? '' : value,
      min: schema.minimum, max: schema.maximum,
      onchange: () => onChange(input.value === '' ? UNSET : Number(input.value)) });
    return input;
  }
  if (type === 'string') {
    const input = h('input', { type: 'text', 'aria-label': label, value: value === undefined ? '' : value,
      onchange: () => onChange(input.value === '' ? UNSET : input.value) });
    return input;
  }
  // lists and maps: edited as JSON, with a message if it does not parse
  const area = h('textarea', { rows: 3, 'aria-label': label, spellcheck: 'false',
    value: value === undefined ? '' : JSON.stringify(value) });
  const problem = h('span', { class: 'help error-text' });
  area.addEventListener('change', () => {
    if (area.value.trim() === '') { problem.textContent = ''; onChange(UNSET); return; }
    try {
      onChange(JSON.parse(area.value)); problem.textContent = '';
    } catch (e) {
      problem.textContent = 'Not valid. Use JSON, e.g. ["a","b"] or {"a": 0.5, "b": 0.5}.';
    }
  });
  return h('div', {}, area, problem);
}

// File types for a sample_file column: tick the ones you want (none ticked means every type).
const TEXT_TYPES = new Set(['CHAR', 'VARCHAR', 'NCHAR', 'NVARCHAR', 'TEXT', 'NTEXT']);
function typeChoice(types, value, onChange, label, help = 'None ticked means every type. See them on the Samples page.') {
  const chosen = new Set(Array.isArray(value) ? value : []);
  types = [...types, ...[...chosen].filter((t) => !types.includes(t))];   // keep a tag that is set but not in use
  const boxes = types.map((t) => {
    const box = h('input', { type: 'checkbox', checked: chosen.has(t), 'aria-label': `${label} ${t}` });
    box.addEventListener('change', () => {
      const picked = types.filter((x, i) => boxes[i].box.checked);
      onChange(picked.length ? picked : UNSET);
    });
    return { t, box };
  });
  return h('div', { class: 'checks-inline' }, boxes.map(({ t, box }) => h('label', { class: 'check' }, box, ` ${t}`)),
    h('span', { class: 'help' }, help));
}

// The file-name column to match: each row gets a file of the type its name says.
function followChoice(columns, value, onChange, label, none = '(none: pick a file at random)') {
  const select = h('select', { 'aria-label': label, onchange: () => onChange(select.value === '' ? UNSET : select.value) },
    h('option', { value: '' }, none),
    columns.map((c) => h('option', { value: c.name, selected: c.name === value }, c.name)));
  return select;
}

// An approved text pool is chosen from a list, not typed (a name that is not approved is refused).
function poolChoice(names, value, onChange, label) {
  const options = value && !names.includes(value) ? [value, ...names] : names;
  const select = h('select', { 'aria-label': label, onchange: () => onChange(select.value === '' ? UNSET : select.value) },
    h('option', { value: '' }, names.length ? '(not set)' : '(no approved pools yet)'),
    options.map((n) => h('option', { value: n, selected: n === value }, n)));
  return select;
}

// A project list for a choice column: pick one of the lists on the Lists tab.
function listChoice(files, value, onChange, label) {
  const options = value && !files.includes(value) ? [value, ...files] : files;
  const select = h('select', { 'aria-label': label, onchange: () => onChange(select.value === '' ? UNSET : select.value) },
    h('option', { value: '' }, files.length ? '(not set)' : '(no lists yet - add one on the Lists tab)'),
    options.map((n) => h('option', { value: n, selected: n === value }, n)));
  return select;
}

const opFor = (path, value) => (value === UNSET ? { op: 'delete', path } : { op: 'set', path, value });

// --- sections ---

function general({ payload, catalogue }, edit) {
  const data = payload.data || {};
  const edgeSchema = catalogue.schema.properties.edge_cases.properties;
  const kinds = edgeSchema.kinds.items.enum;
  const active = new Set((data.edge_cases || {}).kinds || []);
  return h('div', { class: 'panel' },
    h('h2', {}, 'General'),
    h('p', { class: 'muted' }, 'The seed makes a run repeatable. Edge cases add awkward values so you can test how your software copes.'),
    field('Seed', paramInput({ type: 'integer' }, data.seed, (v) => v !== UNSET && edit([opFor(['seed'], v)]), 'Seed'),
      'The same seed always gives the same data. Change it for a different, equally valid set.', 'seed'),
    field('Edge-case rate', paramInput({ type: 'number', minimum: 0, maximum: 1 }, (data.edge_cases || {}).rate,
      (v) => edit([opFor(['edge_cases', 'rate'], v)]), 'Edge-case rate'),
      'Share of values replaced with deliberately awkward ones (0 to 1). Good for testing, bad for demos.', 'edge_rate'),
    h('fieldset', {}, h('legend', {}, 'Kinds of awkward values', tip('edge_kinds')),
      kinds.map((k) => h('label', { class: 'check', title: KIND_HELP[k] || null },
        h('input', { type: 'checkbox', checked: active.has(k), onchange: (e) => {
          e.target.checked ? active.add(k) : active.delete(k);
          edit([{ op: 'set', path: ['edge_cases', 'kinds'], value: kinds.filter((x) => active.has(x)) }]);
        } }), h('span', {}, k.replaceAll('_', ' '),
          KIND_HELP[k] ? h('small', { class: 'muted d-block' }, KIND_HELP[k]) : null)))));
}

function volumes({ payload, tables }, edit) {
  const data = payload.data || {};
  const volumes = data.volumes || {};
  const rows = Object.keys(tables).map((t) => h('tr', {},
    h('th', { scope: 'row' }, t),
    h('td', {}, paramInput({ type: 'integer', minimum: 0 }, volumes[t], (v) => edit([opFor(['volumes', t], v)]), `Rows in ${t}`))));
  return h('div', { class: 'panel' },
    h('h2', {}, 'Row counts', tip('volumes')),
    h('p', { class: 'muted' }, 'How many rows to create in each table. Leave a table blank to use the default below.'),
    field('Default for tables not listed', paramInput({ type: 'integer', minimum: 0 }, data.default_volume,
      (v) => edit([opFor(['default_volume'], v)]), 'Default row count'), null, 'default_volume'),
    h('table', { class: 'table kv align-middle' }, h('tbody', {}, rows)),
    h('p', { class: 'muted' }, 'Child tables reuse parent rows, so very different counts between linked tables are fine.'));
}

function columns(model, edit, redraw) {
  const { payload, tables, catalogue, approvedPools, sampleTypes, sampleTags, projectLists, project } = model;
  const data = payload.data || {};
  const gens = catalogue.generators;
  const names = Object.keys(gens);
  const blocks = Object.entries(tables).map(([t, info]) => {
    const rows = info.columns.map((col) => {
      const path = ['tables', t, 'columns', col.name];
      const cfg = (((data.tables || {})[t] || {}).columns || {})[col.name];
      const spec = cfg && gens[cfg.generator];
      const select = h('select', { 'aria-label': `Generator for ${t}.${col.name}`, onchange: async () => {
        if (select.value === '') await edit([{ op: 'delete', path }]);
        else {
          const next = { generator: select.value };
          if (cfg && cfg.null_rate !== undefined) next.null_rate = cfg.null_rate;
          await edit([{ op: 'set', path, value: next }]);
        }
        redraw();   // the settings shown depend on the generator, so show the new ones
      } }, h('option', { value: '' }, '(automatic)'),
      names.map((n) => h('option', { value: n, selected: cfg && cfg.generator === n }, n)));
      const params = spec ? Object.entries(spec.params).map(([pname, schema]) =>
        field(`${pname}${schema.required ? ' *' : ''}`,
          cfg.generator === 'text' && pname === 'pool'
            ? poolChoice(approvedPools, cfg[pname], (v) => edit([opFor([...path, pname], v)]), `${col.name} pool`)
            : cfg.generator === 'email' && (pname === 'first_name' || pname === 'last_name')
              ? followChoice(info.columns.filter((c) => TEXT_TYPES.has(String(c.type).toUpperCase()) && c.name !== col.name),
                cfg[pname], (v) => edit([opFor([...path, pname], v)]), `${col.name} ${pname}`, '(not set)')
            : cfg.generator === 'choice' && pname === 'values_file'
              ? listChoice(projectLists, cfg[pname], (v) => edit([opFor([...path, pname], v)]), `${col.name} list`)
            : cfg.generator === 'sample_file' && pname === 'types'
              ? typeChoice(sampleTypes, cfg[pname], (v) => edit([opFor([...path, pname], v)]), col.name)
              : cfg.generator === 'sample_file' && pname === 'tags'
                ? typeChoice(sampleTags, cfg[pname], (v) => edit([opFor([...path, pname], v)]), `${col.name} tag`,
                  'Only samples with a ticked tag are used. None ticked means no tag filter. "project" means this project’s own files.')
              : cfg.generator === 'sample_file' && pname === 'follow'
                ? followChoice(info.columns.filter((c) => TEXT_TYPES.has(String(c.type).toUpperCase()) && c.name !== col.name),
                  cfg[pname], (v) => edit([opFor([...path, pname], v)]), `${col.name} follow`)
                : paramInput(schema, cfg[pname], (v) => edit([opFor([...path, pname], v)]), `${col.name} ${pname}`),
          cfg.generator === 'text' && pname === 'pool'
            ? 'An approved text pool. Build and approve pools on the Text pools tab. Use with mode: pool.'
            : schema.description)) : [];
      if (cfg && col.nullable) {
        params.push(field('null_rate', paramInput(catalogue.common_params.null_rate, cfg.null_rate,
          (v) => edit([opFor([...path, 'null_rate'], v)]), `${col.name} null rate`), 'Share of rows left empty.', 'null_rate'));
      }
      return h('tr', {},
        h('th', { scope: 'row' }, col.name, h('small', {}, ` ${col.type}${col.nullable ? ', nullable' : ''}`)),
        h('td', {}, h('div', { class: 'inline' }, select, tip(cfg ? 'generator' : 'automatic')),
          spec ? h('p', { class: 'help' }, inlineCode(spec.description)) : null, h('div', { class: 'params' }, params),
          spec ? genHelp({ name: cfg.generator, spec, key: `${t}.${col.name}`, project, problems: payload.errors,
            getCurrent: () => ((((model.payload.data || {}).tables || {})[t] || {}).columns || {})[col.name],
            onUse: async (example) => { await edit([{ op: 'set', path, value: { ...example } }]); redraw(); } }) : null));
    });
    const details = h('details', { open: openTables.has(t) || null, ontoggle: () => {
      if (details.open) openTables.add(t); else openTables.delete(t);
    } }, h('summary', {}, `${t} (${info.columns.length} columns)`),
      h('table', { class: 'table kv columns align-middle' }, h('tbody', {}, rows)));
    return details;
  });
  return h('div', { class: 'panel' }, h('h2', {}, 'How each column is filled', tip('generator')),
    h('p', { class: 'muted' }, 'Open a table to see its columns. Choose a generator (a recipe) for a column and fill in its settings. ',
      '\u201c(automatic)\u201d means the tool chooses from the column\u2019s type and name. * marks required settings. ',
      h('a', { href: '#/generators' }, 'See every generator with examples'), '.'),
    blocks);
}

function distributions({ payload }, edit) {
  const dists = (payload.data || {}).distributions || {};
  const cards = Object.entries(dists).map(([name, d]) => {
    const path = ['distributions', name];
    const type = h('select', { 'aria-label': `Type of ${name}`, onchange: () => edit([{ op: 'set', path, value: { type: type.value } }]) },
      Object.keys(DIST_FIELDS).map((k) => h('option', { value: k, selected: d.type === k }, k)));
    return h('div', { class: 'card static' }, h('strong', {}, name), field('Shape', type, DIST_SHAPES[d.type]),
      (DIST_FIELDS[d.type] || []).map((f) => field(f, paramInput({ type: 'number' }, d[f],
        (v) => v !== UNSET && edit([{ op: 'set', path: [...path, f], value: v }]), `${name} ${f}`), DIST_HELP[f])),
      h('button', { class: 'button danger', title: 'Remove this distribution',
        onclick: () => edit([{ op: 'delete', path }]) }, 'Remove'));
  });
  const newName = h('input', { type: 'text', placeholder: 'name, e.g. hours_per_entry', pattern: '[A-Za-z_][A-Za-z0-9_]*' });
  return h('div', { class: 'panel' }, h('h2', {}, 'Distributions', tip('distribution')),
    h('p', { class: 'muted' }, 'A distribution is the shape of a set of numbers. Use cleared aggregate figures only (medians, percentiles), never real values. ',
      'To use one, open Columns, pick a number column, and set its ', h('code', {}, 'distribution'), ' to the name below.'),
    h('div', { class: 'cards' }, cards),
    h('div', { class: 'inline' }, newName, h('button', { class: 'button secondary', title: 'Add a new distribution with this name', onclick: () => {
      if (!newName.checkValidity() || !newName.value) { newName.reportValidity(); return; }
      edit([{ op: 'set', path: ['distributions', newName.value], value: { type: 'uniform', min: 0, max: 1 } }]);
    } }, 'Add distribution')));
}

// Tables a database load leaves out: saved with the settings, so the whole team skips the same ones.
// Tables and columns the project leaves out. Every tick saves to the draft at once, like other settings.
// A box that cannot be ticked says why (a key, a rule, another table that needs it).
function tablesPanel(model, edit, redraw) {
  const base = `/api/projects/${encodeURIComponent(model.project)}`;
  const config = encodeURIComponent(model.config);
  const summary = h('p', { 'aria-live': 'polite' });
  const problems = h('div', { 'aria-live': 'polite' });
  const list = h('div', {});
  const search = h('input', { type: 'search', class: 'form-control', 'aria-label': 'Find a table', placeholder: 'Find a table…' });
  const clearBtn = h('button', { class: 'button secondary', onclick: () => includeAll() }, 'Include everything again');
  const opened = new Set();
  let info = { tables: [], problems: [], ignored_settings: 0 };

  async function load() {
    info = await api(`${base}/exclusions?config=${config}`);
    model.tables = await api(`${base}/tables?config=${config}`);   // the other sections show what is left in
    show();
  }
  const leftOut = () => info.tables.filter((t) => t.excluded).map((t) => t.name);
  const columnsOut = (t) => t.columns.filter((c) => c.excluded).map((c) => c.name);

  async function save(ops) {
    await edit(ops);
    await load();
  }
  const setTables = (names) => save(names.length ? [{ op: 'set', path: ['exclude_tables'], value: names }]
    : [{ op: 'delete', path: ['exclude_tables'] }]);
  const setColumns = (table, names) => save(names.length
    ? [{ op: 'set', path: ['tables', table, 'exclude_columns'], value: names }]
    : [{ op: 'delete', path: ['tables', table, 'exclude_columns'] }]);
  function includeAll() {
    const ops = [];
    if (leftOut().length) ops.push({ op: 'delete', path: ['exclude_tables'] });
    for (const t of info.tables) if (columnsOut(t).length) ops.push({ op: 'delete', path: ['tables', t.name, 'exclude_columns'] });
    if (ops.length) save(ops);
  }

  function tableRow(t) {
    const out = new Set(leftOut());
    const needers = t.required_by.filter((n) => !out.has(n));            // included tables that point at this one
    const parentsOut = info.tables.filter((p) => out.has(p.name) && p.required_by.includes(t.name)).map((p) => p.name);
    let blocked = '';
    if (!t.excluded && needers.length) blocked = `${needers.join(', ')} point${needers.length === 1 ? 's' : ''} to this table: leave ${needers.length === 1 ? 'it' : 'them'} out first`;
    if (t.excluded && parentsOut.length) blocked = `It points to ${parentsOut.join(', ')}, which is left out: include that table first`;
    const box = h('input', { type: 'checkbox', checked: t.excluded, disabled: !!blocked, title: blocked || undefined,
      'aria-label': `Leave out ${t.name}` });
    box.addEventListener('change', () => setTables(box.checked ? [...leftOut(), t.name] : leftOut().filter((n) => n !== t.name)));
    const head = h('label', { class: 'check' }, box, h('span', {}, h('strong', {}, t.name), ` ${t.columns.length} columns`,
      blocked ? h('span', { class: 'muted' }, ` — ${blocked}`) : null));
    if (t.excluded) return h('div', { class: 'tables-row is-out' }, head);
    const count = columnsOut(t).length;
    const detail = h('details', { class: 'tables-cols' }, h('summary', {}, count ? `${count} column${count === 1 ? '' : 's'} left out` : 'Columns'));
    detail.open = opened.has(t.name);
    detail.addEventListener('toggle', () => { if (detail.open) opened.add(t.name); else opened.delete(t.name); fill(); });
    const fill = () => {
      if (!detail.open || detail.querySelector('.tables-col')) return;
      for (const c of t.columns) {
        const cb = h('input', { type: 'checkbox', checked: c.excluded, disabled: !!c.protected && !c.excluded,
          title: c.protected ? `Cannot be left out: ${c.protected}` : undefined, 'aria-label': `Leave out ${t.name}.${c.name}` });
        cb.addEventListener('change', () => setColumns(t.name, cb.checked ? [...columnsOut(t), c.name] : columnsOut(t).filter((n) => n !== c.name)));
        detail.append(h('label', { class: 'check tables-col' }, cb, h('span', {}, c.name, h('span', { class: 'muted' }, ` ${c.type}`),
          c.protected && !c.excluded ? h('span', { class: 'muted' }, ` — ${c.protected}`) : null)));
      }
    };
    fill();
    return h('div', { class: 'tables-row' }, head, detail);
  }

  function show() {
    const wanted = search.value.trim().toLowerCase();
    const outColumns = info.tables.reduce((n, t) => n + (t.excluded ? 0 : columnsOut(t).length), 0);
    summary.textContent = `${info.tables.length - leftOut().length} of ${info.tables.length} tables in the project`
      + (leftOut().length ? `, ${leftOut().length} left out` : '') + (outColumns ? `, ${outColumns} column${outColumns === 1 ? '' : 's'} left out` : '')
      + (info.ignored_settings ? `. ${info.ignored_settings} setting${info.ignored_settings === 1 ? ' refers' : 's refer'} to left-out items and ${info.ignored_settings === 1 ? 'is' : 'are'} not used` : '') + '.';
    clearBtn.disabled = !leftOut().length && !outColumns;
    clear(problems, info.problems.length ? notice('warn', 'Some choices in this draft cannot be used: ', h('ul', {}, info.problems.map((p) => h('li', {}, p)))) : null);
    clear(list, ...info.tables.filter((t) => !wanted || t.name.toLowerCase().includes(wanted)).map(tableRow));
  }
  search.addEventListener('input', show);
  load().catch((err) => clear(list, notice('error', err.message)));
  return h('div', { class: 'panel' }, h('h2', {}, 'Tables and columns in this project', tip('exclude_tables')),
    h('p', { class: 'muted' }, 'Tick a table or column to leave it out of the project: it is not generated, loaded, drawn or documented. ',
      'The schema file is not changed, and the settings you made for it are kept, so unticking brings it all back. ',
      'A table that others point to can only go once those are out. A key, a unique or required column, or one that a rule uses cannot be left out.'),
    h('div', { class: 'inline' }, search, clearBtn), summary, problems, list);
}

function loading({ payload, tables }, edit, redraw) {
  const skipped = (((payload.data || {}).load || {}).skip_tables || []).map((n) => String(n).toLowerCase());
  const isSkipped = (name) => skipped.includes(name.toLowerCase()) || skipped.includes(name.toLowerCase().replace(/^[^.]*\./, ''));
  const names = Object.keys(tables);
  const referencing = (chosen) => {                     // tables that point (directly or not) at a skipped one
    const set = new Set(chosen);
    let changed = true;
    while (changed) {
      changed = false;
      for (const [name, info] of Object.entries(tables)) {
        if (!set.has(name) && info.foreign_keys.some((fk) => set.has(fk.ref_table) && fk.ref_table !== name)) { set.add(name); changed = true; }
      }
    }
    return set;
  };
  const note = h('p', { class: 'help', 'aria-live': 'polite' });
  const rows = names.map((name) => {
    const box = h('input', { type: 'checkbox', checked: isSkipped(name), 'aria-label': `Skip ${name} when loading` });
    box.addEventListener('change', () => {
      const chosen = names.filter((n) => (n === name ? box.checked : isSkipped(n)));
      const full = referencing(chosen);
      if (!box.checked) {                               // untick: only if no other skipped table needs it skipped
        const others = chosen.filter((n) => n !== name);
        if (referencing(others).has(name)) { box.checked = true; note.textContent = `${name} points to another skipped table, so it stays skipped.`; return; }
      }
      const value = names.filter((n) => full.has(n));
      edit(value.length ? [{ op: 'set', path: ['load', 'skip_tables'], value }]
        : [{ op: 'delete', path: ['load', 'skip_tables'] }]).then(redraw);   // show the tables skipped along with it
    });
    return h('label', { class: 'check' }, box, ` ${name}`);
  });
  return h('div', { class: 'panel' }, h('h2', {}, 'Tables a database load leaves out', tip('skip_tables')),
    h('p', { class: 'muted' }, 'A ticked table is not created, not emptied and not loaded when you load into SQL Server or SQLite. ',
      'Use it for tables you do not own, backup copies, or anything you want to keep as it is. ',
      'Skipping a table also skips the tables that point to it (their rows would refer to parents that are never loaded). ',
      'You can also choose tables for a single run on the Run tab.'),
    h('div', { class: 'checks-inline' }, rows), note);
}

function linkNote(changes) {
  if (!changes.length) return 'Link added. Its child columns were already set to foreign_key, so they are unchanged.';
  const list = changes.map((c) => `${c.table}.${c.column} (${c.before ? `was ${c.before}` : 'had no setting'})`).join(', ');
  return `Link added. Set to foreign_key with no empty values: ${list}. Change them on the Columns tab if needed.`;
}
const removedNote = () => 'Link removed. Child columns that were set to foreign_key for it are filled automatically again.';

// Parent/child links the DDL does not state. They are saved in the config (schema.declared_fks) and steer
// generation only: parents first, every child gets an existing parent. Nothing is added to the database.
function relationships(model, edit, redraw, link) {
  const { payload, tables } = model;
  const note = model.linkNote;
  model.linkNote = null;                       // shown once, right after the change
  const rawDeclared = ((payload.data || {}).schema || {}).declared_fks;
  const declaredAll = Array.isArray(rawDeclared) ? rawDeclared : [];
  const declared = declaredAll.filter((d) => d && typeof d === 'object');
  const names = Object.keys(tables).sort((a, b) => a.localeCompare(b));

  const linkText = (cols, table, refCols) => `${cols.join(', ')} → ${table} (${refCols.join(', ')})`;
  const fromDdl = [];
  for (const name of names) {
    for (const fk of tables[name].foreign_keys.filter((f) => !f.declared)) {
      fromDdl.push(h('tr', {}, h('td', {}, name), h('td', {}, linkText(fk.columns, fk.ref_table, fk.ref_columns)),
        h('td', { class: 'muted' }, 'from the DDL')));
    }
  }
  const mine = declared.map((d) => h('tr', {},
    h('td', {}, String(d.table)),
    h('td', {}, linkText(d.columns || [], String((d.references || {}).table), (d.references || {}).columns || []),
      d.name ? h('span', { class: 'muted' }, ` (${d.name})`) : null),
    h('td', {}, h('button', { class: 'button danger', title: 'Remove this declared link',
      'aria-label': `Remove the link from ${d.table}`,
      onclick: () => link('/remove', { index: declaredAll.indexOf(d) }) }, 'Remove'))));

  // the form: a child table and a parent table, and one or more column pairs
  const options = (list) => list.map((n) => h('option', { value: n }, n));
  const childSel = h('select', { 'aria-label': 'Child table' }, h('option', { value: '' }, 'choose…'), options(names));
  const parentSel = h('select', { 'aria-label': 'Parent table' }, h('option', { value: '' }, 'choose…'), options(names));
  const nameInput = h('input', { type: 'text', 'aria-label': 'Name (optional)', placeholder: 'optional, e.g. fk_contact_company',
    pattern: '[A-Za-z_][A-Za-z0-9_]*' });
  const pairBox = h('div', {});
  const pairs = [];
  const colOptions = (table) => [h('option', { value: '' }, 'column…'),
    ...(table && tables[table] ? tables[table].columns.map((c) => h('option', { value: c.name }, `${c.name} (${c.type})`)) : [])];
  const fillPair = (pair) => {
    const keep = [pair.child.value, pair.parent.value];
    clear(pair.child, colOptions(childSel.value));
    clear(pair.parent, colOptions(parentSel.value));
    if ([...pair.child.options].some((o) => o.value === keep[0])) pair.child.value = keep[0];
    if ([...pair.parent.options].some((o) => o.value === keep[1])) pair.parent.value = keep[1];
  };
  const addPair = () => {
    const pair = { child: h('select', { 'aria-label': 'Child column' }), parent: h('select', { 'aria-label': 'Parent column' }) };
    pairs.push(pair);
    fillPair(pair);
    pairBox.append(h('div', { class: 'inline' }, pair.child, ' points to ', pair.parent));
  };
  childSel.addEventListener('change', () => pairs.forEach(fillPair));
  parentSel.addEventListener('change', () => pairs.forEach(fillPair));
  addPair();
  const problem = h('p', { class: 'help', 'aria-live': 'polite' });
  const add = () => {
    const chosen = pairs.filter((p) => p.child.value || p.parent.value);
    if (!childSel.value || !parentSel.value) { problem.textContent = 'Choose the child table and the parent table.'; return; }
    if (!chosen.length || chosen.some((p) => !p.child.value || !p.parent.value)) {
      problem.textContent = 'Choose a child column and a parent column for each pair.'; return;
    }
    if (!nameInput.checkValidity()) { nameInput.reportValidity(); return; }
    const entry = { table: childSel.value, columns: chosen.map((p) => p.child.value),
      references: { table: parentSel.value, columns: chosen.map((p) => p.parent.value) } };
    if (nameInput.value) entry.name = nameInput.value;
    link('', { entry });
  };
  const table = (rows, empty) => (rows.length
    ? h('table', { class: 'table align-middle' }, h('thead', {}, h('tr', {}, h('th', {}, 'Child table'), h('th', {}, 'Column → parent'), h('th', {}, ''))), h('tbody', {}, rows))
    : h('p', { class: 'muted' }, empty));

  return h('div', { class: 'panel' }, h('h2', {}, 'Links between tables', tip('declared_fks')),
    h('p', { class: 'muted' }, 'Many databases do not state their parent/child links as constraints. Declare a link here and the generator ',
      'creates the parent table first and gives every child row a real parent. It only affects the generated data: ',
      'nothing is added to the database or to the exported schema script.'),
    h('p', { class: 'muted' }, 'Adding a link also sets each child column to ', h('code', {}, 'foreign_key'),
      ' with no empty values (a table that points at itself keeps some, so its first rows have no parent). ',
      'Removing a link clears that column setting, so the column is filled automatically again.'),
    note ? notice('info', note) : null,
    h('h3', {}, 'Links you declared'),
    table(mine, 'None yet. Add one below.'),
    h('h3', {}, 'Add a link'),
    h('div', { class: 'inline' }, field('Child table (has the column)', childSel), field('Parent table (is pointed to)', parentSel)),
    pairBox,
    h('div', { class: 'inline' },
      h('button', { class: 'button secondary', title: 'For a link made of more than one column', onclick: addPair }, 'Add another column pair'),
      field('Name', nameInput)),
    h('div', { class: 'inline' }, h('button', { class: 'button', onclick: add }, 'Add link'), problem),
    h('h3', {}, 'Links already in the DDL'),
    table(fromDdl, 'The DDL states no foreign keys.'));
}

function presets({ payload }, edit) {
  const presets = (payload.data || {}).presets || {};
  const cards = Object.entries(presets).map(([name, p]) => {
    const path = ['presets', name];
    return h('div', { class: 'card static' }, h('strong', {}, name),
      field('Description', paramInput({ type: 'string' }, p.description, (v) => edit([opFor([...path, 'description'], v)]), `${name} description`)),
      field('Seed', paramInput({ type: 'integer' }, p.seed, (v) => edit([opFor([...path, 'seed'], v)]), `${name} seed`),
        'Leave blank to use the main seed.', 'seed'),
      field('Scale all row counts by', paramInput({ type: 'number', minimum: 0 }, p.volume_scale, (v) => edit([opFor([...path, 'volume_scale'], v)]), `${name} scale`),
        'For example 0.1 is a tenth of every table; 5 is five times.'),
      field('Edge-case rate', paramInput({ type: 'number', minimum: 0, maximum: 1 }, p.edge_rate, (v) => edit([opFor([...path, 'edge_rate'], v)]), `${name} edge rate`), 'Leave blank to use the main rate.', 'edge_rate'),
      h('button', { class: 'button danger', title: 'Remove this preset',
        onclick: () => edit([{ op: 'delete', path }]) }, 'Remove'));
  });
  const newName = h('input', { type: 'text', placeholder: 'name, e.g. quick-check', pattern: '[A-Za-z0-9_\\-]+' });
  return h('div', { class: 'panel' }, h('h2', {}, 'Presets', tip('preset')),
    h('p', { class: 'muted' }, 'A preset is a named shortcut for a run, such as a small demo set. You choose it on the Preview and Run tabs; ',
      'nothing else in the settings changes.'),
    h('div', { class: 'cards' }, cards),
    h('div', { class: 'inline' }, newName, h('button', { class: 'button secondary', title: 'Add a new preset with this name', onclick: () => {
      if (!newName.checkValidity() || !newName.value) { newName.reportValidity(); return; }
      edit([{ op: 'set', path: ['presets', newName.value], value: { description: '', volume_scale: 0.1 } }]);
    } }, 'Add preset')));
}
