// Sample files: the fictional files a binary column can hold. Everyone can look and download one.
// Only a named approver can add to or remove from the shared library; anyone who can open a project
// can add to or remove from that project's own files (the server enforces both).
import { api, approverList, busy, bytes, clear, field, h, intro, notice, tip, url } from './util.js';

const enc = encodeURIComponent;
const FROM = { 'built-in': 'built in', workspace: 'shared library', project: 'this project' };

// The shared page (#/samples) and a project's Samples tab share this one view.
export async function samplesScreen(root, project = null) {
  const base = project ? `/api/projects/${enc(project)}/samples` : '/api/samples';
  const data = await api(base);
  const result = h('div', { 'aria-live': 'polite' });
  const own = project ? 'project' : 'workspace';           // the files this page may change
  const canChange = project ? data.can_manage_project : data.can_manage;
  const where = project ? 'this project' : 'the shared library';

  const rows = data.samples.map((s) => h('tr', {},
    h('th', { scope: 'row' }, s.name),
    h('td', {}, s.type),
    h('td', {}, bytes(s.bytes)),
    h('td', {}, FROM[s.source] || s.source),
    h('td', {}, s.tags.length ? s.tags.join(', ') : h('span', { class: 'muted' }, '-')),
    h('td', {}, h('a', { class: 'button secondary', href: url(`${base}/${enc(s.name)}/download`), download: '',
      title: 'Download this sample to see what it looks like' }, 'Open'),
    canChange && s.source === own
      ? h('button', { class: 'button danger ms-2', title: `Remove it from ${where} (the file is kept aside)`,
        onclick: async () => {
          if (!confirm(`Remove ${s.name} from ${where}?`)) return;
          const done = await busy(null, result, () => api(`${base}/${enc(s.name)}`, { method: 'DELETE' }));
          if (done) samplesScreen(root, project);
        } }, 'Remove') : null)));

  const add = () => {
    const name = h('input', { type: 'text', placeholder: 'invented_memo', autocomplete: 'off' });
    const file = h('input', { type: 'file', accept: data.allowed_types.map((t) => `.${t}`).join(',') });
    const tags = h('input', { type: 'text', placeholder: 'memo, notice', autocomplete: 'off', 'aria-label': 'Tags' });
    const confirmFictional = h('input', { type: 'checkbox' });
    const go = h('button', { class: 'button' }, project ? 'Add to this project' : 'Add to the shared library');
    go.addEventListener('click', async () => {
      if (!file.files.length) { clear(result, notice('error', 'Choose a file.')); return; }
      const form = new FormData();
      form.append('name', name.value.trim());
      form.append('tags', tags.value);
      form.append('confirm_fictional', confirmFictional.checked ? 'true' : 'false');
      form.append('file', file.files[0]);
      const done = await busy(go, result, () => api(base, { method: 'POST', form }));
      if (done) {
        await samplesScreen(root, project);
        root.prepend(notice('ok', `Added ${done.added}. ${done.note || 'Its text was checked against the blocked list.'}`));
      }
    });
    return h('section', { class: 'panel' }, h('h2', {}, project ? 'Add a file to this project' : 'Add a sample file'),
      notice('warn', h('strong', {}, 'A sample must be fictional. '),
        'Never add a real document, or one that mentions a real client, matter or person. Text inside the file is checked ',
        'against the blocked list, but images and scanned pages cannot be, so look at it yourself first.'),
      field('Name', name, 'Letters, digits, - and _. You use the name when you pick the sample.'),
      field('File', file, `Types: ${data.allowed_types.join(', ')}. Up to ${bytes(data.max_bytes)}.`),
      field('Tags (optional)', tags, `Words separated by commas (up to ${data.max_tags}), such as memo, notice. ` +
        'A column can then use only the samples with a tag.'),
      h('label', { class: 'check' }, confirmFictional, ' This file is entirely fictional.'),
      go);
  };

  const tagList = data.tags.length
    ? h('p', { class: 'help' }, 'Tags in use: ', data.tags.join(', '), '.') : null;
  clear(root,
    project ? null : h('h1', {}, 'Sample files', tip('sample_file')),
    intro(h('strong', {}, 'Files for binary columns. '),
      'A column that holds a file (a VARBINARY column such as an attachment) can be filled with one of these fictional files. ',
      'In ', h('strong', {}, 'Settings > Columns'), ' choose the ', h('strong', {}, 'sample_file'),
      ' generator, tick the file types or tags you want, and optionally match the file name in another column.',
      project ? ' Files you add here are used by this project only.' : null),
    h('section', { class: 'panel' }, h('h2', {}, project ? 'Samples this project can use' : 'Available samples'),
      h('div', { class: 'table-responsive' }, h('table', { class: 'table align-middle' },
        h('thead', {}, h('tr', {}, ['Name', 'Type', 'Size', 'From', 'Tags', ''].map((t) => h('th', {}, t)))),
        h('tbody', {}, rows))),
      tagList, result),
    canChange ? add()
      : h('p', { class: 'muted' }, 'Only named approvers can add samples',
        approverList(data, ' (none are set yet)'),
        '. Ask one of them to add a file, or add it to a project from that project’s Samples tab.'));
}

// A project's Samples tab, in the shape the other project tabs use.
export function samplesTab(root, ctx) {
  return samplesScreen(root, ctx.name);
}
