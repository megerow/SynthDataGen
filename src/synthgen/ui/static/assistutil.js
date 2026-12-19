// Shared by Help search, the suggestions strip and (later) the assistant panel: turning a section or
// hint "route" from the server into a link and a label, and marking search words in a snippet.
// Everything is drawn as text nodes, never as markup.
import { h } from './util.js';

const enc = encodeURIComponent;

// The Claude mark from Bootstrap Icons (bi-claude, MIT licence: see bootstrap-icons.LICENSE.txt), drawn as
// an inline SVG in the text colour. Built with createElementNS, so no markup is parsed.
const CLAUDE_PATH = 'm3.127 10.604 3.135-1.76.053-.153-.053-.085H6.11l-.525-.032-1.791-.048-1.554-.065-1.505-.08-.38-.081L0 7.832l.036-.234.32-.214.455.04 1.009.069 1.513.105 1.097.064 1.626.17h.259l.036-.105-.089-.065-.068-.064-1.566-1.062-1.695-1.121-.887-.646-.48-.327-.243-.306-.104-.67.435-.48.585.04.15.04.593.456 1.267.981 1.654 1.218.242.202.097-.068.012-.049-.109-.181-.9-1.626-.96-1.655-.428-.686-.113-.411a2 2 0 0 1-.068-.484l.496-.674L4.446 0l.662.089.279.242.411.94.666 1.48 1.033 2.014.302.597.162.553.06.17h.105v-.097l.085-1.134.157-1.392.154-1.792.052-.504.25-.605.497-.327.387.186.319.456-.045.294-.19 1.23-.37 1.93-.243 1.29h.142l.161-.16.654-.868 1.097-1.372.484-.545.565-.601.363-.287h.686l.505.751-.226.775-.707.895-.585.759-.839 1.13-.524.904.048.072.125-.012 1.897-.403 1.024-.186 1.223-.21.553.258.06.263-.218.536-1.307.323-1.533.307-2.284.54-.028.02.032.04 1.029.098.44.024h1.077l2.005.15.525.346.315.424-.053.323-.807.411-3.631-.863-.872-.218h-.12v.073l.726.71 1.331 1.202 1.667 1.55.084.383-.214.302-.226-.032-1.464-1.101-.565-.497-1.28-1.077h-.084v.113l.295.432 1.557 2.34.08.718-.112.234-.404.141-.444-.08-.911-1.28-.94-1.44-.759-1.291-.093.053-.448 4.821-.21.246-.484.186-.403-.307-.214-.496.214-.98.258-1.28.21-1.016.19-1.263.112-.42-.008-.028-.092.012-.953 1.307-1.448 1.957-1.146 1.227-.274.109-.477-.247.045-.44.266-.39 1.586-2.018.956-1.25.617-.723-.004-.105h-.036l-4.212 2.736-.75.096-.324-.302.04-.496.154-.162 1.267-.871z';

export function claudeIcon() {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 16 16');
  svg.setAttribute('class', 'claude-icon');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('focusable', 'false');
  const path = document.createElementNS(ns, 'path');
  path.setAttribute('d', CLAUDE_PATH);
  svg.appendChild(path);
  return svg;
}
const TAB_LABELS = {
  overview: 'Overview', settings: 'Settings', rules: 'Rules', pools: 'Text pools', samples: 'Samples',
  preview: 'Preview', run: 'Run', history: 'History', drafts: 'My changes',
};
const SECTION_LABELS = {
  general: 'General', volumes: 'Row counts', columns: 'Columns', distributions: 'Distributions',
  presets: 'Presets', relationships: 'Relationships', loading: 'Loading',
};
const PAGE_LABELS = { projects: 'Projects', review: 'Review', safety: 'Safety', help: 'Help' };

// A route is {tab, section?} inside a project, or {page} for a page that is not. A tab link needs a project.
export function routeHref(route, project) {
  if (!route) return null;
  if (route.page) return route.page === 'projects' ? '#/' : `#/${route.page}`;
  if (route.tab && project) return `#/p/${enc(project)}/${route.tab}${route.section ? `/${route.section}` : ''}`;
  return null;
}

export function routeLabel(route) {
  if (!route) return '';
  if (route.page) return PAGE_LABELS[route.page] || route.page;
  const tab = TAB_LABELS[route.tab] || route.tab;
  return route.section ? `${tab} › ${SECTION_LABELS[route.section] || route.section}` : tab;
}

export function openLink(route, project, extraClass = '') {
  const href = routeHref(route, project);
  if (!href) return null;
  return h('a', { class: `button secondary ${extraClass}`.trim(), href }, `Open ${routeLabel(route)}`);
}

// Marks the words of the search in a snippet. The server sends word stems, so a stem marks the
// words that begin with it ("tabl" marks "table" and "tables").
export function highlight(text, terms) {
  const stems = [...new Set((terms || []).map((t) => String(t).replace(/_/g, ' ')).filter((t) => t.length > 1))];
  if (!stems.length) return [text];
  const escaped = stems.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).sort((a, b) => b.length - a.length);
  const pattern = new RegExp(`\\b(?:${escaped.join('|')})\\w*`, 'gi');
  const out = [];
  let last = 0;
  for (const m of text.matchAll(pattern)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    out.push(h('mark', {}, m[0]));
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}
