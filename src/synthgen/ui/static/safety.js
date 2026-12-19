// The Safety screen: read-only. These settings come from the deployment and cannot be changed.
import { api, clear, h, intro, tip } from './util.js';

export async function safetyScreen(root) {
  const s = await api('/api/safety');
  const row = (label, value, explain) => h('tr', {}, h('th', {}, label),
    h('td', {}, value, h('div', { class: 'help' }, explain)));
  const list = (items) => (items.length ? items.join(', ') : 'none configured');
  clear(root,
    h('h1', {}, 'Safety settings', tip('safety')),
    intro(h('strong', {}, 'Read-only. '), s.note, ' This page only shows what is in force, so you can check ',
      'that this installation is set up the way you expect. It never shows the blocked terms themselves.'),
    h('div', { class: 'panel' }, h('table', { class: 'table kv align-middle' }, h('tbody', {},
      row('Leak check entries', `${s.denylist_entries} (fingerprint ${s.denylist_fingerprint})`,
        'Terms and patterns the firm blocks. Every generated value is scanned against them, and a match stops the run. The fingerprint changes whenever the list does.'),
      row('Settings source', s.using_default_safety_directory
        ? 'Built-in defaults (no deployment safety folder set)' : 'Deployment safety folder',
      'Built-in defaults are for trials. A real installation points to a controlled safety folder.'),
      row('Denylist files', list(s.denylist_files), 'The files the blocked list was read from.'),
      row('SQL Servers that may be loaded', list(s.allowed_sql_servers),
        'Loading is only possible into servers named here. If it says "none configured", loading into SQL Server is switched off.'),
      row('Windows sign-in', h('span', {}, s.windows_login_allowed ? (s.in_docker ? 'allowed, but not available in Docker' : 'allowed') : 'not allowed'),
        s.windows_login_allowed
          ? (s.in_docker ? 'The settings allow it, but this copy runs in Docker, which has no Windows account. Run the app on your Windows machine to use it.'
            : 'Loading may sign in as the Windows account you are logged in with, like SSMS Windows Authentication.')
          : 'Can only be switched on by the owner in the locked settings.'),
      row('Emptying tables before a load', h('span', {}, s.empty_tables_allowed ? 'allowed' : 'not allowed'),
        s.empty_tables_allowed
          ? 'A load may delete the rows of the tables it is about to fill, after you type the target name to confirm. The tables below are never emptied.'
          : 'A load never deletes rows. Can only be switched on by the owner in the locked settings.'),
      row('Tables that are never emptied', list(s.protected_tables),
        'Even when emptying is allowed, a load never deletes from these tables.'),
      row('Servers with an unverified certificate', list(s.unverified_certificate_servers),
        'For these servers the certificate is not checked (for example a self-signed one). The connection is still encrypted.'),
      row('SQL login (user name and password)', h('span', {}, s.sql_login_allowed ? 'allowed' : 'not allowed'),
        s.sql_login_allowed
          ? 'Loading may use a SQL login read from the environment ('
            + (s.sql_login_variables_set ? 'the variables are set' : 'the variables are not set') + ').'
          : 'Loading signs in with your own Microsoft account. A SQL login can only be switched on by the owner in the locked settings.'),
      row('Local AI models allowed', list(s.allowed_local_models),
        'Only used when building text pools offline, never when generating data.'),
      row('Azure OpenAI deployments offered', list(s.azure_deployments || []),
        'Names shown in the model drop-down when building a text pool. Other names can still be typed.'),
      row('AI assistant', s.assistant && s.assistant.enabled
        ? `On: ${s.assistant.model}; may ${s.assistant.tasks.join(', ')}; ${s.assistant.max_calls_per_day} calls a day each. `
          + (s.assistant.key_set ? 'The key is set.' : 'The key is not set where the app runs.')
        : 'Off',
        'Help in the web app answered by the Claude API. Only the owner can turn it on, in the locked settings. '
        + 'It is shown your question, help text, table and column names, settings and messages, never generated data.'),
      row('Approved AI providers', list(s.approved_ai_providers),
        'The only providers that may ever build a text pool, using invented seed text only.')))),
    h('p', { class: 'muted' },
      'The leak check scans every generated value and refuses to write data that matches. ',
      'To change any of this, ask the tool owner for a new release.'));
}
