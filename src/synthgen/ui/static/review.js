// Review: an approver reads other people's drafts, checks them, and adopts them into the shared settings.
// Everyone else sees their own drafts and who the approvers are. The server enforces all of it.
import { api, approverList, busy, clear, h, intro, notice, tip } from './util.js';

const enc = encodeURIComponent;
const when = (iso) => iso.replace('T', ' ').replace('Z', ' UTC');

export async function reviewScreen(root) {
  const data = await api('/api/review');
  const work = h('div', {});

  const rows = data.queue.map((e) => h('tr', {},
    h('th', { scope: 'row' }, e.project),
    h('td', {}, e.mine ? `${e.user} (you)` : e.user),
    h('td', {}, e.config),
    h('td', {}, when(e.edited_utc)),
    h('td', {}, e.changed ? 'changed' : h('span', { class: 'muted' }, 'same as shared')),
    h('td', {}, e.base === 'same' ? 'started from the current shared settings'
      : e.base === 'changed' ? h('span', { class: 'error-text' }, 'shared settings changed since')
        : h('span', { class: 'muted' }, 'not known')),
    h('td', {}, data.can_approve
      ? h('button', { class: 'button secondary', onclick: () => open(e) }, 'Review')
      : h('a', { href: `#/p/${enc(e.project)}/drafts` }, 'View'))));

  clear(root,
    h('h1', {}, 'Review changes', tip('review')),
    intro(h('strong', {}, 'How changes become shared. '),
      'Everyone edits a private ', h('strong', {}, 'draft'), '. ',
      data.can_approve
        ? 'You are an approver: open a draft, read what changed, check it, and adopt it into the shared settings. The previous version is kept and the adoption is logged.'
        : ['Only named approvers can adopt a draft',
          approverList(data, ' (none are set yet, so adoption is done on the command line)'),
          '. Export your draft from My changes and send it to one of them.']),
    h('section', { class: 'panel' },
      h('h2', {}, data.can_approve ? 'Drafts waiting' : 'Your drafts'),
      data.queue.length
        ? h('div', { class: 'table-responsive' }, h('table', { class: 'table align-middle' },
          h('thead', {}, h('tr', {}, ['Project', 'Author', 'Settings file', 'Last edited', 'Compared with shared', 'Based on', ''].map((t) => h('th', {}, t)))),
          h('tbody', {}, rows)))
        : h('p', { class: 'muted' }, data.can_approve ? 'No drafts are waiting.' : 'You have no drafts.')),
    work);

  async function open(e) {
    const url = `/api/review/${enc(e.project)}/${enc(e.user)}/${enc(e.config)}`;
    const errors = h('div', { 'aria-live': 'polite' });
    clear(work, h('p', { class: 'muted' }, 'Loading...'));
    let d;
    try { d = await api(url); } catch (err) { clear(work, notice('error', err.message)); return; }

    const typed = h('input', { type: 'text', placeholder: d.project, autocomplete: 'off',
      'aria-label': 'Type the project name to confirm' });
    const anyway = h('input', { type: 'checkbox' });
    const adopt = h('button', { class: 'button', disabled: true }, 'Adopt these changes');
    const sync = () => {
      const needsAnyway = d.base !== 'same';
      adopt.disabled = typed.value !== d.project || d.problems.length > 0 || (needsAnyway && !anyway.checked);
    };
    typed.addEventListener('input', sync);
    anyway.addEventListener('change', sync);
    adopt.addEventListener('click', async () => {
      const done = await busy(adopt, errors, () => api(`${url}/adopt`, { method: 'POST',
        json: { confirm: typed.value, adopt_anyway: anyway.checked } }));
      if (done) {
        clear(root, notice('ok', `Adopted. ${d.project} now uses ${e.user}'s changes; the previous version was kept as ${done.backup}.`),
          h('p', {}, h('button', { class: 'button', onclick: () => reviewScreen(root) }, 'Back to the list')));
      }
    });

    const check = d.check;
    clear(work, h('section', { class: 'panel' },
      h('h2', {}, `${d.project}: ${e.user}'s changes to ${d.config}`),
      d.problems.length ? notice('error', h('strong', {}, 'This draft has problems and cannot be adopted: '),
        h('ul', { class: 'mb-0' }, d.problems.map((p) => h('li', {}, p)))) : null,
      !check.checked ? notice('warn', `Not checked: ${check.reason}`)
        : check.passed ? notice('ok', 'It generates cleanly and every check passes.')
          : notice('error', 'It does not pass its checks: ', h('ul', { class: 'mb-0' }, check.findings.map((f) => h('li', {}, f)))),
      d.base === 'changed' ? notice('warn', h('strong', {}, 'The shared settings changed after this draft was started. '),
        'Adopting replaces them with this draft and may undo someone else’s change. Read the difference below.')
        : d.base === 'unknown' ? notice('warn', 'It is not known which shared version this draft was started from, so check it against the shared settings.') : null,
      h('p', { class: 'muted' }, 'Lines starting with + were added and lines starting with - were removed, compared with the shared settings.'),
      h('pre', { class: 'diff' }, d.diff || '(no difference)'),
      h('label', { class: 'field' }, h('span', { class: 'label' }, `Type ${d.project} to confirm`), typed),
      d.base !== 'same' ? h('label', { class: 'check' }, anyway, ' I have read the difference and adopting it is right.') : null,
      h('div', { class: 'inline' }, adopt, h('button', { class: 'button secondary', onclick: () => clear(work) }, 'Close')),
      errors,
      d.adoptions.length ? h('details', {}, h('summary', {}, 'Recent adoptions in this project'),
        h('ul', {}, d.adoptions.map((a) => h('li', {}, `${when(a.utc)}: ${a.adopted_by} adopted ${a.draft_of}'s ${a.config}`)))) : null));
    work.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
}
