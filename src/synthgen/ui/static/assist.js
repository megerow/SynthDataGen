// The assistant: an "Ask" button on project pages and a side panel for a conversation. The owner turns
// it on in the locked settings; when it is off there is no button. Replies are drawn as text (a few
// simple shapes: paragraphs, lists, bold, code), never as markup. The conversation lives only in this
// page, and in this browser's localStorage (per person and project) so it survives closing the panel,
// changing page and reloading. Clear deletes it. Nothing about it is stored on the server.
//
// A change the assistant proposes is only shown, as a before/after card. The person decides: "Apply to
// my draft" makes the same edit the Settings screen would, in their own draft. Nothing is saved before that.
import { api, BASE, clear, h, tip } from './util.js';
import { claudeIcon, openLink } from './assistutil.js';

const enc = encodeURIComponent;
const talk = { project: null, open: false, messages: [], busy: false, status: null, statusAt: 0 };
const STATUS_SECONDS = 30;
const STORE_PREFIX = 'synthgen.assist.v1:';
const KEEP_MESSAGES = 40;           // the most recent messages kept
const KEEP_CHARS = 200000;          // and no more than about this much text
const KEEP_DAYS = 7;                // saved talk older than this is dropped
const SEND_MESSAGES = 30;           // the most the page sends in one request (the server trims further)
let drawer = null;      // the panel on the page, if open
let current = null;     // the project page being looked at (its tab, configuration and a way to reload it)
let redraw = () => {};  // redraws the messages of the open panel

// --- keeping the conversation in this browser -------------------------------------------------------
// Wrapped in try/catch throughout: storage can be blocked or full, and the talk still works for the open page.

// With a public base path the key includes it (apps behind one proxy share a browser origin); with
// none it is the same key as always, so existing conversations are kept.
const storeKey = () => `${STORE_PREFIX}${BASE ? `${BASE}:` : ''}${(talk.status && talk.status.user) || ''}:${talk.project}`;
const sane = (m) => m && (m.role === 'user' || m.role === 'assistant') && typeof m.content === 'string';

function loadConversation() {
  try {
    const raw = window.localStorage.getItem(storeKey());
    if (!raw) return [];
    const saved = JSON.parse(raw);
    if (!saved || !Array.isArray(saved.messages) || Date.now() - Number(saved.saved || 0) > KEEP_DAYS * 86400000) {
      window.localStorage.removeItem(storeKey());
      return [];
    }
    return saved.messages.filter(sane);
  } catch (err) {
    return [];
  }
}

function saveConversation() {
  try {
    if (!talk.messages.length) { window.localStorage.removeItem(storeKey()); return; }
    let keep = talk.messages.slice(-KEEP_MESSAGES);
    let text = JSON.stringify({ saved: Date.now(), messages: keep });
    while (text.length > KEEP_CHARS && keep.length > 2) {
      keep = keep.slice(2);
      text = JSON.stringify({ saved: Date.now(), messages: keep });
    }
    window.localStorage.setItem(storeKey(), text);
  } catch (err) {
    // blocked or full: carry on without saving
  }
}

async function status() {
  if (!talk.status || Date.now() - talk.statusAt > STATUS_SECONDS * 1000) {
    try { talk.status = await api('/api/assist/status'); } catch (err) { talk.status = { enabled: false }; }
    talk.statusAt = Date.now();
  }
  return talk.status;
}

// What the owner allows, for screens that offer a button of their own (for example "Explain this failure").
export async function assistantAllows(task) {
  const st = await status();
  return !!(st.enabled && st.ready && (st.tasks || []).includes(task));
}

// --- showing a reply as text ------------------------------------------------------------------

