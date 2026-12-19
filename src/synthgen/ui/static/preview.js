// Preview: generate a small set in memory, check it, look at samples and comparisons, browse every
// row (sort, search, page), and download it as Excel or CSV. Nothing is written anywhere unless
// you download it.
import { api, busy, clear, field, fmt, h, intro, notice, table, tip, termText, url } from './util.js';

const enc = encodeURIComponent;

export async function previewTab(root, ctx) {
  const preset = h('select', { 'aria-label': 'Preset' }, h('option', { value: '' }, 'Full size (config as written)'),
    ctx.presets.map((p) => h('option', { value: p.name, selected: p.name === ctx.preset }, p.draft_only ? `${p.name} (in your draft)` : p.name)));
  const useDraft = h('input', { type: 'checkbox', checked: true });
  const go = h('button', { class: 'button',
    title: 'Generate the data in memory and run every check' }, 'Build preview');
  const out = h('div', { 'aria-live': 'polite' });
  const results = h('div', {});

  go.addEventListener('click', async () => {
    ctx.preset = preset.value || null;
    clear(results);
    const built = await busy(go, out, () => api('/api/preview', { method: 'POST',
      json: { project: ctx.name, config: ctx.config, preset: ctx.preset, use_draft: useDraft.checked } }));
    if (!built) return;
    ctx.shared.previewId = built.id;
    clear(out);
    show(results, built, ctx);
  });

  clear(root,
    intro(h('strong', {}, 'Try before you commit. '), 'A preview makes the data in memory and runs every check, so you can ',
      'look at it, sort and search it, and see how closely it matches your settings. ',
      h('strong', {}, 'Choose a size'), ' (a small preset is quickest), click ', h('strong', {}, 'Build preview'),
      ', then use the tabs under the results. When it looks right, ',
      h('strong', {}, 'download it as Excel'), ' or go to Run for the full set.'),
    h('div', { class: 'panel' },
      h('div', { class: 'inline' },
        field('Size', preset, 'Presets are listed under Settings. Small ones are faster.', 'preset'),
        h('label', { class: 'check', title: termText('draft') }, useDraft, ' Include my unsaved draft'), go)),
    out, results);
}

function show(root, built, ctx) {
  const v = built.validation;
  const checks = Object.entries(v.summary).map(([name, r]) => h('li', {
    class: r.errors ? 'bad' : 'ok', title: termText(`check_${name}`) }, `${r.errors ? '✗' : '✓'} ${name}`,
  r.errors ? ` — ${r.errors} problem(s)` : '', r.warnings ? ` (${r.warnings} warning(s))` : ''));
  const names = Object.keys(built.summary.tables);
  const state = { table: names[0], view: 'samples' };
  const body = h('div', {});
  let summary = built.summary;

  const draw = () => {
    const bar = h('div', { class: 'tabs tabs-wrap', role: 'tablist' }, names.map((n) => h('button', {
      role: 'tab', class: n === state.table ? 'tab active' : 'tab', title: `Show the ${n} table`,
      onclick: () => { state.table = n; draw(); } }, `${n} (${fmt(summary.tables[n].rows)})`)));
    const VIEWS = { samples: ['Samples', 'The first few rows and a random few'],
      browse: ['Browse all rows', 'Page through every row; click a heading to sort, or search'],
      comparisons: ['Settings vs. result', 'How closely the data matches what you configured'] };
    const views = h('div', { class: 'segmented' }, Object.entries(VIEWS).map(([id, [label, hint]]) =>
      h('button', { class: id === state.view ? 'button on' : 'button', title: hint,
        onclick: () => { state.view = id; draw(); } }, label)));
    clear(body, bar, views, h('div', { class: 'panel' },
      { samples: () => samplesView(summary, state.table, async (seed) => {
        summary = await api(`/api/preview/${built.id}/summary?rows=5&sample_seed=${seed}`); draw();
      }), browse: () => browseView(built.id, state.table, summary.tables[state.table].columns),
      comparisons: () => comparisonsView(summary) }[state.view]()));
  };

  const base = `/api/preview/${enc(built.id)}/export`;
  const takeAway = v.passed
    ? h('div', { class: 'panel' }, h('h2', {}, 'Take this data with you'),
      h('p', { class: 'muted' }, 'Everything in this preview, as shown. For the full-size set, with a record of the run, use ',
        h('a', { href: `#/p/${enc(ctx.name)}/run` }, 'Run'), '.'),
      h('div', { class: 'next-step' },
        h('a', { class: 'button', href: url(`${base}?format=xlsx`), download: '',
          title: 'One Excel workbook, with a sheet for each table' }, 'Download as Excel'),
        h('a', { class: 'button secondary', href: url(`${base}?format=csv`), download: '',
          title: 'A zip containing one CSV file per table' }, 'Download as CSV (zip)'),
        tip('xlsx')))
    : null;

  clear(root,
    notice(v.passed ? 'ok' : 'error', v.passed
      ? 'All checks passed. Hover over a check to see what it tests.'
      : 'Some checks failed; the problems are listed below. A preview that fails its checks cannot be downloaded.'),
    h('ul', { class: 'checks' }, checks),
    v.findings.length ? h('ul', { class: 'findings' }, v.findings.map((f) => h('li', {}, f))) : null,
    v.warnings.length ? notice('warn', h('strong', {}, 'Worth knowing (these do not stop the preview):'),
      h('ul', { class: 'mb-0 mt-1' }, v.warnings.map((w) => h('li', {}, w)))) : null, takeAway, body);
  draw();
}

