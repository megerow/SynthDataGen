// Plain-language help: the usual path, the questions people ask most, and a glossary.
import { api, clear, h } from './util.js';
import { highlight, openLink } from './assistutil.js';
import { TERMS } from './glossary.js';

const WORDS = [
  ['project', 'Project'], ['config', 'Configuration'], ['seed', 'Seed'], ['preset', 'Preset'],
  ['volumes', 'Row counts'], ['generator', 'Generator'], ['automatic', 'Automatic'],
  ['null_rate', 'Null rate'], ['distribution', 'Distribution'], ['edge_cases', 'Edge cases'],
  ['rule', 'Rule'], ['parent', 'Parent row'], ['draft', 'Draft'], ['preview', 'Preview'],
  ['pool', 'Text pool'], ['check_leak', 'Leak check'], ['safety', 'Safety settings'],
];

// Search the user guide: the same ranking every time, no AI. A result can open the screen it describes
// (when a project is open) and can show its section of the guide right here.
function searchPanel(query, project) {
  const input = h('input', { type: 'search', 'aria-label': 'Search the guide', value: query, autocomplete: 'off',
    placeholder: 'For example: how do I skip a table when loading' });
  const results = h('div', { 'aria-live': 'polite' });
  async function run() {
    const q = input.value.trim();
    clear(results);
    if (!q) return;
    clear(results, h('p', { class: 'muted' }, 'Searching…'));
    try {
      const found = await api(`/api/assist/search?q=${encodeURIComponent(q)}&limit=6`);
      if (!found.results.length) {
        clear(results, h('p', { class: 'muted' }, 'Nothing in the guide matches. Try other words, or browse the questions below.'));
        return;
      }
      clear(results, h('p', { class: 'muted' }, `${found.results.length} section${found.results.length === 1 ? '' : 's'} found`),
        found.results.map((r) => resultCard(r, project)));
    } catch (err) {
      clear(results, h('p', { class: 'text-danger' }, err.message));
    }
  }
  input.addEventListener('keydown', (event) => { if (event.key === 'Enter') run(); });
  const panel = h('section', { class: 'panel' }, h('h2', {}, 'Search the guide'),
    h('div', { class: 'inline flush' }, input, h('button', { class: 'button', onclick: run }, 'Search')), results);
  if (query) run();
  return panel;
}