function inline(text) {
  const out = [];
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let last = 0;
  for (const m of text.matchAll(pattern)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const token = m[0];
    out.push(token.startsWith('**') ? h('strong', {}, token.slice(2, -2)) : h('code', {}, token.slice(1, -1)));
    last = m.index + token.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function renderText(text) {
  const blocks = [];
  let list = null;
  const flush = () => { if (list) { blocks.push(list); list = null; } };
  for (const raw of String(text).split('\n')) {
    const line = raw.trimEnd();
    const bullet = /^\s*[-*]\s+(.*)$/.exec(line);
    const number = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    if (bullet || number) {
      const kind = bullet ? 'ul' : 'ol';
      if (!list || list.tagName.toLowerCase() !== kind) { flush(); list = h(kind, {}); }
      list.append(h('li', {}, inline((bullet || number)[1])));
    } else if (!line.trim()) {
      flush();
    } else {
      flush();
      blocks.push(h('p', {}, inline(line.trim())));
    }
  }
  flush();
  return blocks;
}

// --- a proposed change ------------------------------------------------------------------------

const lines = (text, mark) => String(text).split('\n').map((l) => `${mark} ${l}`).join('\n');

function proposalCard(action, project) {
  const box = h('div', { class: 'proposal' });
  const apply = h('button', { class: 'button btn-sm' }, 'Apply to my draft');
  const dismiss = h('button', { class: 'button secondary btn-sm' }, 'Dismiss');
  const result = h('div', { class: 'help', 'aria-live': 'polite' });

  const draw = () => {
    clear(box, action.why ? h('p', {}, action.why) : null,
      action.diff.map((d) => h('div', { class: 'diffcard' },
        h('div', { class: 'title' }, d.path),
        d.before === '(not set)' ? null : h('pre', { class: 'del' }, lines(d.before, '-')),
        d.after === '(removed)' ? null : h('pre', { class: 'add' }, lines(d.after, '+')))),
      action.ok
        ? h('div', { class: 'help' }, '✓ The settings still pass the check with this change.')
        : h('div', { class: 'help text-danger' }, `This change would cause a problem: ${(action.problems || []).join(' ')}`),
      action.applied
        ? h('div', { class: 'help' }, '✓ Applied to your draft. ', h('a', { href: `#/p/${enc(project)}/drafts` }, 'See My changes'), '.')
        : action.dismissed ? h('div', { class: 'help' }, 'Dismissed. Nothing was changed.')
          : h('div', { class: 'actions' }, action.ok ? apply : null, dismiss, result));
  };

  apply.addEventListener('click', async () => {
    apply.disabled = true;
    try {
      await api(`/api/projects/${enc(project)}/config/${enc((current && current.config) || 'config.yaml')}/edit`,
        { method: 'POST', json: { ops: action.ops } });
      action.applied = true;
      saveConversation();
      draw();
      if (current && current.reload) current.reload();      // show the change on the screen behind the panel
    } catch (err) {
      apply.disabled = false;
      result.textContent = err.message;
    }
  });
  dismiss.addEventListener('click', () => { action.dismissed = true; saveConversation(); draw(); });
  draw();
  return box;
}

// --- the panel ----------------------------------------------------------------------------------

function messageNode(m, project) {
  if (m.role === 'user') return h('div', { class: 'msg user' }, m.content);
  const body = [m.error ? h('p', { class: 'text-danger mb-0' }, m.content) : renderText(m.content)];
  for (const a of m.actions || []) {
    if (a.type === 'propose_edit') body.push(proposalCard(a, project));
    else if (a.type === 'note') body.push(h('p', { class: 'help' }, a.text));
  }
  if (m.citations && m.citations.length) {
    body.push(h('div', { class: 'cites' }, m.citations.map((c) =>
      h('a', { class: 'cite', href: `#/help/${enc(c.title)}` }, `Guide · ${c.title}`))));
  }
  const buttons = (m.actions || []).map((a) => (a.type === 'open_tab' ? openLink(a.route, project, 'btn-sm') : null)).filter(Boolean);
  if (buttons.length) body.push(h('div', { class: 'actions' }, buttons));
  return h('div', { class: 'msg bot' }, body);
}

const STARTERS = ['What should I do next?', 'Which columns still need a generator?', 'How do I skip a table when loading?'];

// Sends a question (and what the task needs) and shows the answer. The assistant proposes changes
// when the owner has allowed that task; otherwise it only answers.
async function ask(question, extra = {}) {
  const st = talk.status || {};
  if (!question || talk.busy || !st.ready || !current) return;
  talk.messages.push({ role: 'user', content: question });
  saveConversation();
  talk.busy = true;
  redraw();
  try {
    const sent = talk.messages.filter((m) => !m.error).slice(-SEND_MESSAGES).map(({ role, content }) => ({ role, content }));
    const task = extra.task || ((st.tasks || []).includes('propose_edit') ? 'propose_edit' : 'ask');
    const reply = await api(`/api/projects/${enc(talk.project)}/assist/chat`, { method: 'POST',
      json: { task, messages: sent, tab: current.tab || '', config: current.config || 'config.yaml',
        run_id: extra.run_id || null } });
    talk.messages.push({ role: 'assistant', content: reply.reply, actions: reply.actions, citations: reply.citations });
  } catch (err) {
    talk.messages.push({ role: 'assistant', content: err.message, error: true });
  }
  talk.busy = false;
  saveConversation();
  redraw();
}

function buildPanel(st) {
  const list = h('div', { class: 'msgs', 'aria-live': 'polite' });
  const input = h('input', { type: 'text', autocomplete: 'off', 'aria-label': 'Ask the assistant',
    placeholder: 'Ask how to do something…', maxlength: 1000 });
  const send = h('button', { class: 'button' }, 'Send');

  const draw = () => {
    clear(list, talk.messages.map((m) => messageNode(m, talk.project)),
      talk.busy ? h('div', { class: 'msg bot muted' }, 'Thinking…') : null);
    list.scrollTop = list.scrollHeight;
    input.disabled = send.disabled = talk.busy || !st.ready;
  };
  redraw = draw;

  const submit = async (text) => {
    const question = (text || input.value).trim();
    if (!question) return;
    input.value = '';
    await ask(question);
    input.focus();
  };
  send.addEventListener('click', () => submit());
  input.addEventListener('keydown', (event) => { if (event.key === 'Enter') submit(); });
  const chips = h('div', { class: 'chips' });
  if (st.ready) STARTERS.forEach((q) => chips.append(h('button', { type: 'button', class: 'chip', onclick: () => submit(q) }, q)));

  const el = h('aside', { class: 'drawer', 'aria-label': 'Assistant' },
    h('div', { class: 'drawer-head' }, h('strong', {}, 'Assistant ', tip('assistant_data')),
      h('span', { class: 'tools' },
        h('button', { class: 'button secondary btn-sm', title: 'Delete this conversation from this browser',
          onclick: () => { talk.messages = []; saveConversation(); draw(); } }, 'Clear'),
        h('button', { class: 'button secondary btn-sm', title: 'Hide the panel; the conversation is kept',
          onclick: () => hideAssistant() }, 'Close'))),
    st.ready ? null : h('div', { class: 'drawer-note', role: 'status' }, st.reason || 'The assistant is not available.'),
    list, chips, h('div', { class: 'composer' }, input, send));
  el.addEventListener('keydown', (event) => { if (event.key === 'Escape') hideAssistant(); });
  draw();
  return { el, focus: () => input.focus() };
}

function openPanel() {
  if (drawer) return;
  const built = buildPanel(talk.status || {});
  drawer = built.el;
  talk.open = true;
  document.body.append(drawer);
  document.body.classList.add('has-drawer');
  built.focus();
}

// Hiding the panel keeps the conversation (it is saved in this browser); only Clear deletes it.
export function hideAssistant({ remember = false } = {}) {
  if (remember && drawer) talk.reopen = talk.project;     // came back to this project: show it again
  if (drawer) drawer.remove();
  drawer = null;
  redraw = () => {};
  talk.open = false;
  document.body.classList.remove('has-drawer');
}

// "Explain this failure" on a failed run: opens the panel and asks about that run.
export async function explainFailure(runId) {
  if (!(await assistantAllows('explain_failure')) || !current) return;
  if (!drawer) openPanel();
  await ask('Explain this failure', { task: 'explain_failure', run_id: runId });
}

// "Suggest names and definitions" on the Documentation tab: opens the panel and asks for a label and a short
// definition of the given tables. The answer is a proposal the person applies (or not) to their own draft.
export async function suggestLabels(tables) {
  if (!(await assistantAllows('ontology_labels')) || !current || !tables.length) return;
  if (!drawer) openPanel();
  await ask(`Suggest a label and a short definition for these tables: ${tables.join(', ')}`, { task: 'ontology_labels' });
}

// Ask for short descriptions of one table's undescribed columns (the same owner-allowed task: it is
// sent names and the words people wrote, never data, CHECK values or example queries).
export async function suggestDescriptions(table, columns) {
  if (!(await assistantAllows('ontology_labels')) || !current || !columns.length) return;
  if (!drawer) openPanel();
  await ask(`Suggest column descriptions for table ${table}: ${columns.join(', ')}`, { task: 'ontology_labels' });
}

// Called each time a project page is drawn: the Ask button, or nothing when the owner has not turned the
// assistant on. The panel itself stays on the page between tabs, so changing tab does not lose the talk.
export async function assistantButton(ctx) {
  if (talk.project !== ctx.name) { hideAssistant(); talk.project = ctx.name; talk.loadedFor = null; talk.reopen = null; }
  current = ctx;
  const st = await status();
  if (!st.enabled) { hideAssistant(); return null; }
  if (talk.loadedFor !== ctx.name) { talk.messages = loadConversation(); talk.loadedFor = ctx.name; }
  if (talk.reopen === ctx.name && !drawer) { talk.reopen = null; openPanel(); }
  const button = h('button', { class: 'button secondary btn-sm askbtn', 'aria-expanded': drawer ? 'true' : 'false',
    title: 'Ask for help with this tool' }, claudeIcon(), 'Ask');
  button.addEventListener('click', () => {
    if (drawer) hideAssistant(); else openPanel();
    button.setAttribute('aria-expanded', drawer ? 'true' : 'false');
  });
  return button;
}