function samplesView(summary, name, resample) {
  const t = summary.tables[name];
  const seed = h('input', { type: 'number', value: summary.sample_seed, 'aria-label': 'Sample seed' });
  return h('div', {},
    h('p', { class: 'muted' }, 'A quick look at the ', h('strong', {}, name), ' table. NULL means the value is empty.'),
    h('h3', {}, 'First rows'), table(t.columns, t.first),
    h('h3', {}, 'A random sample'), table(t.columns, t.random),
    h('div', { class: 'inline' }, seed, h('button', { class: 'button secondary',
      title: 'Pick a different random sample; the data itself does not change',
      onclick: () => resample(Number(seed.value) + 1) }, 'Show a different sample'), tip('sample_seed')),
    summary.text.filter((x) => x.column.startsWith(`${name}.`)).map((x) => h('div', {},
      h('h3', {}, `Free text: ${x.column}`),
      h('ul', {}, x.samples.map((s) => h('li', {}, s.text === null ? `(withheld: ${s.note})` : s.text))))));
}

function comparisonsView(summary) {
  const pct = (x) => (x === null || x === undefined ? '' : `${(x * 100).toFixed(1)}%`);
  return h('div', {},
    h('p', { class: 'muted' }, 'What you asked for next to what was produced. Small differences are normal, ',
      'and bigger ones on small tables are expected.'),
    h('h3', {}, 'Empty values', tip('null_rate')),
    table(['column', 'configured', 'observed'], summary.nulls.filter((n) => n.configured > 0)
      .map((n) => ({ column: n.column, configured: pct(n.configured), observed: pct(n.observed) }))),
    h('h3', {}, 'Choices'),
    summary.choices.map((c) => h('div', {}, h('h4', {}, c.column),
      table(['value', 'configured', 'observed'], c.values.map((v) => ({
        value: v.value, configured: pct(v.configured), observed: pct(v.observed) }))))),
    summary.distributions.length ? h('h3', {}, 'Numeric distributions', tip('distribution')) : null,
    summary.distributions.length ? table(['column', 'distribution', 'median_expected', 'median_observed',
      'p90_expected', 'p90_observed'], summary.distributions) : null);
}

function browseView(id, name, columns) {
  const state = { offset: 0, sort: null, desc: false, q: '' };
  const view = h('div', {});
  const search = h('input', { type: 'search', placeholder: 'Search every column', 'aria-label': 'Search rows' });
  const load = async () => {
    const params = new URLSearchParams({ offset: state.offset, limit: 25 });
    if (state.sort) { params.set('sort', state.sort); params.set('desc', state.desc); }
    if (state.q) params.set('q', state.q);
    let page;
    try {
      page = await api(`/api/preview/${id}/tables/${enc(name)}/rows?${params}`);
    } catch (err) {
      clear(view, notice('error', err.message)); return;
    }
    const last = Math.min(state.offset + page.rows.length, page.total);
    clear(view,
      table(columns, page.rows, { sort: state.sort, desc: state.desc, onSort: (c) => {
        state.desc = state.sort === c ? !state.desc : false; state.sort = c; state.offset = 0; load();
      } }),
      h('div', { class: 'inline' },
        h('button', { class: 'button secondary', disabled: state.offset === 0,
          onclick: () => { state.offset = Math.max(0, state.offset - 25); load(); } }, 'Previous'),
        h('span', {}, page.total ? `${fmt(state.offset + 1)}–${fmt(last)} of ${fmt(page.total)}` : 'No rows match'),
        h('button', { class: 'button secondary', disabled: last >= page.total,
          onclick: () => { state.offset += 25; load(); } }, 'Next')));
  };
  search.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { state.q = search.value.trim(); state.offset = 0; load(); }
  });
  load();
  return h('div', {},
    h('p', { class: 'muted' }, 'Every row of ', h('strong', {}, name), '. Click a column heading to sort (click again to reverse). ',
      'Type in the box and press Enter to search all columns.'),
    h('div', { class: 'inline' }, search,
      h('button', { class: 'button secondary', onclick: () => { state.q = search.value.trim(); state.offset = 0; load(); } }, 'Search')),
    view);
}
