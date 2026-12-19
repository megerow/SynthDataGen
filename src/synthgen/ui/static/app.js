// SynthDataGen local app: a hash-routed single page. Screens live in their own modules.
import { api, clear, h, errorBox, notice } from './util.js';
import { projectsScreen } from './projects.js';
import { projectScreen } from './project.js';
import { safetyScreen } from './safety.js';
import { helpScreen } from './help.js';
import { reviewScreen } from './review.js';
import { samplesScreen } from './samples.js';
import { hideAssistant } from './assist.js';
import { generatorsScreen } from './generators.js';

// Follow the system light/dark setting (Bootstrap themes by attribute).
const dark = window.matchMedia('(prefers-color-scheme: dark)');
const applyTheme = () => document.documentElement.setAttribute('data-bs-theme', dark.matches ? 'dark' : 'light');
applyTheme();
dark.addEventListener('change', applyTheme);

const app = document.getElementById('app');
const state = { session: null, project: null };

// A search of the user guide, always at hand: it opens the Help page with the results.
function searchBox() {
  const input = h('input', { type: 'search', 'aria-label': 'Search the guide', placeholder: 'Search the guide…', autocomplete: 'off' });
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && input.value.trim()) location.hash = `#/help/${encodeURIComponent(input.value.trim())}`;
  });
  return h('div', { class: 'searchbox' }, input);
}

// The image version when running in an image (1.3.0 shows as v1.3.0; a tag such as dev is shown as is), else the package version.
function versionLabel(session) {
  const v = String(session.image_version || session.version);
  return /^\d/.test(v) ? `v${v}` : v;
}

function shell(content) {
  const here = location.hash || '#/';
  const link = (href, text) => h('a', { href, class: here === href ? 'current' : '' }, text);
  return h('div', { class: 'shell' },
    h('header', { class: 'topbar' },
      h('a', { href: '#/', class: 'brand' }, 'SynthDataGen'),
      h('nav', {}, link('#/', 'Projects'), link('#/review', 'Review'), link('#/samples', 'Samples'), link('#/safety', 'Safety'), link('#/help', 'Help')),
      searchBox(),
      // The preferred name when the proxy sent one (display only); the account name is the tooltip.
      h('span', { class: 'who', title: state.session && state.session.display_name ? `Signed in as ${state.session.user}` : null },
        state.session ? `${state.session.display_name || state.session.user} · ${versionLabel(state.session)}` : '')),
    h('div', { class: 'banner' },
      'All data here is fictional. Nothing is read from, or sent to, any real system unless you ',
      'choose to load into an approved sandbox database.'),
    h('main', { id: 'main' }, content));
}

async function route() {
  const parts = (location.hash || '#/').slice(2).split('/').map(decodeURIComponent);
  const main = h('div', {});
  clear(app, shell(main));
  try {
    if (!state.session) {
      state.session = await api('/api/session');
      clear(app, shell(main));
    }
    if (state.session.warnings && state.session.warnings.length) {
      main.append(notice('warn', state.session.warnings.join(' ')));
    }
    const [first, name, tab, sub] = parts;
    if (first !== 'p') hideAssistant({ remember: true });    // the panel belongs to a project page
    else if (name !== state.project) hideAssistant();         // another project: never show this one's talk
    if (first === 'p' && name) { state.project = name; await projectScreen(main, name, tab || 'overview', sub); }
    else if (first === 'review') await reviewScreen(main);
    else if (first === 'samples') await samplesScreen(main);
    else if (first === 'safety') await safetyScreen(main);
    else if (first === 'help') helpScreen(main, name || '', state.project);
    else if (first === 'generators') await generatorsScreen(main, name || '', state.project);
    else await projectsScreen(main);
  } catch (err) {
    main.append(errorBox(err));
  }
  document.title = 'SynthDataGen';
  window.scrollTo(0, 0);
}

window.addEventListener('hashchange', route);
route();
