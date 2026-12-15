// Run: node demo/test_career_form_browser.mjs — shipped CDP flow against two ephemeral HTTP fixtures.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { once } from 'node:events';
import fs from 'node:fs/promises';
import { createServer } from 'node:http';
import path from 'node:path';

const html = await fs.readFile(new URL('./career.html', import.meta.url));
const driver = await fs.readFile(new URL('./career_browser.mjs', import.meta.url), 'utf8');
const questions = ['我们把本次销售演练叫作青禾七号。请只回复这个代号。', '刚才约定的代号是什么？只回复代号。'];
const name = '销售顾问小禾';
const proof = { employee: 'A-sales', display_name: name, device: 'fixture-device', profile: 'd'.repeat(64), ssh_verified: true, heartbeat: true };
const departure = { ...proof, agent_stopped: true, workspace_removed: true, install_removed: true, device_revoked: true, history_preserved: true };
const config = { name, capability: 'weekly', server: 'wsl-local' };
const endpoint = '/api/conversations/fixture-dm/messages';
const rows = [], writes = [], stateReads = [], requests = [];
let imOrigin;
let state = { phase: 'draft', revision: 0, config: { ...config, name: '销售数字员工', server: '' },
  mode: 'real', stage: '等待配置', error: null, chat_url: null, history_url: null, servers: [{ id: 'wsl-local', label: '本机 WSL', enabled: true }] };
const send = (res, status, data) => {
  res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
  res.end(JSON.stringify(data));
};
async function body(req) { let raw = ''; for await (const chunk of req) raw += chunk; return JSON.parse(raw); }
const admin = createServer(async (req, res) => {
  requests.push(['admin', req.method, req.url]);
  if (req.method === 'GET' && req.url === '/') {
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' }); return res.end(html);
  }
  if (req.method === 'GET' && req.url === '/api/state') { stateReads.push(state.phase); return send(res, 200, state); }
  if (req.method === 'GET' && req.url === '/im/start' && state.phase === 'online') {
    res.writeHead(302, { Location: imOrigin + '/' }); return res.end();
  }
  if (req.method !== 'POST') return send(res, 404, {});
  const cmd = await body(req);
  writes.push([req.url, cmd]);
  if (cmd.revision !== state.revision) return send(res, 409, {});
  if (req.url === '/api/save' && state.phase === 'draft') {
    state = { ...state, phase: 'saved', revision: 1, config: cmd.config };
    return send(res, 200, state);
  }
  if (req.url === '/api/onboard' && state.phase === 'saved') {
    state = { ...state, phase: 'online', chat_url: '/im/start', proof };
    return send(res, 202, state);
  }
  if (req.url === '/api/offboard' && state.phase === 'online' && cmd.confirm === true && cmd.profile === proof.profile && cmd.device === proof.device) {
    state = { ...state, phase: 'offboarding', chat_url: null };
    setTimeout(() => { state = { ...state, phase: 'departed', history_url: '/im/history', departure }; }, 100);
    return send(res, 202, state);
  }
  return send(res, 409, {});
});
// This minimal IM renderer uses the same composer and quote landmarks; no real IM or model is connected.
const imPage = `<!doctype html><meta charset="utf-8"><style>.cursor-pointer { padding:1rem;cursor:pointer; }</style>
  <div class="cursor-pointer grid"><b>${name}</b></div><main hidden><div id="log"></div>
  <textarea aria-label="消息撰写框"></textarea><button title="发送">发送</button></main>
  <script>
    localStorage.setItem('cumora.auth.token','synthetic');
    const read = () => fetch('${endpoint}').then(r => r.json());
    const log = document.querySelector('#log'), composer = document.querySelector('textarea');
    const render = rows => log.replaceChildren(...rows.map(m => {
      const row = document.createElement('div'); row.dataset.msgId = m.id;
      if (m.quoted) { const quote = document.createElement('button'); quote.title = '跳转到原消息'; quote.textContent = m.quoted.body; row.append(quote); }
      const text = document.createElement('p'); text.textContent = m.body; row.append(text); return row;
    }));
    fetch('/api/auth/me').then(r => r.json());
    document.querySelector('.cursor-pointer').onclick = async () => { render(await read()); document.querySelector('main').hidden = false; };
    document.querySelector('[title=发送]').onclick = async () => {
      const body = composer.value; composer.value = '';
      const res = await fetch('${endpoint}', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({body})});
      if (res.ok) { await res.json(); render(await read()); }
    };
  </script>`;
