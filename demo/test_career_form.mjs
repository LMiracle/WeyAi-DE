// Run: node demo/test_career_form.mjs — disposable loopback fixture, installed Chrome, no live services.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs/promises';
import http from 'node:http';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';

const example = { id: 'cloud-example', label: '云端服务器示例', enabled: false };
const servers = [{ id: 'wsl-local', label: '本机 WSL', enabled: true }, example];
const base = () => ({ phase: 'draft', revision: 7, config: { name: '销售数字员工', server: '', capability: 'weekly' },
  servers, stage: '等待填写', error: null, chat_url: null, proof: null, mode: 'real' });
const proof = { display_name: '销售顾问小禾', employee: 'A-sales', device: 'fixture-device', profile: 'a'.repeat(64), ssh_verified: true, heartbeat: true };
const departure = { agent_stopped: true, workspace_removed: true, install_removed: true, device_revoked: true, history_preserved: true };
const html = await fs.readFile(new URL(process.argv.includes('--baseline') ? './onboard.html' : './career.html', import.meta.url));
let state = base(), calls = [];
const postCalls = () => calls.filter(r => r.body);
function json(res, status, value) { res.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }); res.end(JSON.stringify(value)); }
const server = http.createServer(async (req, res) => {
  if (req.method === 'GET' && req.url === '/') {
    res.setHeader('Content-Type', 'text/html; charset=utf-8');
    res.setHeader('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; form-action 'none'");
    return res.end(html);
  }
  if (req.method === 'GET' && req.url === '/api/state') { calls.push({ target: req.url }); return json(res, 200, state); }
  if (req.method !== 'POST' || req.url !== '/api/offboard') return json(res, 404, {});
  let raw = '';
  for await (const chunk of req) raw += chunk;
  const body = JSON.parse(raw);
  calls.push({ target: req.url, body });
  if (req.headers.origin !== origin || req.headers['sec-fetch-site'] !== 'same-origin' || req.headers['content-type'] !== 'application/json') {
    return json(res, 403, { error: 'ORIGIN_DENIED' });
  }
  if (body.revision !== state.revision || body.profile !== state.proof?.profile || body.device !== state.proof?.device) {
    return json(res, 409, { error: 'DEPLOYMENT_CHANGED' });
  }
  if (state.phase !== 'online' || body.confirm !== true) return json(res, 422, { error: 'CONFIRM_REQUIRED' });
  state = { ...state, phase: 'offboarding', stage: '正在撤销设备（夹具）', chat_url: null };
  return json(res, 202, state);
});
server.listen(0, '127.0.0.1');
await once(server, 'listening');
const origin = `http://127.0.0.1:${server.address().port}`;
const scratch = process.env.CAREER_SCRATCH || (process.platform === 'win32'
  ? path.join(process.env.LOCALAPPDATA, 'hermes', 'cache', 'scratch') : process.env.TMPDIR || process.env.TEMP);
const profile = await fs.mkdtemp(path.join(scratch, 'career-form-'));
const exe = process.env.CHROME_PATH || path.join(process.env.ProgramFiles, 'Google/Chrome/Application/chrome.exe');
const chrome = spawn(exe, ['--headless=new', '--remote-debugging-pipe', '--no-first-run', '--disable-background-networking', '--disable-component-update', '--disable-sync', '--disable-extensions', '--disable-breakpad', '--disable-crash-reporter', '--no-proxy-server', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1', `--user-data-dir=${profile}`, 'about:blank'], { stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe'], windowsHide: true });
const exit = once(chrome, 'exit').catch(() => {});
let session, seq = 0, buf = '';
const pending = new Map(), exceptions = [];
chrome.stdio[3].on('error', () => {});
chrome.stdio[4].setEncoding('utf8').on('data', chunk => {
  buf += chunk;
  for (let end; (end = buf.indexOf('\0')) >= 0;) {
    const raw = buf.slice(0, end); buf = buf.slice(end + 1);
    if (!raw) continue;
    const msg = JSON.parse(raw), resolve = pending.get(msg.id);
    if (resolve) resolve(msg);
    if (msg.method === 'Runtime.exceptionThrown') exceptions.push(msg.params.exceptionDetails.text);
  }
});
chrome.on('error', err => { for (const resolve of pending.values()) resolve({ error: err }); });
function cmd(method, params = {}, sessionId = session) {
  return new Promise((resolve, reject) => {
    const id = ++seq;
    const timer = setTimeout(() => { pending.delete(id); reject(new Error(`CDP timeout: ${method}`)); }, 6000);
    pending.set(id, msg => {
      clearTimeout(timer); pending.delete(id);
      if (msg.error) reject(new Error(`${method}: ${msg.error.message}`)); else resolve(msg.result);
    });
    chrome.stdio[3].write(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }) + '\0');
  });
}
async function js(expression) {
  const result = await cmd('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || 'Page eval failed');
  return result.result.value;
}
async function until(label, predicate) {
  const end = Date.now() + 7000;
  while (Date.now() < end) { if (await predicate()) return; await sleep(35); }
  throw new Error(`Timed out: ${label}`);
}
const el = sel => `document.querySelector(${JSON.stringify(sel)})`;
const disabled = sel => js(`${el(sel)}?.matches(':disabled')`);
const visible = sel => js(`!!${el(sel)}?.getClientRects().length`);
const hasText = text => js(`document.body?.innerText.includes(${JSON.stringify(text)})`);
const shows = text => until(text, () => hasText(text));
async function pointer(sel, clicks = 1) {
  const p = await js(`(() => { const e = ${el(sel)}; e.scrollIntoView({block:'center'}); const r=e.getBoundingClientRect(); return {x:r.x+r.width/2,y:r.y+r.height/2}; })()`);
  for (let clickCount = 1; clickCount <= clicks; clickCount++) {
    for (const type of ['mousePressed', 'mouseReleased']) await cmd('Input.dispatchMouseEvent', { type, button: 'left', clickCount, ...p });
  }
}
async function key(key, windowsVirtualKeyCode) {
  for (const type of ['rawKeyDown', 'keyUp']) await cmd('Input.dispatchKeyEvent', { type, key, windowsVirtualKeyCode });
}
async function reread() { return (await fetch(origin + '/api/state')).json(); }
async function viewport(width, height) { await cmd('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false }); }
async function fits() { assert.equal(await js('document.documentElement.scrollWidth <= innerWidth'), true); }

try {
  const { targetId } = await cmd('Target.createTarget', { url: 'about:blank' }, null);
  ({ sessionId: session } = await cmd('Target.attachToTarget', { targetId, flatten: true }, null));
  await cmd('Page.enable'); await cmd('Runtime.enable'); await cmd('Page.bringToFront');
  await viewport(1440, 900);

  await cmd('Page.navigate', { url: origin });
  await shows('等待填写');
  assert.equal(await visible('#offboard'), false);
  assert.equal(await visible('#chat'), false);
  assert.deepEqual(postCalls(), []);

  state = { ...state, phase: 'online', stage: '部署检查完成', chat_url: '/im/start', proof };
  await pointer('#refresh');
  await shows('部署检查完成');
  await until('online action available', () => visible('#offboard'));
  for (const text of ['自由文本', '本次私聊', '有限上下文', '真实模型', '不设本地总次数', '岗位边界', '聊天历史']) await shows(text);
  assert.equal(await visible('#chat'), true);
  await viewport(375, 812); await fits();
  await pointer('#offboard');
  await until('custom confirmation visible', () => visible('#offboard-dialog[open]'));
  await fits();
  for (const text of ['停止', '撤销', '工作区', '保留']) await shows(text);
  assert.equal(await js('document.activeElement.id'), 'offboard-cancel');
  assert.deepEqual(postCalls(), []);
  await pointer('#offboard-cancel');
  assert.equal(await visible('#offboard-dialog'), false);
  assert.equal(await visible('#chat'), true);
  assert.equal((await reread()).phase, 'online');
  assert.deepEqual(postCalls(), []);
  await pointer('#offboard'); await key('Escape', 27);
  assert.equal(await visible('#offboard-dialog'), false);
  assert.deepEqual(postCalls(), []);

  // Change the deployment after the operator has seen the confirmation.
  await viewport(1440, 900); await pointer('#offboard');
  state = { ...state, proof: { ...proof, device: 'fixture-device-2' }, revision: 8 };
  await pointer('#offboard-confirm');
  await shows('DEPLOYMENT_CHANGED');
  assert.equal(await visible('#offboard'), false);
  assert.equal(await visible('#chat'), false);
  assert.equal((await reread()).phase, 'online');
  const command = (revision, device) => ({ target: '/api/offboard', body: { revision, device, profile: proof.profile, confirm: true } });
  assert.deepEqual(postCalls(), [command(7, proof.device)]);
  await pointer('#refresh'); await shows('fixture-device-2');
  await pointer('#offboard'); await shows('fixture-device-2');
  await pointer('#offboard-confirm', 2); await shows('正在撤销设备（夹具）');
  assert.deepEqual(postCalls(), [command(7, proof.device), command(8, 'fixture-device-2')]);
  assert.equal(await visible('#chat'), false);
  assert.equal(await visible('#offboard'), false);
  const reads = calls.length;
  await until('offboarding is polled', () => calls.length > reads);

  state = { ...state, phase: 'departed', stage: '已完成离职（夹具）', history_url: '/im/history', departure };
  await shows('已完成离职（夹具）');
  await until('history entry visible', () => visible('#history[href="/im/history"]'));
  for (const field of Object.keys(departure)) assert.equal(await visible(`#departure-${field}`), true);
  const beforeReload = calls.length;
  await cmd('Page.reload', { ignoreCache: true });
  await until('departed GET after reload', async () => calls.length > beforeReload && await visible('#history[href="/im/history"]'));
  assert.deepEqual((await reread()).departure, departure);
  assert.equal(await visible('#chat'), false);
  assert.equal(await visible('#offboard'), false);
  assert.equal(await disabled('#onboard'), true);
  assert.deepEqual(postCalls(), [command(7, proof.device), command(8, 'fixture-device-2')]);
  assert.deepEqual(exceptions, []);
  console.log('PASS career form: permission copy, cancel and Escape without POST, stale proof refusal, single confirmed write, polling and reload');
} finally {
  await cmd('Browser.close', {}, null).catch(() => {});
  await Promise.race([exit, sleep(2000)]);
  if (chrome.exitCode === null && chrome.signalCode === null) { chrome.kill(); await exit; }
  server.closeAllConnections(); await new Promise(resolve => server.close(resolve));
  await fs.rm(profile, { recursive: true, force: true, maxRetries: 8, retryDelay: 150 });
}
