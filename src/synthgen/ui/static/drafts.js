// Drafts: see what you changed, discard it, or export a review bundle for the owner to adopt.
import { api, approverList, busy, clear, h, intro, notice, tip, url } from './util.js';

const enc = encodeURIComponent;

export async function draftsTab(root, ctx) {
  const base = `/api/projects/${enc(ctx.name)}`;
  const info = await api(`${base}/config/${enc(ctx.config)}`);
  const diff = info.has_draft ? await api(`${base}/config/${enc(ctx.config)}/diff`) : '';
  const out = h('div', {});
  const discard = h('button', { class: 'button danger',
    title: 'Throw away your changes and go back to the shared settings' }, 'Discard my changes');
  const exportBtn = h('button', { class: 'button',
    title: 'Download a zip of your changes to send to the tool owner for review' }, 'Export for review');

  discard.addEventListener('click', async () => {
    if (!confirm('Throw away your unsaved changes to this configuration?')) return;
    const done = await busy(discard, out, () => api(`${base}/config/${enc(ctx.config)}/draft`, { method: 'DELETE' }));
    if (done) { ctx.refreshDraftFlag(false); draftsTab(root, ctx); }
  });

  exportBtn.addEventListener('click', async () => {
    await busy(exportBtn, out, async () => {
      const response = await fetch(url(`${base}/export`), { method: 'POST',
        headers: { 'X-Synthgen-Token': document.querySelector('meta[name="synthgen-token"]').content } });
      if (!response.ok) throw new Error((await response.json()).error || 'Export failed.');
      const blob = await response.blob();
      const link = h('a', { href: URL.createObjectURL(blob), download: `${ctx.name}-review.zip` });
      document.body.append(link); link.click(); link.remove();
      clear(out, notice('ok', 'Review bundle downloaded. Send it to the tool owner, who will check and adopt it.'));
    });
  });

  const session = await api('/api/session');
  const reviewLink = h('a', { class: 'button', href: '#/review' }, 'Review and adopt');
  clear(root,
    intro(h('strong', {}, 'How changes are shared. '), 'Every change you make in Settings or Rules is saved as your own ',
      'private ', h('strong', {}, 'draft'), tip('draft'), '. Nothing shared changes, and nobody else sees it. When you are happy:',
      h('ol', {}, h('li', {}, 'Check it with Preview.'), session.can_approve
        ? h('li', {}, 'You are an approver: open ', h('a', { href: '#/review' }, 'Review'), ' to read and adopt it yourself.')
        : h('li', {}, 'Click Export for review and send the zip to an approver',
          approverList(session), '.'),
        h('li', {}, 'The approver reads it and adopts it into the shared settings.'))),
    h('div', { class: 'panel' },
      info.has_draft ? [h('h2', {}, 'Your changes'),
        h('p', { class: 'muted' }, 'Lines starting with + were added and lines starting with - were removed, compared with the shared settings.'),
        h('pre', { class: 'diff' }, diff),
        h('div', { class: 'inline' }, session.can_approve ? reviewLink : null, exportBtn, discard)]
        : h('p', { class: 'muted' }, 'You have no unsaved changes to this configuration. Edit something in Settings or Rules and it will appear here.'),
      out));
}
