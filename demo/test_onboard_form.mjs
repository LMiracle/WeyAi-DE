// Run: node demo/test_onboard_form.mjs — disposable loopback fixture, installed Chrome, no live services.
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
const hello = '你好，销售同事，这是一条合成测试。请用一句话介绍你能做什么。';
const total = '请根据演示数据汇总本周销售，按退款日扣除。';
const region = '请根据演示数据按区域汇总本周销售，按退款日扣除。';
const html = await fs.readFile(new URL('./onboard.html', import.meta.url));
let state = base(), failure, calls = [], imVisits = 0, interrupted = 0;
const postCalls = () => calls.filter(({ body }) => body);
function reset() { state = base(); failure = undefined; calls = []; imVisits = 0; interrupted = 0; }
function json(res, status, value) { res.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }); res.end(JSON.stringify(value)); }
const server = http.createServer(async (req, res) => {
  if (req.method === 'GET' && req.url === '/') {
    res.setHeader('Content-Type', 'text/html; charset=utf-8');
    res.setHeader('Referrer-Policy', 'no-referrer');
    res.setHeader('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'");
    return res.end(html);
  }
  if (req.method === 'GET' && req.url === '/im/start' && req.headers['sec-fetch-site'] === 'same-origin' &&
      req.headers['sec-fetch-mode'] === 'navigate' && req.headers['sec-fetch-dest'] === 'document') { imVisits++; return res.end('Fixture destination only'); }
  if (req.method === 'GET' && req.url === '/api/state') { calls.push({ target: req.url }); return json(res, 200, state); }
  if (req.method !== 'POST' || !['/api/save', '/api/onboard'].includes(req.url)) return json(res, 404, {});
  let raw = '';
  for await (const chunk of req) raw += chunk;
  const body = JSON.parse(raw);
  calls.push({ target: req.url, body });
  if (req.headers.origin !== origin || req.headers['sec-fetch-site'] !== 'same-origin' || req.headers['content-type'] !== 'application/json') {
    return json(res, 403, { error: 'ORIGIN_DENIED' });
  }
  await sleep(200); // Keep writes in flight during double-clicks.
  if (failure?.target === req.url) return json(res, failure.status, { error: failure.code });
  if (body.revision !== state.revision) return json(res, 409, { error: 'REVISION_CONFLICT' });
  if (req.url === '/api/save') {
    if (!(body.config?.server === 'wsl-local' && ['intro', 'weekly'].includes(body.config.capability))) return json(res, 400, { error: 'INVALID_CONFIG' });
    state = { ...state, phase: 'saved', config: body.config, stage: '配置已写入', revision: state.revision + 1 };
  } else {
    if (state.phase !== 'saved') return json(res, 409, { error: 'NOT_SAVED' });
    state = { ...state, phase: 'deploying', revision: state.revision + 1, stage: '正在检查 SSH（夹具）' };
    if (interrupted) { // Acknowledge transport, then lose the result after the write committed.
      res.writeHead(200, { 'Content-Type': 'application/json', 'Content-Length': 4096 });
      res.write('{');
      await sleep(100);
      return res.destroy();
    }
  }
  return json(res, 200, state);
});
server.listen(0, '127.0.0.1');
await once(server, 'listening');
const origin = `http://127.0.0.1:${server.address().port}`;
const scratch = process.env.ONBOARD_SCRATCH || (process.platform === 'win32'
  ? path.join(process.env.LOCALAPPDATA, 'hermes', 'cache', 'scratch') : process.env.TMPDIR || process.env.TEMP);
const profile = await fs.mkdtemp(path.join(scratch, 'onboard-form-'));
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
const value = sel => js(`${el(sel)}?.value`);
const disabled = sel => js(`${el(sel)}?.matches(':disabled')`);
const visible = sel => js(`!!${el(sel)}?.getClientRects().length`);
const hasText = text => js(`document.body?.innerText.includes(${JSON.stringify(text)})`);
const shows = text => until(text, () => hasText(text));
const ready = () => until('form loaded', async () => await disabled('#name') === false);
async function pointer(sel, clicks = 1) {
  const p = await js(`(() => { const e = ${el(sel)}; e.scrollIntoView({block:'center'}); const r=e.getBoundingClientRect(); return {x:r.x+r.width/2,y:r.y+r.height/2}; })()`);
  for (let clickCount = 1; clickCount <= clicks; clickCount++) {
    for (const type of ['mousePressed', 'mouseReleased']) await cmd('Input.dispatchMouseEvent', { type, button: 'left', clickCount, ...p });
  }
}
async function key(key, windowsVirtualKeyCode) {
  for (const type of ['rawKeyDown', 'keyUp']) await cmd('Input.dispatchKeyEvent', { type, key, windowsVirtualKeyCode });
}
async function choose(sel, end) { await js(`${el(sel)}.focus()`); await key(end ? 'End' : 'Home', end ? 35 : 36); }
async function fill(name) {
  await js(`${el('#name')}.focus(); ${el('#name')}.select()`);
  if (name) await cmd('Input.insertText', { text: name }); else await key('Backspace', 8);
}
async function open() { await cmd('Page.navigate', { url: origin }); await ready(); }
async function reread() { return (await fetch(origin + '/api/state')).json(); }
function savedSeed() { state = { ...base(), phase: 'saved', stage: '配置已写入', config: { name: '销售顾问小禾', server: 'wsl-local', capability: 'weekly' } }; }
async function screenshot(label) {
  const folder = process.env.ONBOARD_SCREENSHOTS;
  if (!folder) return;
  const shot = await cmd('Page.captureScreenshot', { format: 'png' });
  await fs.writeFile(path.join(folder, `${label}.png`), Buffer.from(shot.data, 'base64'));
}
async function viewport(width, height) { await cmd('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false }); }
async function fits() { assert.equal(await js('document.documentElement.scrollWidth <= innerWidth'), true); }

try {
  const { targetId } = await cmd('Target.createTarget', { url: 'about:blank' }, null);
  ({ sessionId: session } = await cmd('Target.attachToTarget', { targetId, flatten: true }, null));
  await cmd('Page.enable'); await cmd('Runtime.enable'); await cmd('Page.bringToFront');
  await viewport(1440, 900);

  await open();
  for (const text of ['数字员工入职台', 'A-backup', 'gpt-6.2-sol', '等待填写', hello, total, region]) await shows(text);
  assert.equal(await value('#name'), '销售数字员工');
  assert.equal(await value('#server'), '');
  assert.equal(await disabled('#server option[value="cloud-example"]'), true);
  assert.equal(await visible('#chat'), false);
  await fits(); await screenshot('onboard-desktop');
  await viewport(375, 812); await fits(); await screenshot('onboard-mobile');
  await viewport(812, 375); await fits();
  await viewport(1440, 900);
  await choose('#server', true); assert.equal(await value('#server'), 'wsl-local');
  await choose('#capability', true); assert.equal(await value('#capability'), 'intro');
  await shows(hello);
  assert.equal(await hasText(total), false);
  assert.equal(await hasText(region), false);
  await fill(''); await pointer('#onboard');
  assert.equal(await visible('#name-error'), true);
  assert.equal(await js('document.activeElement.id'), 'name');
  assert.equal(await js(`${el('#name')}.getAttribute('aria-invalid')`), 'true');
  await fill('禾'.repeat(25)); await pointer('#save');
  assert.equal(await js(`${el('#name')}.getAttribute('aria-invalid')`), 'true');
  assert.deepEqual(postCalls(), []);
  await fill('销售顾问小禾'); await pointer('#save');
  await shows('配置已写入');
  const config = { name: '销售顾问小禾', server: 'wsl-local', capability: 'intro' };
  assert.deepEqual(postCalls(), [{ target: '/api/save', body: { revision: 7, config } }]);
  assert.deepEqual((await reread()).config, config);
  await fill('未保存草稿');
  let reads = calls.length;
  await pointer('#refresh'); await until('explicit read and reset', async () => calls.length > reads && await value('#name') === config.name);
  reads = calls.length;
  await cmd('Page.reload', { ignoreCache: true });
  await until('reload GET and saved name', async () => calls.length > reads && await value('#name') === config.name);
  assert.equal(postCalls().length, 1);
  console.log('PASS draft validation, server/ability selection, save, refresh/reload, and responsive layout');

  reset(); await open();
  await fill('销售顾问小禾'); await choose('#server', true); await choose('#capability', true);
  await pointer('#onboard', 2);
  await shows('正在检查 SSH（夹具）');
  assert.deepEqual(postCalls(), [{ target: '/api/save', body: { revision: 7, config } }, { target: '/api/onboard', body: { revision: 8 } }]);
  assert.equal(await disabled('#onboard'), true);
  assert.equal(await visible('#chat'), false);
  reads = calls.length;
  await cmd('Page.reload', { ignoreCache: true });
  await until('deploying GET after reload', async () => calls.length > reads && await hasText('正在检查 SSH（夹具）'));
  assert.equal(postCalls().length, 2);
  assert.equal((await reread()).phase, 'deploying');
  state = { ...state, phase: 'online', stage: '部署检查完成', chat_url: '/im/start', proof: {
    display_name: config.name, employee: 'A-sales', device: 'fixture-device', profile: 'fixture-profile', ssh_verified: true, heartbeat: 'fixture-heartbeat' } };
  await shows('fixture-heartbeat');
  for (const text of [config.name, 'A-sales', 'fixture-device', 'fixture-profile']) await shows(text);
  assert.equal(await js(`${el('#chat')}.getAttribute('href')`), '/im/start');
  assert.equal(imVisits, 0);
  assert.equal(await disabled('#onboard'), true);
  await fits(); await screenshot('onboard-online');
  await pointer('#chat');
  await until('same-origin entrance activated', () => imVisits === 1);
  console.log('PASS one-click save→onboard, revision, double-click guard, deploying reload and polling, proof and official entry href');

  reset(); savedSeed(); await open();
  failure = { target: '/api/save', status: 422, code: 'INVALID_CONFIG' };
  await fill('销售小林'); await pointer('#onboard'); await shows('INVALID_CONFIG');
  assert.deepEqual(postCalls().map(x => x.target), ['/api/save']);
  assert.equal(await value('#name'), '销售小林');
  failure = { target: '/api/save', status: 409, code: 'REVISION_CONFLICT' };
  await pointer('#onboard'); await shows('REVISION_CONFLICT');
  await until('no retry while write state unknown', () => disabled('#onboard'));
  await pointer('#refresh'); await ready();
  assert.equal(await value('#name'), '销售顾问小禾');
  const before = postCalls().length;
  failure = undefined; interrupted = 1;
  await pointer('#onboard');
  await until('fixture committed the single onboard', () => state.phase === 'deploying');
  await shows('请求结果未确认');
  assert.deepEqual(postCalls().slice(before), [{ target: '/api/onboard', body: { revision: 7 } }]);
  await pointer('#refresh'); await shows('正在检查 SSH（夹具）');
  state = { ...state, phase: 'error', error: 'SSH_CHECK_FAILED', stage: 'SSH 验证失败' };
  await shows('SSH_CHECK_FAILED');
  await shows('SSH 验证失败'); assert.equal(await visible('#chat'), false);
  assert.equal(await disabled('#save'), true);
  assert.equal(await disabled('#onboard'), true);
  assert.equal(postCalls().length, before + 1);
  console.log('PASS rejected save stops chain, conflict requires readback, uncertain onboard never retries, server failure visible');

  reset(); savedSeed();
  const otherPort = `http://127.0.0.1:${server.address().port === 65535 ? 65534 : 65535}/start`;
  state = { ...state, mode: 'rehearsal', phase: 'online', stage: '演练已完成', chat_url: otherPort };
  await cmd('Page.navigate', { url: origin });
  await shows('演练模式'); await shows('不代表真实部署');
  await until('other port clipboard fallback', () => visible('#copy-url'));
  assert.equal(await visible('#chat'), false);
  assert.equal(await value('#chat-url'), otherPort);
  await pointer('#copy-url');
  await until('clipboard copy or manual selection instructions', async () => (await hasText('已复制')) || (await hasText('请手动复制')));
  await screenshot('onboard-rehearsal');
  state = { ...state, chat_url: 'javascript:void(0)' };
  await pointer('#refresh'); await shows('入口地址不可用');
  assert.equal(await visible('#chat'), false);
  assert.equal(await visible('#copy-url'), false);
  assert.deepEqual(postCalls(), []);
  assert.deepEqual(exceptions, []);
  console.log('PASS rehearsal labeling, alternate-port copy, unusable link rejection, and no script exceptions');
} catch (error) {
  await screenshot('onboard-failure').catch(() => {});
  console.error('Fixture failure:', state.phase, calls, await js('document.body.innerText').catch(() => 'unavailable'));
  throw error;
} finally {
  await cmd('Browser.close', {}, null).catch(() => {});
  await Promise.race([exit, sleep(2000)]);
  if (chrome.exitCode === null && chrome.signalCode === null) { chrome.kill(); await exit; }
  server.closeAllConnections(); await new Promise(resolve => server.close(resolve));
  await fs.rm(profile, { recursive: true, force: true, maxRetries: 8, retryDelay: 150 });
}
