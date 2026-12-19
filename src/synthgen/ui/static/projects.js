// The Projects screen: pick a scenario, or import a DDL file to start a new one.
import { api, busy, clear, field, flash, h, intro, notice, tip } from './util.js';
import { reportView } from './report.js';

export async function projectsScreen(root) {
  const list = h('div', { class: 'cards' });
  const result = h('div', {});
  const projects = await api('/api/projects');

  clear(list, projects.length
    ? projects.map((p) => h('a', { class: 'card', href: `#/p/${encodeURIComponent(p.name)}`,
      title: 'Open this project' },
    h('span', { class: 'avatar', 'aria-hidden': 'true' }, p.name.charAt(0).toUpperCase()),
    h('strong', {}, p.name),
    h('span', {}, p.description || 'No description'),
    p.configs.some((c) => c.has_draft) ? h('small', {}, 'You have unsaved-for-review changes') : null))
    : h('p', { class: 'muted' }, 'No projects yet. Import a DDL file below to create one.'));

  const name = h('input', { type: 'text', required: true, maxlength: 64, placeholder: 'e.g. Billing' });
  const description = h('input', { type: 'text', maxlength: 200, placeholder: 'Optional' });
  const file = h('input', { type: 'file', required: true, accept: '.sql,.txt,text/plain' });
  const submit = h('button', { type: 'submit', class: 'button',
    title: 'Reads the file, checks it, and creates a project with a starter configuration' }, 'Import and check');
  const form = h('form', {
    class: 'panel',
    onsubmit: async (event) => {
      event.preventDefault();
      const data = new FormData();
      data.append('name', name.value.trim());
      data.append('description', description.value.trim());
      data.append('ddl', file.files[0]);
      const created = await busy(submit, result, () => api('/api/projects', { method: 'POST', form: data }));
      if (!created) return;
      clear(result,
        notice('ok', `Project ${created.project.name} created. A starter configuration was written; `,
          'its guesses are marked with comments for you to review.'),
        reportView(created.report),
        h('p', {}, h('a', { class: 'button', href: `#/p/${encodeURIComponent(created.project.name)}` },
          'Open the project')));
    },
  },
  h('h2', {}, 'Import a schema'),
  intro(h('strong', {}, 'Starting a new scenario? '),
    'Export your tables as a .sql script from SQL Server Management Studio (right-click the database, ',
    'Tasks, Generate Scripts) and upload it here. Only the table definitions are read: no data, and no ',
    'database connection. You get a starter configuration and a plain-language check of what was understood.'),
  field('Project name', name, 'Letters, digits, spaces and dashes. This becomes the project’s folder name.'),
  field('Description', description),
  field('DDL file', file, 'A .sql script of CREATE TABLE statements. Up to 5 MB, any common encoding.', 'config'),
  submit);

  // Start a project with no SQL: its tables are built in Settings > Schema.
  const blankName = h('input', { type: 'text', required: true, maxlength: 64, placeholder: 'e.g. Scratch', 'aria-label': 'Name for the blank project' });
  const blankDescription = h('input', { type: 'text', maxlength: 200, placeholder: 'Optional', 'aria-label': 'Description of the blank project' });
  const blankSubmit = h('button', { type: 'submit', class: 'button secondary',
    title: 'Creates an empty project; you add its tables on the Settings tab, under Schema' }, 'Start blank');
  const blankResult = h('div', { 'aria-live': 'polite' });
  const blankForm = h('form', {
    class: 'panel',
    onsubmit: async (event) => {
      event.preventDefault();
      const data = new FormData();
      data.append('name', blankName.value.trim());
      data.append('description', blankDescription.value.trim());
      const created = await busy(blankSubmit, blankResult, () => api('/api/projects/blank', { method: 'POST', form: data }));
      if (created) location.hash = `#/p/${encodeURIComponent(created.project.name)}/settings/schema`;
    },
  },
  h('h2', {}, 'Start with no SQL'),
  intro('No script to import? Start an empty project and build its tables yourself on the Settings tab, under ',
    h('strong', {}, 'Schema'), '. You can download the result as a DDL script.'),
  field('Project name', blankName, 'Letters, digits, spaces and dashes.'),
  field('Description', blankDescription),
  blankSubmit, blankResult);

  // Import a project file made by Export (a zip). Always creates a new project.
  const bundleFile = h('input', { type: 'file', required: true, accept: '.zip,application/zip' });
  const bundleName = h('input', { type: 'text', maxlength: 64, placeholder: 'Leave blank to keep the name in the file',
    'aria-label': 'Name for the imported project' });
  const bundleSourceId = h('input', { type: 'text', maxlength: 63, pattern: '[a-z][a-z0-9-]{2,62}',
    placeholder: 'Leave blank to keep the source ID in the file',
    'aria-label': 'Source ID for the imported project' });
  const bundleSubmit = h('button', { type: 'submit', class: 'button',
    title: 'Checks the whole file, then creates a new project. Nothing is changed if anything is wrong.' }, 'Import project file');
  const bundleResult = h('div', { 'aria-live': 'polite' });
  const bundleForm = h('form', {
    class: 'panel',
    onsubmit: async (event) => {
      event.preventDefault();
      const data = new FormData();
      data.append('name', bundleName.value.trim());
      data.append('source_id', bundleSourceId.value.trim());
      data.append('file', bundleFile.files[0]);
      clear(bundleResult);
      bundleSubmit.disabled = true;
      let created;
      try {
        created = await api('/api/projects/import', { method: 'POST', form: data });
      } catch (err) {
        const info = err.data || {};
        if (info.name_taken) {
          clear(bundleResult, notice('error', 'A project with that name already exists. Type a different name above and import again.'));
          bundleName.focus();
        } else if (info.source_id_taken) {
          clear(bundleResult, notice('error', 'Another project here already uses this file’s source ID (the name documentation exports give their source). Type a different source ID above and import again.'));
          bundleSourceId.focus();
        } else {
          clear(bundleResult, notice('error', h('strong', {}, 'This file was not imported, and nothing was changed. '),
            info.problems && info.problems.length
              ? h('ul', {}, info.problems.map((p) => h('li', {}, p))) : err.message));
        }
        return;
      } finally {
        bundleSubmit.disabled = false;
      }
      clear(bundleResult,
        notice('ok', `Project ${created.name} created: ${created.tables} tables, ${created.samples} sample file(s).`),
        created.pools_needing_approval.length
          ? notice('warn', h('strong', {}, 'Text pools need approval here: '), created.pools_needing_approval.join(', '),
            '. Open the project’s Text pools tab, read each pool and approve it before generating.') : null,
        created.warnings.length ? h('details', {}, h('summary', {}, `${created.warnings.length} note(s) from the check`),
          h('ul', { class: 'muted' }, created.warnings.map((w) => h('li', {}, w)))) : null,
        h('p', {}, h('a', { class: 'button', href: `#/p/${encodeURIComponent(created.name)}` }, 'Open the project')));
      list.append(h('a', { class: 'card', href: `#/p/${encodeURIComponent(created.name)}` }, h('strong', {}, created.name)));
    },
  },
  h('h2', {}, 'Import a project file'),
  intro(h('strong', {}, 'Got a project file from a colleague, or from Export? '),
    'It is checked completely first: every file, every setting, and the safety checks on all text. If anything is wrong ',
    'nothing is created. Text pools come in unapproved and must be approved again here.'),
  field('Project file', bundleFile, 'A .zip made by Export this project.'),
  field('Name', bundleName, 'Optional. A project is always created new; an existing name is never overwritten.'),
  field('Source ID', bundleSourceId, 'Optional. Lower-case letters, digits and dashes. Needed only when importing a copy beside its original.'),
  bundleSubmit);

  const done = flash.message ? notice('ok', flash.message) : null;
  flash.message = null;
  clear(root,
    done,
    h('h1', {}, 'Projects', tip('project')),
    intro('A ', h('strong', {}, 'project'), ' is one scenario (billing, patents...): one database schema with its ',
      'own settings, rules and run history. ', h('strong', {}, 'Open a project'),
      ' to preview and generate data, or import a schema to start a new one. New here? See ',
      h('a', { href: '#/help' }, 'Help'), '.'),
    list, form, result, blankForm, bundleForm, bundleResult);
}
