// Text pools: build free-text pools with an approved AI provider, read the samples, approve them.
// The page never sees or sends an API key. It only shows whether the provider is ready.
import { api, busy, clear, field, h, intro, notice, tip } from './util.js';

const enc = encodeURIComponent;

export async function poolsTab(root, ctx) {
  const base = `/api/projects/${enc(ctx.name)}/pools`;
  const data = await api(base);
  const reload = () => poolsTab(root, ctx);
  const work = h('div', {});          // the build form, or the review of one pool
  let stopPolling = () => {};

  const providerRows = data.providers.map((p) => h('li', {},
    h('strong', {}, p.label), ': ',
    p.ready ? h('span', { class: 'ok-text' }, 'ready') : h('span', { class: 'error-text' }, 'not ready'),
    p.ready ? null : h('span', { class: 'muted' }, p.needs.length
      ? ` (needs ${p.needs.join(' and ')} in the environment the app was started from)` : ''),
    p.leaves_machine ? h('span', { class: 'muted' }, ' – seed text is sent to this service')
      : h('span', { class: 'muted' }, ' – stays on this computer')));

  const poolErrors = h('div', { 'aria-live': 'polite' });

  async function removePool(p, button) {
    clear(poolErrors);
    const msg = `Permanently delete the pool "${p.name}" (${p.items} items)?`
      + (p.approved ? ' Its approval is removed too.' : '')
      + ' Drafts that other people are editing are not checked. You can build it again from its seed examples.';
    if (!confirm(msg)) return;
    const done = await busy(button, poolErrors, () => api(`${base}/${p.id}`, { method: 'DELETE' }));
    if (done) await reload();
  }

  const poolRows = data.pools.map((p) => {
    if (!p.valid) return h('tr', {}, h('td', {}, p.file), h('td', { colspan: 4 }, notice('error', p.problem)));
    const status = p.approved
      ? h('span', { class: 'ok-text' }, `Approved by ${p.approved_by}`)
      : p.imported
        ? h('span', { class: 'warn-text', title: 'Pools are never approved by an imported file: an approver in this environment reads and approves them again.' },
          'Imported, needs approval here (cannot be used yet)')
        : h('span', { class: 'muted' }, 'Not approved yet (cannot be used)');
    return h('tr', {},
      h('th', { scope: 'row' }, p.name),
      h('td', {}, `${p.items} items`),
      h('td', {}, `${p.provider || '?'} / ${p.model || '?'}`),
      h('td', {}, status),
      h('td', {}, h('button', { class: 'button secondary',
        title: p.approved ? 'Read the samples again' : 'Read the samples, then approve the pool',
        onclick: () => { stopPolling(); review(p); } }, p.approved ? 'Read samples' : 'Read samples and approve'),
      ' ', h('button', { class: 'button danger', title: 'Delete this pool and its approval',
        onclick: (e) => removePool(p, e.currentTarget) }, 'Delete')));
  });

  clear(root,
    intro(h('strong', {}, 'Text pools make long free text, such as message bodies. '),
      'An AI service writes a set of fictional examples from a few invented ones you give it. ',
      h('strong', {}, 'You read a sample and approve'), ' the pool before any data can use it. ',
      'Generating data never calls an AI; it only picks from approved pools.'),
    h('section', { class: 'panel' },
      h('h2', {}, 'Services you can use', tip('pool_provider')),
      h('ul', {}, providerRows),
      data.providers.every((p) => !p.ready || p.provider === 'ollama')
        ? notice('info', 'To use the Claude API, set ANTHROPIC_API_KEY in your Windows environment and restart this app. ',
          'The key is never typed into this page.') : null),
    h('section', { class: 'panel' },
      h('h2', {}, 'Your pools'),
      poolErrors,
      data.pools.length
        ? h('div', { class: 'table-responsive' }, h('table', { class: 'table align-middle' }, h('tbody', {}, poolRows)))
        : h('p', { class: 'muted' }, 'No pools yet. Build one below.'),
      h('button', { class: 'button', onclick: () => { stopPolling(); newPool(); } }, 'Build a new pool')),
    work);

  // --- building -----------------------------------------------------------------------

  function newPool() {
    const name = h('input', { type: 'text', placeholder: 'message_bodies', autocomplete: 'off' });
    const provider = h('select', { 'aria-label': 'Service' },
      data.providers.map((p) => h('option', { value: p.provider, disabled: !p.ready || null },
        `${p.label}${p.ready ? '' : ' (not ready)'}`)));
    const firstReady = data.providers.find((p) => p.ready);
    if (firstReady) provider.value = firstReady.provider;
    // The model: a drop-down of what the service offers, with "Other..." for anything else. If the list
    // cannot be fetched the field is a plain text box and a short note says why (a build is never blocked).
    const OTHER = '__other__';
    const modelSelect = h('select', { 'aria-label': 'Model' });
    const modelText = h('input', { type: 'text', autocomplete: 'off', 'aria-label': 'Model name',
      placeholder: 'type the model name' });
    const modelNote = h('span', { class: 'help', 'aria-live': 'polite' });
    const modelHelp = h('span', { class: 'help' });
    const refreshModels = h('button', { type: 'button', class: 'button secondary',
      title: 'Ask the service for its list of models again' }, 'Refresh list');
    const model = h('div', { class: 'inline' }, modelSelect, modelText, refreshModels);
    const typing = () => modelSelect.hidden || modelSelect.value === OTHER;
    const modelValue = () => (typing() ? modelText.value.trim() : modelSelect.value);
    const showModelText = () => { modelText.hidden = !typing(); };
    modelSelect.addEventListener('change', showModelText);
    let lookup = 0;
    const fillModels = (list) => {
      clear(modelSelect, ...list.models.map((m) => h('option', { value: m.id }, m.label === m.id ? m.id : `${m.label} (${m.id})`)),
        h('option', { value: OTHER }, 'Other…'));
      modelSelect.hidden = list.models.length === 0;
      showModelText();
    };
    async function loadModels(fresh) {
      const mine = ++lookup;
      modelSelect.hidden = true;
      showModelText();
      modelNote.textContent = 'Looking up the models…';
      try {
        const list = await api(`${base}/models?provider=${enc(provider.value)}${fresh ? '&refresh=true' : ''}`);
        if (mine !== lookup) return;
        fillModels(list);
        modelNote.textContent = list.models.length ? '' : list.note;
      } catch (err) {
        if (mine !== lookup) return;
        fillModels({ models: [] });
        modelNote.textContent = `${err.message} Type the model name.`;
      }
    }
    refreshModels.addEventListener('click', () => loadModels(true));
    const syncModel = () => {
      const p = data.providers.find((x) => x.provider === provider.value);
      modelHelp.textContent = `The model: ${p.model_help}.`
        + (p.model_patterns.length ? ` Allowed: ${p.model_patterns.join(', ')}.` : '');
    };
    provider.addEventListener('change', () => { syncModel(); loadModels(false); });
    syncModel();
    loadModels(false);
    const items = h('input', { type: 'number', min: 1, max: data.limits.max_items, value: data.limits.default_items });
    const instruction = h('textarea', { rows: 4,
      placeholder: 'Write short, realistic emails that staff at a fictional law firm might receive. Vary the topic and tone.' });

    // seed: pick one that exists, or type new ones
    const seedChoice = h('select', { 'aria-label': 'Seed examples' },
      h('option', { value: '' }, 'Type new examples below'),
      data.seeds.filter((s) => s.fabricated).map((s) => h('option', { value: s.file }, `${s.file} (${s.examples} examples)`)));
    const seedName = h('input', { type: 'text', placeholder: 'defaults to the pool name', autocomplete: 'off' });
    const seedText = h('textarea', { rows: 6, spellcheck: 'false',
      placeholder: 'One invented example per line, for example:\nAlpha Co asks whether the supply agreement can be extended.' });
    const confirmFictional = h('input', { type: 'checkbox' });
    const typed = h('div', {},
      field('Seed name', seedName, 'The file the examples are saved to inside this project.'),
      field('Invented examples', seedText,
        `At least 3, one per line. These are the only text sent to the service.`, 'pool_seed'),
      h('label', { class: 'check' }, confirmFictional,
        ' Every example above is invented. None is a real client, matter or person.'));
    const syncSeed = () => { typed.hidden = seedChoice.value !== ''; };
    seedChoice.addEventListener('change', syncSeed);
    syncSeed();

    const errors = h('div', { 'aria-live': 'polite' });
    const go = h('button', { class: 'button' }, 'Review and build');
    go.addEventListener('click', () => confirmStep());

    function form() {
      return {
        name: name.value.trim(), provider: provider.value, model: modelValue(),
        items: Number(items.value), instruction: instruction.value,
      };
    }

    function confirmStep() {
      const f = form();
      clear(errors);
      if (!f.name || !f.model || !f.instruction.trim()) {
        clear(errors, notice('error', 'Fill in the pool name, the model and the instruction.')); return;
      }
      const p = data.providers.find((x) => x.provider === f.provider);
      const yes = h('button', { class: 'button' }, 'Confirm and build');
      yes.addEventListener('click', async () => {
        const started = await busy(yes, errors, async () => {
          let seedFile = seedChoice.value;
          if (!seedFile) {
            const saved = await api(`${base}/seed`, { method: 'POST', json: {
              name: seedName.value.trim() || f.name, text: seedText.value,
              confirm_fictional: confirmFictional.checked } });
            seedFile = saved.file;
          }
          return api(`${base}/build`, { method: 'POST', json: { ...f, seed_file: seedFile } });
        });
        if (started) follow(started.id, f.name);
      });
      clear(errors,
        notice(p.leaves_machine ? 'warn' : 'info', h('strong', {}, 'You are about to build '),
          `${f.items} item${f.items === 1 ? '' : 's'} with ${p.label}, model ${f.model}. `,
          p.leaves_machine
            ? 'The invented examples and your instruction will be sent to that service. Real data must never be in them.'
            : 'Nothing leaves this computer.'),
        h('div', { class: 'inline' }, yes,
          h('button', { class: 'button secondary', onclick: () => clear(errors) }, 'Cancel')));
    }

    clear(work, h('section', { class: 'panel' }, h('h2', {}, 'Build a new pool'),
      field('Pool name', name, 'Letters, digits, - and _. You pick this name later in Settings, for a text column.'),
      field('Service', provider, 'Only approved services are offered, and only those whose key is set.', 'pool_provider'),
      field('Model', model, null), modelNote, modelHelp,
      field('How many items', items, `Start with ${data.limits.default_items} to check it works. The most allowed is ${data.limits.max_items}.`),
      field('What to write', instruction, 'Describe the kind of text. Vary the topic and tone.'),
      field('Seed examples', seedChoice, 'A few invented examples that show the style you want.'),
      typed, errors, go));
    work.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  // --- following a build --------------------------------------------------------------

  function follow(runId, poolName) {
    const log = h('pre', { class: 'log', tabindex: 0, 'aria-label': 'Build output' });
    const head = h('div', {});
    const cancel = h('button', { class: 'button danger' }, 'Cancel');
    cancel.addEventListener('click', () => api(`/api/runs/${runId}/cancel`, { method: 'POST' }));
    clear(work, h('section', { class: 'panel' }, h('h2', {}, `Building ${poolName}`), head, log));
    let next = 0;
    let timer;
    stopPolling = () => clearTimeout(timer);
    const poll = async () => {
      let r;
      try { r = await api(`/api/runs/${runId}?after=${next}`); } catch (err) { clear(head, notice('error', err.message)); return; }
      if (r.lines.length) log.append(document.createTextNode(`${r.lines.join('\n')}\n`));
      next = r.next;
      const running = r.status === 'running' || r.status === 'cancelling';
      if (running) {
        clear(head, notice('info', h('span', { class: 'spinner' }), 'Building... this can take a minute.'),
          r.status === 'running' ? cancel : null);
        timer = setTimeout(poll, 800);
        return;
      }
      if (r.status === 'succeeded') {
        clear(head, notice('ok', 'Built. It cannot be used until you read the samples and approve it.'),
          h('button', { class: 'button', onclick: reload }, 'Go to my pools'));
      } else {
        clear(head, notice('error', `The build did not finish (${r.status}). The output below says why.`),
          h('button', { class: 'button secondary', onclick: reload }, 'Back'));
      }
    };
    poll();
  }

  // --- reading and approving ----------------------------------------------------------

  async function review(pool) {
    const url = `${base}/${pool.id}`;
    const list = h('ol', { class: 'samples' });
    const status = h('p', { class: 'muted' });
    const more = h('button', { class: 'button secondary' }, 'Show the next 20');
    const confirmRead = h('input', { type: 'checkbox' });
    const note = h('input', { type: 'text', maxlength: 300, placeholder: 'Optional note, for example "read 20 samples"' });
    const approve = h('button', { class: 'button', disabled: true }, 'Approve this pool');
    const errors = h('div', { 'aria-live': 'polite' });
    let offset = 0;
    let seen = 0;
    let mustSee = 0;
    let total = 0;

    const refresh = () => {
      status.textContent = `You have read ${seen} of ${total} items. Approval needs at least ${mustSee}.`;
      more.hidden = offset >= total;
      approve.disabled = !(seen >= mustSee && confirmRead.checked);
    };
    const loadPage = async () => {
      const page = await api(`${url}/samples?offset=${offset}&limit=20`);
      total = page.total; mustSee = page.must_see; seen = page.seen;
      page.items.forEach((text) => list.append(h('li', {}, text)));
      offset += page.items.length;
      refresh();
    };
    more.addEventListener('click', () => busy(more, errors, loadPage));
    confirmRead.addEventListener('change', refresh);
    approve.addEventListener('click', async () => {
      const done = await busy(approve, errors, () => api(`${url}/approve`, { method: 'POST',
        json: { confirm_read: confirmRead.checked, note: note.value } }));
      if (done) { await reload(); }
    });

    clear(work, h('section', { class: 'panel' },
      h('h2', {}, `Read ${pool.name}`, tip('pool_review')),
      notice('warn', h('strong', {}, 'Read these carefully. '),
        'The automatic checks only catch what is on the blocked list. Look for anything that could be a real person, ',
        'client, company, matter, address or number, and for text that does not read as realistic.'),
      list, status, more,
      pool.approved ? notice('ok', `Approved by ${pool.approved_by}.`) : h('div', {},
        h('label', { class: 'check' }, confirmRead,
          ' I read these samples and found nothing real or inappropriate in them.'),
        field('Note', note, null), approve),
      errors));
    try { await loadPage(); } catch (err) { clear(errors, notice('error', err.message)); }
    work.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  return () => stopPolling();
}