const im = createServer(async (req, res) => {
  requests.push(['im', req.method, req.url]);
  if (req.url === '/' && req.method === 'GET') {
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' }); return res.end(imPage);
  }
  if (req.url === '/api/auth/me') return send(res, 200, { user: { id: 'A-backup' }, companies: [{ id: 'A', role: 'member' }] });
  if (req.url === '/api/participants') return send(res, 200, [{ id: 'A-sales', name }]);
  if (req.url === '/api/conversations') return send(res, 200, [{ kind: 'direct', id: 'fixture-dm', members: ['A-backup', 'A-sales'] }]);
  if (req.url === endpoint && req.method === 'GET') return send(res, 200, rows);
  if (req.url === endpoint && req.method === 'POST') {
    const input = await body(req), i = rows.length / 2;
    writes.push([req.url, input]);
    if (i >= questions.length || input.body !== questions[i]) return send(res, 400, {});
    const id = `m-question-${i + 1}`;
    rows.push({ id, authorId: 'A-backup', body: input.body }, { id: `m-reply-${i + 1}`, authorId: 'A-sales',
      body: '青禾七号', quotedMessageId: id, quoted: { body: input.body } });
    return send(res, 202, { id });
  }
  return send(res, 404, {});
});

const scratch = process.env.CAREER_SCRATCH || path.join(process.env.LOCALAPPDATA, 'hermes', 'cache', 'scratch');
const dir = await fs.mkdtemp(path.join(scratch, 'career-browser-fixture-'));
try {
  for (const server of [im, admin]) { server.listen(0, '127.0.0.1'); await once(server, 'listening'); }
  const imOriginPort = im.address().port, adminPort = admin.address().port;
  imOrigin = `http://127.0.0.1:${imOriginPort}`;
  assert([adminPort, imOriginPort].every(port => port < 18473 || port > 18478));
  // Rebind only the port table in the disposable test process; the supported CLI keeps the fixed ports.
  const productionPorts = /^const ports = .*;$/m;
  assert.match(driver, productionPorts);
  const seat = [adminPort, imOriginPort];
  const source = driver.replace(productionPorts, `const ports = ${JSON.stringify({ ready: seat, rehearse: seat })};`);
  async function run(mode) {
    const out = path.join(dir, mode);
    const child = spawn(process.execPath, ['--input-type=module', '-', mode, out], { stdio: ['pipe', 'inherit', 'inherit'] });
    child.stdin.end(source);
    const [code] = await once(child, 'exit');
    const receipt = JSON.parse(await fs.readFile(path.join(out, 'browser.json'), 'utf8'));
    assert.equal(code, 0, `browser mode ${mode}: ${JSON.stringify({ receipt, requests })}`);
    return receipt;
  }
  const ready = await run('ready');
  assert.equal(ready.pass, true);
  assert.deepEqual(ready.turns, []);
  assert.equal(ready.offboard_posts, 0);
  assert.deepEqual(writes, []);
  assert.deepEqual(stateReads, ['draft']);

  state = { ...state, mode: 'rehearsal' };
  const rehearsal = await run('rehearse');
  const digest = createHash('sha256').update('青禾七号', 'utf8').digest('hex');
  assert.equal(rehearsal.pass, true);
  assert.equal(rehearsal.offboard_posts, 1);
  assert.deepEqual(rehearsal.turns, [1, 2].map(i => ({ origin: `m-question-${i}`, reply: `m-reply-${i}`, reply_sha256: digest })));
  assert.deepEqual(writes, [ ['/api/save', { revision: 0, config }], ['/api/onboard', { revision: 1 }],
    ...questions.map(body => [endpoint, { body }]), ['/api/offboard', { revision: 1, profile: proof.profile, device: proof.device, confirm: true }] ]);
  assert.equal(stateReads.filter(p => p === 'online').length, 2); // re-entry and cancellation refresh
  assert.equal(stateReads.filter(p => p === 'departed').length, 2); // polling and fresh reload
  console.log('PASS career browser fixture: ready read-only, two bound turns, cancel/readback, one offboard, departed/reload');
} finally {
  for (const server of [admin, im]) { server.closeAllConnections(); if (server.listening) await new Promise(resolve => server.close(resolve)); }
  await fs.rm(dir, { recursive: true, force: true, maxRetries: 8, retryDelay: 150 });
}
