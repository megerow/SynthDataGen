// History: past runs by this user for this project, with their output and files.
import { api, clear, h, intro } from './util.js';
import { follow } from './run.js';

export async function historyTab(root, ctx) {
  const runs = await api(`/api/projects/${encodeURIComponent(ctx.name)}/runs`);
  const detail = h('div', {});
  const help = intro(h('strong', {}, 'Every run you start is kept here, '), 'newest first, with its full output and ',
    'files. Click a run to see its output and download its files again. Only your own runs are listed. If a ',
    'run fails, open it and send the output to the tool owner.');
  if (!runs.length) {
    clear(root, help, h('p', { class: 'muted' }, 'No runs yet. Go to the Run tab to start one.'));
    return;
  }
  const rows = runs.map((r) => ({ ...r, when: r.created_utc.replace('T', ' ').replace('Z', ' UTC'),
    result: r.status, checks: r.validation_passed === undefined ? '' : (r.validation_passed ? 'passed' : 'failed') }));
  const list = h('ul', { class: 'history' }, rows.map((r) => h('li', {},
    h('button', { class: 'link', title: 'Show this run’s output and files',
      onclick: () => follow(detail, r.id, ctx) },
    `${r.when} — ${r.action.replaceAll('_', ' ')}${r.preset ? ` (${r.preset})` : ''}`),
    ` ${r.result}`, r.rows ? ` · ${r.rows.toLocaleString()} rows` : '',
    r.checks ? ` · checks ${r.checks}` : '', r.used_draft ? ' · used a draft' : '')));
  clear(root, help, h('div', { class: 'panel' }, list), detail);
}
