// The "Suggestions" panel on Overview: what to do next, worked out from the project's own state by
// fixed rules on the server (no AI). Each suggestion can open the screen that fixes it.
import { api, h } from './util.js';
import { openLink } from './assistutil.js';

export async function suggestionsPanel(project, config, previewed) {
  let found;
  try {
    found = (await api(`/api/projects/${encodeURIComponent(project)}/hints?config=${encodeURIComponent(config)}`
      + `&previewed=${previewed ? 'true' : 'false'}`)).hints;
  } catch (err) {
    return null;                       // suggestions are a help, never a reason to break the page
  }
  const items = found.map((hint) => h('li', { class: 'hint' },
    h('span', { class: `dot ${hint.severity}`, 'aria-hidden': 'true' }),
    h('div', {}, h('strong', {}, hint.text), hint.why ? h('span', { class: 'why' }, hint.why) : null),
    openLink(hint.route, project, 'go')));
  return h('section', { class: 'panel', 'aria-label': 'Suggestions' },
    h('h2', {}, 'Suggestions ', h('span', { class: 'muted small' }, '· worked out from your project, no AI needed')),
    items.length ? h('ul', { class: 'hints' }, items)
      : h('p', { class: 'muted' }, 'Nothing to suggest right now. Settings, rules and text pools look in order.'));
}
