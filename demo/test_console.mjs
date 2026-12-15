// Browser contract fixture only. No Cumora, DSH, model, or real deployment is used.
// Run with Node 22+: node demo/test_console.mjs . Uses locally installed Chrome/Edge.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {existsSync} from 'node:fs';
import {mkdtemp, readFile, rm} from 'node:fs/promises';
import {createServer} from 'node:http';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {once} from 'node:events';
import {setTimeout as pause} from 'node:timers/promises';

const dir = fileURLToPath(new URL('.', import.meta.url));
const browser = [process.env.DEMO_CHROME,
  ...[process.env.ProgramFiles, process.env['ProgramFiles(x86)'], process.env.LOCALAPPDATA].filter(Boolean)
    .flatMap(root => ['Google/Chrome/Application/chrome.exe', 'Microsoft/Edge/Application/msedge.exe'].map(bin => join(root, bin))),
].find(path => path && existsSync(path));
assert.ok(browser, 'Set DEMO_CHROME to a locally installed Chromium executable');

const actors = ['A-requester', 'A-backup', 'A-peer'];
const data = Object.fromEntries(actors.map(actor => [actor, {room:`fixture-room-${actor}`, rows:[]}]));
const d2 = '汇总本周销售，按退款日扣除';
const d3 = '本周销售净额是多少？';
const confirm = '按退款日扣除';
const fixtureResult = '<img src="/fixture-must-not-load"> fixture answer';
const requests = [], badPaths = [];
let state = {phase:'draft', owner:'A-backup', revision:0, release:null, online:false, tool_calls:0, mode:'offline-scripted'};
let failSend = false, failDeploy = true, holdRequester = null;
const add = (actor, author, body, quote = null) => {
  const id = `${actor}-${data[actor].rows.length + 1}`;
  data[actor].rows.push({id, author, body, quote});
  return id;
};
const success = data => ({ok:true,data});
const failure = error => ({ok:false,error});
const server = createServer(async (req, res) => {
  function respond(result) {
    res.writeHead(result.ok ? 200 : 409, {'Content-Type':'application/json; charset=utf-8', 'Cache-Control':'no-store'});
    res.end(JSON.stringify(result));
  }
  if (req.method === 'GET' && ['/', '/im'].includes(req.url)) {
    try {
      const bytes = await readFile(join(dir, 'console.html'));
      res.writeHead(200, {'Content-Type':'text/html; charset=utf-8', 'Cache-Control':'no-store',
        'Content-Security-Policy': "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; font-src 'self'; base-uri 'none'; form-action 'none'"});
      res.end(bytes);
    } catch (error) {
      res.writeHead(404); res.end('Console not shipped: ' + error.code);
    }
    return;
  }
  if (req.method !== 'POST' || req.url !== '/api') {
    badPaths.push(req.url); res.writeHead(404); res.end(); return;
  }
  try {
    assert.equal(req.headers.origin, address);
    assert.match(req.headers['content-type'], /^application\/json\b/);
    let raw = ''; for await (const chunk of req) raw += chunk;
    const input = JSON.parse(raw);
    requests.push(input);
    const fields = {state:[], save:['owner'], approve:['revision'], deploy:['revision'], history:['actor'], send:['actor','body','quote']}[input.op];
    assert.ok(fields, `Unexpected operation: ${input.op}`);
    assert.deepEqual(Object.keys(input).sort(), ['op', ...fields].sort());
    switch (input.op) {
      case 'state': return respond(success(state));
      case 'save':
        state = {...state, owner:input.owner, phase:'saved', revision:state.revision + 1, error:null};
        return respond(success(state));
      case 'approve':
        assert.equal(input.revision, state.revision);
        assert.equal(state.phase, 'saved');
        state = {...state, phase:'approved'};
        return respond(success(state));
      case 'deploy':
        assert.equal(input.revision, state.revision);
        assert.equal(state.phase, 'approved');
        if (failDeploy) {
          state = {...state, phase:'error', release:'fixture-release-42', error:'EMPLOYEE_NOT_ONLINE'};
          return respond(failure('EMPLOYEE_NOT_ONLINE'));
        }
        state = {...state, phase:'online', release:'fixture-release-42', online:true, mode:'scripted-loopback'};
        return respond(success(state));
      case 'history': {
        assert.ok(actors.includes(input.actor));
        const snapshot = structuredClone(data[input.actor]);
        if (input.actor === 'A-requester' && holdRequester) {
          const wait = holdRequester; holdRequester = null; wait.received = true; await wait.gate;
        }
        return respond(success(snapshot));
      }
      case 'send': {
        assert.ok(actors.includes(input.actor));
        if (failSend) return respond(failure('QUOTE_NOT_IN_CHAT'));
        const id = add(input.actor, input.actor, input.body, input.quote);
        if (input.body === d2) {
          state.tool_calls += 1;
          add(input.actor, 'A-sales', fixtureResult, id);
        }
        if (input.body === d3) add(state.owner, 'A-sales', 'fixture: 请确认退款口径');
        if (input.body === confirm) {
          assert.equal(input.actor, state.owner);
          assert.equal(input.quote, data[state.owner].rows.find(row => row.body === 'fixture: 请确认退款口径').id);
          const original = data['A-requester'].rows.find(row => row.body === d3).id;
          add('A-requester', 'A-sales', 'fixture: 已按指定口径计算', original);
          state.tool_calls += 1;
        }
        return respond(success({id}));
      }
    }
  } catch (error) {
    badPaths.push(String(error));
    respond(failure('FIXTURE_ASSERTION'));
  }
});
server.listen(0, '127.0.0.1'); await once(server, 'listening');
const address = `http://127.0.0.1:${server.address().port}`;
const profile = await mkdtemp(join(dir, 'test_console_profile-'));
const child = spawn(browser, ['--headless=new', `--user-data-dir=${profile}`, '--remote-debugging-port=0',
  '--disable-background-networking', '--disable-component-update', '--disable-sync', '--disable-extensions',
  '--disable-crash-reporter', '--disable-breakpad', '--no-first-run', '--no-default-browser-check',
  '--no-proxy-server', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost', 'about:blank'], {stdio:'ignore'});
let socket;
async function until(fn, label, ms=7000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    const value = await fn();
    if (value) return value;
    await pause(40);
  }
  throw new Error('Timed out: ' + label);
}

try {
  const port = await until(async () => {
    try { return (await readFile(join(profile, 'DevToolsActivePort'), 'utf8')).split(/\r?\n/)[0]; }
    catch { return null; }
  }, 'installed browser debug port');
  const target = (await fetch(`http://127.0.0.1:${port}/json/list`).then(r => r.json())).find(t => t.type === 'page');
  socket = new WebSocket(target.webSocketDebuggerUrl);
  await once(socket, 'open');
  let seq = 0;
  const pending = new Map(), scriptErrors = [], remote = [];
  socket.addEventListener('message', ev => {
    const msg = JSON.parse(ev.data);
    if (msg.method === 'Runtime.exceptionThrown') scriptErrors.push(msg.params.exceptionDetails.text);
    if (msg.method === 'Network.requestWillBeSent') {
      const url = msg.params.request.url;
      if (url.startsWith('http') && !url.startsWith(address + '/')) remote.push(url);
    }
    if (!pending.has(msg.id)) return;
    const [resolve, reject] = pending.get(msg.id); pending.delete(msg.id);
    msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
  });
  function cdp(method, params = {}) {
    const id = ++seq;
    return new Promise((resolve, reject) => { pending.set(id,[resolve,reject]); socket.send(JSON.stringify({id,method,params})); });
  }
  await Promise.all([cdp('Runtime.enable'), cdp('Page.enable'), cdp('Network.enable'), cdp('Page.bringToFront')]);
  async function evaluate(expression) {
    const result = await cdp('Runtime.evaluate', {expression, returnByValue:true});
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || 'DOM evaluation failed');
    return result.result.value;
  }
  const navigate = async path => {
    const nav = await cdp('Page.navigate', {url:address + path});
    assert.ok(!nav.errorText, nav.errorText);
    await until(() => evaluate(`document.readyState === 'complete' && location.pathname === ${JSON.stringify(path)}`), `navigate to ${path}`);
  };
  const visible = text => evaluate(`document.body.innerText.includes(${JSON.stringify(text)})`);
  const waitText = text => until(() => visible(text), text);
  const waitRequest = input => until(() => requests.some(row => JSON.stringify(row) === JSON.stringify(input)), 'RPC ' + JSON.stringify(input));
  const enabled = selector => until(() => evaluate(`!!document.querySelector('${selector}:enabled')`), `${selector} enabled`);
  const click = async (selector, byText) => {
    const key = JSON.stringify(selector), text = JSON.stringify(byText ?? null);
    await until(async () => {
      const point = await evaluate(`(() => {
        const el = [...document.querySelectorAll(${key})].find(el => !el.disabled && (${text} === null || el.textContent.trim() === ${text}));
        if (!el || !el.getClientRects().length) return null;
        el.scrollIntoView({block:'center'});
        const r = el.getBoundingClientRect(); return {x:r.x+r.width/2,y:r.y+r.height/2};
      })()`);
      if (!point) return false;
      await cdp('Input.dispatchMouseEvent', {type:'mousePressed', button:'left', clickCount:1, ...point});
      await cdp('Input.dispatchMouseEvent', {type:'mouseReleased', button:'left', clickCount:1, ...point});
      return true;
    }, `click ${selector} ${byText ?? ''}`);
  };
  const choose = (selector, value) => evaluate(`(() => {const el=document.querySelector('${selector}'); el.value=${JSON.stringify(value)}; el.dispatchEvent(new Event('change', {bubbles:true})); return el.value;})()`);
  async function layout(width, height) {
    await cdp('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false});
    assert.equal(await evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth'), 0, `horizontal overflow at ${width}px`);
    assert.equal(await evaluate(`[...document.querySelectorAll('button,select,nav a')].filter(el => el.getClientRects().length).every(el => el.getBoundingClientRect().height >= 44)`), true);
  }

  await navigate('/');
  assert.equal(await evaluate('document.title'), '销售数字员工', 'management route is the shipped console');
  await waitText('草稿');
  assert.equal(await evaluate(`document.querySelector('#approve').disabled && document.querySelector('#deploy').disabled`), true);
  await layout(375, 740);
  await layout(1440, 900);
  assert.equal(await choose('[data-demo="owner"]','A-peer'), 'A-peer');
  await click('[data-demo="save"]');
  await waitRequest({op:'save',owner:'A-peer'});
  await click('[data-demo="approve"]');
  await waitRequest({op:'approve',revision:1});
  await click('[data-demo="deploy"]');
  await waitRequest({op:'deploy',revision:1});
  await waitText('EMPLOYEE_NOT_ONLINE');
  await waitText('fixture-release-42');
  await waitText('已安装');
  await waitText('未在线');
  assert.equal(await evaluate(`document.querySelector('#deploy').disabled`), true);
  // Reset the fixture fault, not the browser or production state.
  failDeploy = false; state = {...state, phase:'approved', release:null, error:null};
  await click('#refresh-state');
  await click('#deploy');
  await waitText('已在线');
  assert.deepEqual(requests.filter(row => row.op !== 'state'), [
    {op:'save',owner:'A-peer'}, {op:'approve',revision:1}, {op:'deploy',revision:1}, {op:'deploy',revision:1},
  ]);
  assert.ok(requests.filter(row => row.op === 'state').length >= 6, 'mutations verified through independent state reads');
  console.log('PASS D1 approval revision, deploy failure readback, installation vs online, recovery');

  const start = requests.length;
  await click('nav a','会话工作台');
  await waitText('fixture-room-A-requester');
  assert.equal(await evaluate('location.pathname'), '/im');
  assert.deepEqual(requests.slice(start).map(row => row.actor), ['A-requester']);
  await waitText('暂无消息');
  await layout(375, 740);
  await layout(768, 420);
  await layout(1440, 900);
  await choose('[data-demo="actor"]','A-peer');
  await waitText('fixture-room-A-peer');
  await click('[data-example]','填入周报问题');
  assert.equal(await evaluate(`document.querySelector('[data-demo="body"]').value`), d2);
  assert.ok(!requests.some(row => row.op === 'send'), 'examples are not sent on selection');
  await click('[data-demo="send"]');
  await waitRequest({op:'send',actor:'A-peer',body:d2,quote:null});
  await waitText(fixtureResult);
  assert.ok(!(await evaluate("document.querySelector('#messages img')")), 'API body rendered only as text');
  await click('#messages button[data-jump]');
  assert.equal(await evaluate('document.activeElement.querySelector(".message-body")?.textContent'), d2);
  console.log('PASS D2 example fill, explicit send, real readback with quote jump and escaped content');

  await choose('#actor','A-requester');
  await waitText('fixture-room-A-requester');
  assert.equal(await visible(fixtureResult), false);
  await click('[data-example]','填入净额问题');
  await click('#send');
  await waitRequest({op:'send',actor:'A-requester',body:d3,quote:null});
  await waitText(d3);
  const who = requests.length;
  await choose('#actor','A-backup');
  await waitText('fixture-room-A-backup');
  assert.equal(await visible(d3), false);
  await waitText('暂无消息');
  assert.deepEqual(requests.slice(who).map(row => row.actor), ['A-backup']);
  await choose('#actor','A-peer');
  await waitText('fixture: 请确认退款口径');
  await click('[data-message-id="A-peer-3"] [data-demo="quote"]');
  await waitText('正在引用');
  await click('[data-example]','填入退款口径');
  failSend = true;
  await click('#send');
  await waitText('QUOTE_NOT_IN_CHAT');
  assert.equal(await evaluate("document.querySelector('#message').value"), confirm);
  assert.equal(await visible('正在引用'), true);
  failSend = false;
  await click('#send');
  await waitText('发送成功');
  assert.equal(await visible('正在引用'), false);
  assert.deepEqual(requests.filter(row => row.op === 'send').at(-1),
    {op:'send',actor:'A-peer',body:confirm,quote:'A-peer-3'});
  assert.equal(await evaluate(`document.querySelector('[data-message-id="A-peer-4"]').dataset.quoteId`), 'A-peer-3');
  await choose('#actor','A-requester');
  await waitText('fixture: 已按指定口径计算');
  assert.equal(await visible('fixture: 请确认退款口径'), false);
  console.log('PASS D3 selected actor isolation, real row quote, failed send draft retained, confirmed reply and requester readback');

  const held = {received:false};
  held.gate = new Promise(resolve => { held.release = resolve; });
  holdRequester = held;
  await click('#refresh-history');
  await until(() => held.received, 'first identity history held');
  await choose('#actor','A-backup');
  assert.equal(await visible('fixture: 已按指定口径计算'), false, 'old identity removed synchronously');
  await waitText('fixture-room-A-backup');
  held.release();
  await click('#refresh-history');
  await waitText('暂无消息');
  assert.equal(await visible(d3), false);
  const polled = add('A-backup','A-sales','fixture: 新增异步回复');
  await waitText('fixture: 新增异步回复');
  assert.equal(data['A-backup'].rows.at(-1).id, polled);
  assert.equal(await evaluate(`document.querySelector('nav [aria-current="page"]').textContent.trim()`), '会话工作台');
  assert.deepEqual(scriptErrors, []);
  assert.deepEqual(badPaths, []);
  assert.deepEqual(remote, []);
  console.log('PASS stale history suppression, same-actor background refresh, 375/768/1440 layouts, no unexpected HTTP or script errors');
} finally {
  if (socket?.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({id:100000,method:'Browser.close'})); socket.close();
  }
  if (child.exitCode === null) {
    await Promise.race([once(child,'exit'),pause(2500)]);
    if (child.exitCode === null && child.signalCode === null) { child.kill(); await Promise.race([once(child,'exit'),pause(2500)]); }
  }
  server.closeAllConnections();
  await new Promise(resolve => server.close(resolve));
  await rm(profile,{recursive:true,force:true,maxRetries:20,retryDelay:150});
}
