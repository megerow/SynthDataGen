// Lists: a project's own text files of values (job titles, departments...) that a `choice` column
// can draw from. Anyone who can open the project can add, replace, look at, download and remove its
// lists (the server enforces the limits and the checks). The AI assistant never sees their contents.
import { api, busy, bytes, clear, field, h, intro, notice, url } from './util.js';

const enc = encodeURIComponent;

export async function listsScreen(root, project) {
  const base = `/api/projects/${enc(project)}/lists`;
  const data = await api(base);
  const result = h('div', { 'aria-live': 'polite' });
  const viewer = h('div', { 'aria-live': 'polite' });

  const show = async (item) => {
    const view = await busy(null, viewer, () => api(`${base}/${enc(item.name)}`));
    if (!view) return;
    const more = view.count > view.shown.length
      ? h('p', { class: 'muted' }, `Showing the first ${view.shown.length} of ${view.count} values.`) : null;
    clear(viewer, h('section', { class: 'panel' }, h('h2', {}, view.file),
      h('div', { class: 'table-responsive' }, h('table', { class: 'table table-sm' },
        h('thead', {}, h('tr', {}, h('th', {}, 'Value'), view.weighted ? h('th', {}, 'Weight') : null)),
        h('tbody', {}, view.shown.map((v) => h('tr', {}, h('td', {}, v.value),
          view.weighted ? h('td', {}, String(v.weight)) : null))))),
      more));
  };

  const rows = data.lists.map((item) => h('tr', {},
    h('th', { scope: 'row' }, item.name),
    h('td', {}, item.problem
      ? h('span', { class: 'text-danger', title: item.problem }, 'has a problem')
      : `${item.values}${item.weighted ? ' (weighted)' : ''}`),
    h('td', {}, bytes(item.bytes)),
    h('td', {}, item.used_by.length ? item.used_by.join(', ') : h('span', { class: 'muted' }, 'not used yet')),
    h('td', {},
      item.problem ? null : h('button', { class: 'button secondary', onclick: () => show(item) }, 'View'),
      h('a', { class: 'button secondary ms-2', href: url(`${base}/${enc(item.name)}/download`), download: '' }, 'Download'),
      h('button', { class: 'button danger ms-2', title: 'Remove it from this project (the file is kept aside)',
        onclick: async () => {
          if (!confirm(`Remove the list ${item.name} from this project?`)) return;
          const done = await busy(null, result, () => api(`${base}/${enc(item.name)}`, { method: 'DELETE' }));
          if (done) listsScreen(root, project);
        } }, 'Remove'))));

  const add = () => {
    const name = h('input', { type: 'text', placeholder: 'job_titles', autocomplete: 'off' });
    const file = h('input', { type: 'file', accept: '.txt,text/plain' });
    const confirmFictional = h('input', { type: 'checkbox' });
    const go = h('button', { class: 'button' }, 'Add to this project');
    file.addEventListener('change', () => {
      if (!name.value.trim() && file.files.length) {
        name.value = file.files[0].name.replace(/\.txt$/i, '').replace(/[^A-Za-z0-9_-]+/g, '_').slice(0, 60);
      }
    });
    go.addEventListener('click', async () => {
      if (!file.files.length) { clear(result, notice('error', 'Choose a .txt file.')); return; }
      const form = new FormData();
      form.append('name', name.value.trim());
      form.append('confirm_fictional', confirmFictional.checked ? 'true' : 'false');
      form.append('file', file.files[0]);
      const done = await busy(go, result, () => api(base, { method: 'POST', form }));
      if (done) {
        await listsScreen(root, project);
        root.prepend(notice('ok', `${done.replaced ? 'Replaced' : 'Added'} ${done.added}: ${done.values} values. ` +
          `Use it in a column with values_file: lists/${done.added}.txt`));
      }
    });
    return h('section', { class: 'panel' }, h('h2', {}, 'Add or replace a list'),
      notice('warn', h('strong', {}, 'A list must be fictional. '),
        'Never add real client, matter or personnel data. Every value is checked against the blocked list, ',
        'but the tool cannot know that a value is real, so look at it yourself first.'),
      field('Name', name, 'Letters, digits, - and _. Adding a list with an existing name replaces it (the old file is kept aside).'),
      field('File', file, `A .txt file, one value per line, up to ${bytes(data.max_bytes)} and ${data.max_values.toLocaleString()} values. ` +
        'Lines starting with # are ignored. A number after a tab or comma at the end of a line is a weight (for example "Associate, 30").'),
      h('label', { class: 'check' }, confirmFictional, ' This list is entirely fictional.'),
      go);
  };

  clear(root,
    intro(h('strong', {}, 'Lists of values. '),
      'A text column can draw its values from a list you keep here, such as job titles. In ',
      h('strong', {}, 'Settings > Columns'), ' choose the ', h('strong', {}, 'choice'),
      ' generator and set ', h('code', {}, 'values_file'), ' to ', h('code', {}, 'lists/<name>.txt'),
      '. Lists belong to this project and travel with it when you export it.'),
    h('section', { class: 'panel' }, h('h2', {}, 'Lists in this project'),
      data.lists.length
        ? h('div', { class: 'table-responsive' }, h('table', { class: 'table align-middle' },
          h('thead', {}, h('tr', {}, ['Name', 'Values', 'Size', 'Used by', ''].map((t) => h('th', {}, t)))),
          h('tbody', {}, rows)))
        : h('p', { class: 'muted' }, 'This project has no lists yet.'),
      result),
    viewer,
    add());
}

// A project's Lists tab, in the shape the other project tabs use.
export function listsTab(root, ctx) {
  return listsScreen(root, ctx.name);
}
