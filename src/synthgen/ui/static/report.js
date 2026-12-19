// Plain-language schema compatibility report (what was read, skipped, and needs attention).
import { h } from './util.js';

const LABELS = { problem: 'Needs attention', warning: 'Check', note: 'For information' };

export function reportView(report) {
  const groups = ['problem', 'warning', 'note'].map((level) => {
    const items = report.items.filter((i) => i.level === level);
    if (!items.length) return null;
    return h('section', { class: `report ${level}` },
      h('h3', {}, `${LABELS[level]} (${items.length})`),
      h('ul', {}, items.map((i) => h('li', {},
        h('strong', {}, i.topic), i.table ? ` — ${i.table}` : '', h('br'),
        i.message, i.advice ? h('div', { class: 'advice' }, i.advice) : null))));
  });
  const clean = !report.items.some((i) => i.level === 'problem');
  return h('div', { class: 'panel' },
    h('h2', {}, 'Schema check'),
    h('p', {}, `${report.tables} tables and ${report.columns} columns were read. `,
      clean ? 'No problems found.' : 'Some items need attention before the data will be complete.'),
    groups);
}