function resultCard(r, project) {
  const body = h('div', { class: 'section-text', hidden: true });
  const toggle = h('button', { class: 'button secondary', 'aria-expanded': 'false', onclick: async () => {
    if (!body.hidden) { body.hidden = true; toggle.textContent = 'Read the section'; toggle.setAttribute('aria-expanded', 'false'); return; }
    if (!body.childNodes.length) {
      try { clear(body, (await api(`/api/assist/sections/${encodeURIComponent(r.id)}`)).text); } catch (err) { clear(body, err.message); }
    }
    body.hidden = false; toggle.textContent = 'Hide the section'; toggle.setAttribute('aria-expanded', 'true');
  } }, 'Read the section');
  return h('div', { class: 'result' },
    h('div', { class: 'crumb' }, `Guide › ${r.crumb}`),
    h('h3', {}, r.title.replace(/`/g, '')),
    h('p', {}, highlight(r.snippet, r.terms)),
    h('div', { class: 'inline tight' }, openLink(r.route, project), toggle), body);
}

export function helpScreen(root, query = '', project = null) {
  const section = (title, ...body) => h('section', { class: 'panel' }, h('h2', {}, title), body);
  const qa = (q, ...a) => h('details', {}, h('summary', {}, q), h('div', { class: 'p-3' }, a));
  clear(root,
    h('h1', {}, 'How this works'),
    searchPanel(query, project),
    h('p', {}, 'Looking for a way to fill a column? See the ', h('a', { href: '#/generators' }, 'Generator reference'),
      ': every generator, what it is for, and an example.'),
    section('What this tool makes',
      h('p', {}, 'Fully fictional test data that fits your database schema. Nothing is copied ',
        'from real clients, matters or people, and a run with the same seed gives the same data every time.')),
    section('The usual path',
      h('ol', {},
        h('li', {}, h('strong', {}, 'Projects: '), 'import a DDL file once for each scenario (billing, patents...), or open one that is already there.'),
        h('li', {}, h('strong', {}, 'Settings: '), 'change row counts, how each column is filled, and the shapes of numbers.'),
        h('li', {}, h('strong', {}, 'Rules: '), 'say what must always be true, within a row or between tables, and test it.'),
        h('li', {}, h('strong', {}, 'Preview: '), 'look at a small sample and the checks. Sort, search, re-sample, and download it as Excel.'),
        h('li', {}, h('strong', {}, 'Run: '), 'create the full set as Excel/CSV files, or load a local SQLite file or an approved sandbox SQL Server.'),
        h('li', {}, h('strong', {}, 'My changes: '), 'your edits are your own draft. Export them for review; the owner adopts them.'))),
    section('Common questions',
      qa('How do I get the data into Excel?',
        h('p', {}, h('strong', {}, 'Quick look: '), 'Preview tab, build a preview, then click ', h('strong', {}, 'Download as Excel'),
          '. You get one workbook with a sheet per table. Large configs are refused for preview, so choose a smaller size.'),
        h('p', {}, h('strong', {}, 'Full size: '), 'Run tab, choose ', h('strong', {}, 'Create files'),
          ', tick ', h('strong', {}, 'Excel workbook'), ', click Start. When it finishes the file is listed under Results. ',
          'Excel holds about a million rows per sheet; for bigger tables use CSV.')),
      qa('How do I make AI-written text for a long text column?', h('p', {}, 'Open the ', h('strong', {}, 'Text pools'),
        ' tab. Build a pool with an approved service (start with 5 items), read the samples, and approve it. Then, in Settings, ',
        'give the column the text generator with mode pool and choose your pool. The service’s key is set in your Windows environment, never typed here.')),
      qa('How do I put real-looking files in a file (VARBINARY) column?', h('p', {}, 'Settings, Columns: choose the ',
        h('strong', {}, 'sample_file'), ' generator, tick the file types you want, and set ', h('strong', {}, 'follow'),
        ' to the file-name column so a .pdf name always holds a PDF. The ', h('a', { href: '#/samples' }, 'Samples'),
        ' page shows what is available. The preview shows the type and size, and a database load stores the real file.')),
      qa('Can a project have its own sample files?', h('p', {}, 'Yes. Open the project’s ', h('strong', {}, 'Samples'),
        ' tab and add a fictional file (anyone on the project can). Give it tags if you like. Then, in Settings, tick a tag ',
        '(or ', h('strong', {}, 'project'), ' for this project’s own files) on the sample_file column so it uses only those files.')),
      qa('A load says a table is not empty. What can I do?', h('p', {}, 'Either empty it yourself, or (if the owner has allowed it) use ',
        h('strong', {}, 'Empty these tables first'), ' on the Run tab: choose “The tables already exist”, tick it, click Show the plan, ',
        'and type the database name. Nothing is emptied without that. To leave a table alone, tick it under ',
        h('strong', {}, 'Tables to skip'), ' (or save the choice in Settings > Loading).')),
      qa('The Model list on Text pools is empty or says it could not list models. What now?', h('p', {},
        'Choose ', h('strong', {}, 'Other…'), ' and type the model name, or click ', h('strong', {}, 'Refresh list'), '. The Claude list needs your key ',
        'set where the app runs (in Docker, start the container with -e ANTHROPIC_API_KEY). Azure OpenAI shows the deployment names the owner listed; ',
        'type yours if it is not there. A build is never blocked by the list.')),
      qa('A child table’s ids do not match its parent table. How do I link them?', h('p', {}, 'If the database does not state the link as a foreign key, ',
        'open Settings > ', h('strong', {}, 'Relationships'), ' and add it: choose the child table and column, the parent table and column, then ',
        h('strong', {}, 'Add link'), '. The parent table is then generated first and every child row gets a real parent, and the child column is set to the foreign_key generator with no empty values for you. It only affects the generated data; ',
        'nothing is added to the database or to the exported schema script.')),
      qa('How can I see how my tables are connected?', h('p', {}, 'Open the project’s ', h('strong', {}, 'Diagram'),
        ' tab. It draws every table as a box and every link as a line, using the schema’s own keys and the links in ',
        'Settings > Relationships (including your unsaved changes; links you declared are dashed). For a big project pick one schema, or one table and its neighbours. ',
        'You can copy the Mermaid text, or download it as a .mmd, SVG or PNG file. Only table and column names are used, never data.')),
      qa('How do I get a data dictionary, a data model or an ontology for a project?', h('p', {}, 'Open the project’s ', h('strong', {}, 'Documentation'),
        ' tab. Type a short fictional description for the tables and columns you want to explain (saved to your own draft), then download the data dictionary as CSV or Excel, ',
        'the data model document as Markdown, a web page or a PDF, a draft ontology as Turtle, or a schema pack to give an LLM that writes SQL. ',
        'Only names, keys and settings are used, never data; the ontology is a draft to be reviewed by a person.')),
      qa('Which generator should I use for a column, and how do I set it up?', h('p', {},
        'Open the ', h('a', { href: '#/generators' }, 'Generator reference'), ': each generator says what it is for, what it needs and shows an example, ',
        'and you can filter by the column’s type. In ', h('strong', {}, 'Settings > Columns'), ' the same note and example appear under the dropdown; ',
        'click ', h('strong', {}, 'Use this example'), ' to start from it in your draft, then change the values.')),
      qa('How do I find a feature, or get a suggestion for what to do next?', h('p', {},
        'Type in the ', h('strong', {}, 'Search the guide'), ' box at the top of any page. On a project’s ', h('strong', {}, 'Overview'),
        ' tab, the ', h('strong', {}, 'Suggestions'), ' panel lists what to do next. If the owner has turned on the AI assistant, an ',
        h('strong', {}, 'Ask'), ' button at the top right opens a panel where you can ask in plain words.')),
      qa('What does the assistant send, and can it change my settings?', h('p', {},
        'It sends your question, matching help text, the names of your tables and columns, what the tool noticed, your settings and check messages, with paths, ',
        'servers and user names hidden. Never generated data, samples or pool text. Do not paste real client data: the conversation is kept in this browser ',
        'until you click Clear. It cannot change anything: a change it proposes is only shown, and happens only when you click ',
        h('strong', {}, 'Apply to my draft'), '.')),
      qa('How do I move a project to someone else, or back it up?', h('p', {}, 'Open the project and use ',
        h('strong', {}, 'Export this project'), ' on the Overview tab to download one file. The other person uses ',
        h('strong', {}, 'Import a project file'), ' on the Projects page. It checks everything first and creates a new project; ',
        'it never overwrites one. Drafts, run output and denylist files are never included, and text pools must be approved again.')),
      qa('Where do my files go?', h('p', {}, 'Into your project folder under runs. The Run and History tabs list each run’s files with download links.')),
      qa('How do I delete a project?', h('p', {}, 'Open the project, stay on Overview, and scroll to ',
        h('strong', {}, 'Delete this project'), '. You type its name to confirm, and the app shows whose drafts and runs go with it. ',
        'Nothing is erased: the project moves to a .trash folder in your workspace, and the owner can move it back.')),
      qa('How do I make file names, and choose the extension?', h('p', {}, 'In Settings, Columns, pick the ',
        h('strong', {}, 'filename'), ' generator for the column. Set ', h('strong', {}, 'extension'),
        ' (for example pdf) for one file type, or ', h('strong', {}, 'extensions'),
        ' (for example [\"pdf\", \"docx\"]) to mix them. The pattern generator also works: Doc-{n:06d}.pdf, where {n} is the row number.')),
      qa('Can I change the tables or columns?', h('p', {}, 'No. The table definitions (DDL) are locked. If the schema changes, import the new DDL as a new project, or ask the tool owner.')),
      qa('Why was my run refused?', h('p', {}, 'Every dataset is checked before anything is written. A rule, a missing link, or the leak check can stop it; ',
        'the message says which. A leak-check stop means a generated value matched a blocked pattern; the data was not written. Change the generator, never the safety list.')),
      qa('Who else can see my changes?', h('p', {}, 'Nobody. Changes are saved as your private draft until a named approver adopts them (open Review, or export them and send them to an approver).')),
      qa('Why can I not load into SQL Server?', h('p', {}, 'Only servers on a locked, permitted list can be loaded. See the Safety page for the list on this installation.'))),
    section('Words used in this app',
      h('dl', { class: 'glossary' }, WORDS.flatMap(([key, label]) => [h('dt', {}, label), h('dd', {}, TERMS[key])]))),
    section('What you cannot change here',
      h('p', {}, 'The table definitions (DDL) and the safety settings are locked. They are set when the tool is installed.')));
}
