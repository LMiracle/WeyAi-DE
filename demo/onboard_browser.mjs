// node demo/onboard_browser.mjs <rehearse|ready|paid-check> <outdir>
// paid-check additionally requires WEYAI_AUTHORIZE_PAID_HELLO=1 for this invocation.
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { once } from 'node:events';
import fs from 'node:fs/promises';
import { createServer } from 'node:http';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';

const [mode, outdir, ...extra] = process.argv.slice(2);
const ports = { ready: [18467], rehearse: [18469, 18470], 'paid-check': [18471, 18472] };
const seat = Object.hasOwn(ports, mode) && ports[mode];
if (!seat || !outdir || extra.length || (mode === 'paid-check' && process.env.WEYAI_AUTHORIZE_PAID_HELLO !== '1')) {
  console.error('ONBOARD_BROWSER_REFUSED: check mode, outdir and paid authorization');
  process.exit(2);
}

const [admin, im] = seat.map(port => `http://127.0.0.1:${port}`);
const HELLO_TEXT = '你好，销售同事，这是一条合成测试。请用一句话介绍你能做什么。';
const CONFIG = { name: '销售顾问小禾', capability: 'weekly', server: 'wsl-local' };
const MEMBER = 'A-backup', EMPLOYEE = 'A-sales', OFFLINE = '离线演示验证';
const ID = /^[A-Za-z0-9_-]{1,128}$/;
const messageRoute = /^\/api\/conversations\/[\w-]+\/messages$/;
const el = selector => `document.querySelector(${JSON.stringify(selector)})`;
const sha = text => createHash('sha256').update(text, 'utf8').digest('hex');
const cdpCode = method => 'CDP_' + method.replace('.', '_').toUpperCase();
function need(ok, code) { if (!ok) throw new Error(code); }
function parseJson(text) { try { return JSON.parse(text); } catch { return null; } }
function configIs(config) {
  return config && Object.keys(config).length === Object.keys(CONFIG).length && Object.keys(CONFIG).every(k => config[k] === CONFIG[k]);
}

const artifact = { mode, pass: false, save_posts: 0, onboard_posts: 0, message_posts: 0, screenshots: [] };
let stage = 'launch', errorCode, adminGate, chatArmed = false, sendArmed = false, endpoint, chrome, proxy, profile;
const dir = path.resolve(outdir);
let id = 0, buffer = '', fatal, exiting;
const pending = new Map(), targets = new Map(), pages = new Map();
const requests = new Map(), observations = [];
function command(method, params = {}, sid, timeout = 8000) {
  return new Promise((resolve, reject) => {
    if (!chrome?.stdio[3]?.writable) return reject(new Error('PIPE_CLOSED'));
    const key = ++id;
    const timer = setTimeout(() => { pending.delete(key); reject(new Error(cdpCode(method) + '_TIMEOUT')); }, timeout);
    pending.set(key, { timer, resolve, reject, method });
    chrome.stdio[3].write(JSON.stringify({ id: key, method, params, ...(sid ? { sessionId: sid } : {}) }) + '\0');
  });
}
function pipeClosed() {
  for (const q of pending.values()) { clearTimeout(q.timer); q.reject(new Error('PIPE_CLOSED')); }
  pending.clear();
}
function recordResponse(sessionId, requestId, status) {
  const r = requests.get(`${sessionId}/${requestId}`);
  if (r && !r.status) { r.status = status; observations.push(r); }
}

// Chrome's proxy bypass list is the outer destination boundary (including a popup's
// first navigation). Fetch adds per-request restrictions without reading any headers.
function allow(request, resourceType) {
  const url = new URL(request.url);
  const { origin, pathname, search, username, password } = url;
  const method = request.method;
  if (username || password) return false;
  if (origin === admin) {
    if (method === 'GET' || method === 'HEAD') {
      if (mode === 'ready') return !search && ['/', '/api/state', '/favicon.ico'].includes(pathname);
      if (pathname.startsWith('/im/')) return chatArmed && resourceType === 'Document';
      return true;
    }
    if (mode === 'ready') return false;
    if (method === 'POST' && !search && ['/api/save', '/api/onboard'].includes(pathname)) {
      const field = pathname === '/api/save' ? 'save_posts' : 'onboard_posts';
      const payload = parseJson(request.postData);
      const isSave = field === 'save_posts';
      if (adminGate !== pathname || artifact[field] || !Number.isSafeInteger(payload?.revision) ||
          Object.keys(payload).length !== (isSave ? 2 : 1) || (isSave && !configIs(payload.config))) {
        fatal ??= 'UNEXPECTED_MANAGEMENT_POST';
        return false;
      }
      artifact[field]++;
      adminGate = undefined;
      return true;
    }
    return false;
  }
  if (origin !== im || !chatArmed) return false;
  if (method === 'GET' || method === 'HEAD') return true;
  if (method !== 'POST' || search) return false;
  const payload = parseJson(request.postData);
  if (messageRoute.test(pathname)) {
    if (pathname !== endpoint || !sendArmed || artifact.message_posts || payload?.body !== HELLO_TEXT ||
        !Object.keys(payload).every(k => k === 'body' || k === 'clientId')) {
      fatal ??= 'UNEXPECTED_MESSAGE_POST';
      return false;
    }
    artifact.message_posts++;
    sendArmed = false;
    return true;
  }
  return pathname === '/api/auth/ws-ticket' ||
    (pathname === '/api/conversations/direct' && payload?.otherId === EMPLOYEE) ||
    /^\/api\/conversations\/[\w-]+\/(read|typing)$/.test(pathname);
}

function event(method, p, sid) {
  if (method === 'Target.attachedToTarget') {
    const { sessionId, targetInfo, waitingForDebugger } = p;
    if (targetInfo.type !== 'page') {
      if (waitingForDebugger) void command('Runtime.runIfWaitingForDebugger', {}, sessionId).catch(() => {});
      return;
    }
    targets.set(targetInfo.targetId, sessionId);
    // Queue the gate before resuming a popup, but do not wait for the renderer's
    // replies first: Chromium can defer those until the popup is resumed.
    const setup = Promise.all([
      command('Network.enable', { maxTotalBufferSize: 4 << 20, maxResourceBufferSize: 2 << 20 }, sessionId),
      command('Fetch.enable', { patterns: [{ urlPattern: 'http://*' }, { urlPattern: 'https://*' }] }, sessionId),
      waitingForDebugger && command('Runtime.runIfWaitingForDebugger', {}, sessionId),
    ]);
    pages.set(sessionId, setup);
    void setup.catch(error => { fatal ??= error.message; });
  } else if (method === 'Target.detachedFromTarget') {
    pages.delete(p.sessionId);
  } else if (method === 'Fetch.requestPaused') {
    const approved = allow(p.request, p.resourceType);
    void command(approved ? 'Fetch.continueRequest' : 'Fetch.failRequest', {
      requestId: p.requestId, ...(!approved && { errorReason: 'BlockedByClient' }),
    }, sid).catch(() => { if (pages.has(sid)) fatal ??= 'REQUEST_GATE_FAILED'; });
  } else if (method === 'Network.requestWillBeSent') {
    if (p.redirectResponse) recordResponse(sid, p.requestId, p.redirectResponse.status);
    const url = new URL(p.request.url);
    if ((url.origin === admin || url.origin === im) && url.pathname.startsWith('/api/')) {
      requests.set(`${sid}/${p.requestId}`, { sid, id: p.requestId, origin: url.origin, route: url.pathname, method: p.request.method });
    }
  } else if (method === 'Network.responseReceived') {
    recordResponse(sid, p.requestId, p.response.status);
  }
}

async function waitFor(fn, timeout = 16000, interval = 120) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    need(!fatal, fatal);
    const value = await fn();
    need(!fatal, fatal);
    if (value) return value;
    await sleep(interval);
  }
  throw new Error('WAIT_TIMEOUT');
}
async function js(sid, expression) {
  const result = await command('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }, sid);
  need(!result.exceptionDetails, 'PAGE_EVAL');
  return result.result.value;
}
const duringNav = fn => fn().catch(() => false);
async function response(sid, origin, route, method, after, timeout) {
  return waitFor(() => observations.slice(after).find(r => r.sid === sid && r.origin === origin && r.route === route && r.method === method), timeout);
}
async function responseJson(r) {
  return waitFor(() => duringNav(async () => {
    const body = await command('Network.getResponseBody', { requestId: r.id }, r.sid);
    return parseJson(body.base64Encoded ? Buffer.from(body.body, 'base64').toString('utf8') : body.body);
  }));
}
async function click(sid, origin, expr, beforeRelease) {
  const point = await waitFor(() => duringNav(() => js(sid, `(() => {
    if (location.origin !== ${JSON.stringify(origin)}) return false;
    const e = (${expr});
    if (!e || e.matches(':disabled,[aria-disabled="true"]')) return false;
    e.scrollIntoView({block:'center'});
    const r=e.getBoundingClientRect(), x=r.x+r.width/2, y=r.y+r.height/2;
    return r.width && r.height && e.contains(document.elementFromPoint(x,y)) ? {x,y} : false;
  })()`)));
  await command('Input.dispatchMouseEvent', { type: 'mousePressed', button: 'left', clickCount: 1, ...point }, sid);
  beforeRelease?.();
  await command('Input.dispatchMouseEvent', { type: 'mouseReleased', button: 'left', clickCount: 1, ...point }, sid);
}
async function key(sid, key, code, windowsVirtualKeyCode, modifiers = 0) {
  for (const type of ['rawKeyDown', 'keyUp']) await command('Input.dispatchKeyEvent', { type, key, code, windowsVirtualKeyCode, modifiers }, sid);
}
async function select(sid, name, value) {
  const selector = el('#' + name);
  const index = await js(sid, `(() => {
    const e = ${selector};
    if (e.value === ${JSON.stringify(value)}) return -2;
    e.focus();
    return [...e.options].filter(o => !o.matches(':disabled')).findIndex(o => o.value === ${JSON.stringify(value)});
  })()`);
  need(index !== -1, 'MANAGEMENT_OPTION_MISSING');
  if (index >= 0) {
    await key(sid, 'Home', 'Home', 36);
    for (let i = 0; i < index; i++) await key(sid, 'ArrowDown', 'ArrowDown', 40);
  }
  need(await js(sid, `${selector}.value`) === value, 'MANAGEMENT_OPTION_NOT_SET');
}
async function screenshot(sid, label) {
  const { data } = await command('Page.captureScreenshot', { format: 'png' }, sid);
  const file = `${label}.png`;
  await fs.writeFile(path.join(dir, file), Buffer.from(data, 'base64'));
  artifact.screenshots.push(file);
}
const viewport = sid => command('Emulation.setDeviceMetricsOverride', { width: 1440, height: 940, deviceScaleFactor: 1, mobile: false }, sid);
const phase = (sid, value) => js(sid, `${el('#phase')}?.dataset.kind === ${JSON.stringify(value)}`);
const configMatches = sid => js(sid, Object.entries(CONFIG).map(([k, v]) => `${el('#' + k)}?.value === ${JSON.stringify(v)}`).join(' && '));

async function run() {
  need(process.platform === 'win32', 'WINDOWS_CHROME_REQUIRED');
  // The isolated profile belongs to this run and is removed before writing its receipt.
  profile = await fs.mkdtemp(path.join(dir, 'onboard-chrome-'));
  proxy = createServer((_, res) => res.writeHead(403).end());
  proxy.on('connect', (_, socket) => socket.destroy());
  proxy.listen(0, '127.0.0.1');
  await once(proxy, 'listening');
  const chromeExe = path.join(process.env.ProgramFiles, 'Google', 'Chrome', 'Application', 'chrome.exe');
  chrome = spawn(chromeExe, [
    '--headless=new', '--remote-debugging-pipe', '--no-first-run', '--disable-background-networking',
    '--disable-component-update', '--disable-sync', '--disable-extensions', '--disable-breakpad',
    '--disable-crash-reporter', '--disable-quic', '--force-webrtc-ip-handling-policy=disable_non_proxied_udp',
    `--proxy-server=http://127.0.0.1:${proxy.address().port}`,
    `--proxy-bypass-list=<-loopback>;${seat.map(port => `http://127.0.0.1:${port}`).join(';')}${im ? `;${im.replace(/^http:/, 'ws:')}` : ''}`,
    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
    '--window-size=1440,940', `--user-data-dir=${profile}`, 'about:blank',
  ], { stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe'], windowsHide: true });
  exiting = new Promise(resolve => {
    chrome.once('error', () => { fatal ??= 'CHROME_LAUNCH_FAILED'; pipeClosed(); resolve(true); });
    chrome.once('exit', () => { pipeClosed(); resolve(true); });
  });
  chrome.stdio[3].on('error', pipeClosed);
  chrome.stdio[4].setEncoding('utf8').on('data', chunk => {
    buffer += chunk;
    for (let n; (n = buffer.indexOf('\0')) >= 0;) {
      const raw = buffer.slice(0, n);
      buffer = buffer.slice(n + 1);
      if (!raw) continue;
      try {
        const msg = JSON.parse(raw), q = pending.get(msg.id);
        if (q) {
          pending.delete(msg.id);
          clearTimeout(q.timer);
          if (msg.error) q.reject(new Error(cdpCode(q.method)));
          else q.resolve(msg.result);
        } else if (msg.method) event(msg.method, msg.params, msg.sessionId);
      } catch { fatal ??= 'CDP_EVENT_FAILED'; }
    }
  });
  await command('Target.setAutoAttach', {
    autoAttach: true, flatten: true, waitForDebuggerOnStart: true,
    filter: [{ type: 'page', exclude: false }, { exclude: true }],
  });
  const { targetId } = await command('Target.createTarget', { url: 'about:blank' });
  const adminSid = await waitFor(() => targets.get(targetId));
  await pages.get(adminSid);
  await viewport(adminSid);
  await command('Page.bringToFront', {}, adminSid);
  stage = 'draft';
  const navigation = await command('Page.navigate', { url: admin + '/' }, adminSid);
  need(!navigation.errorText, 'MANAGEMENT_NAVIGATION_FAILED');
  await waitFor(() => duringNav(() => phase(adminSid, 'draft')));
  await waitFor(() => js(adminSid, `['#name','#capability','#server','#save','#onboard'].every(s => {
    const e = document.querySelector(s);
    return e?.getClientRects().length && !e.matches(':disabled');
  }) && !${el('#chat')}?.getClientRects().length`));
  need(await js(adminSid, `!!${el('#mode')} && ${el('#mode')}.hidden === ${mode !== 'rehearse'}`), 'MANAGEMENT_MODE_MISMATCH');
  artifact.draft = true;
  if (mode === 'ready') {
    await screenshot(adminSid, 'ready-draft');
    return;
  }

  stage = 'save';
  await click(adminSid, admin, el('#name'));
  await key(adminSid, 'a', 'KeyA', 65, 2);
  await command('Input.insertText', { text: CONFIG.name }, adminSid);
  await select(adminSid, 'capability', CONFIG.capability);
  await select(adminSid, 'server', CONFIG.server);
  need(await configMatches(adminSid), 'MANAGEMENT_CONFIG_NOT_ENTERED');
  const saveMark = observations.length;
  await click(adminSid, admin, el('#save'), () => { adminGate = '/api/save'; });
  const save = await response(adminSid, admin, '/api/save', 'POST', saveMark);
  artifact.save_status = save.status;
  need(save.status === 200, 'SAVE_REJECTED');
  await waitFor(() => phase(adminSid, 'saved'));

  stage = 'refresh';
  const timeOrigin = await js(adminSid, 'performance.timeOrigin');
  const refreshMark = observations.length;
  await command('Page.reload', { ignoreCache: true }, adminSid);
  const refreshed = await response(adminSid, admin, '/api/state', 'GET', refreshMark);
  need(refreshed.status === 200, 'REFRESH_REJECTED');
  await waitFor(() => duringNav(async () => await js(adminSid, 'performance.timeOrigin') !== timeOrigin &&
    await phase(adminSid, 'saved') && await configMatches(adminSid)));
  artifact.config = CONFIG;
  await screenshot(adminSid, 'saved-draft');

  stage = 'onboard';
  const onboardMark = observations.length;
  await click(adminSid, admin, el('#onboard'), () => { adminGate = '/api/onboard'; });
  const onboard = await response(adminSid, admin, '/api/onboard', 'POST', onboardMark, 25000);
  artifact.onboard_status = onboard.status;
  need(onboard.status === 200 || onboard.status === 202, 'ONBOARD_REJECTED');
  await waitFor(async () => {
    need(!await phase(adminSid, 'error'), 'ONBOARD_ERROR');
    return phase(adminSid, 'online');
  }, 150000);

  stage = 'chat-link';
  await screenshot(adminSid, 'onboarded');
  const chat = `(() => {const e=${el('#chat')}; if (!e?.getClientRects().length || !e.getAttribute('href')) return null;
    const u=new URL(e.href);
    return !u.username && !u.password && (u.origin === ${JSON.stringify(im)} ||
      (u.origin === ${JSON.stringify(admin)} && u.pathname === '/im/start')) ? e : null;
  })()`;
  const chatMark = observations.length;
  await click(adminSid, admin, chat, () => { chatArmed = true; });
  const auth = await waitFor(() => observations.slice(chatMark).find(r => r.origin === im && r.route === '/api/auth/me' && r.method === 'GET'), 35000);
  const imSid = auth.sid;
  const me = auth.status === 200 && await responseJson(auth);
  need(me?.user?.id === MEMBER && me.user.isAdmin !== true &&
    me.companies?.length === 1 && me.companies[0].id === 'A' && me.companies[0].role === 'member', 'IM_MEMBER_MISMATCH');
  need(await js(imSid, 'location.origin') === im, 'IM_WRONG_ORIGIN');
  artifact.member = MEMBER;
  artifact.chat_tab = imSid === adminSid ? 'same' : 'new';
  if (imSid !== adminSid) await viewport(imSid);
  await command('Page.bringToFront', {}, imSid);

  async function read(route) {
    // The local marker stays in Chrome. Same-origin cookie/authorization and GET only.
    return js(imSid, `(async () => {
      if (location.origin !== ${JSON.stringify(im)}) return null;
      const marker=localStorage.getItem('cumora.auth.token');
      if (!marker) return null;
      try {
        const r=await fetch(${JSON.stringify(route)}, {cache:'no-store', redirect:'error', headers:{Authorization:'Bearer '+marker}, signal:AbortSignal.timeout(5000)});
        return r.ok ? r.json() : null;
      } catch {return null;}
    })()`);
  }
  stage = 'open-dm';
  const people = await read('/api/participants');
  need(Array.isArray(people) && people.filter(p => p.name === CONFIG.name).length === 1 &&
    people.some(p => p.id === EMPLOYEE && p.name === CONFIG.name), 'IM_EMPLOYEE_MISMATCH');
  const talks = await read('/api/conversations');
  const rooms = Array.isArray(talks) && talks.filter(c => c.kind === 'direct' && c.members?.length === 2 && c.members.includes(MEMBER) && c.members.includes(EMPLOYEE));
  need(rooms?.length === 1 && typeof rooms[0].id === 'string' && ID.test(rooms[0].id), 'IM_DM_MISMATCH');
  endpoint = `/api/conversations/${rooms[0].id}/messages`;
  const card = `(() => {const cards=[...document.querySelectorAll('div.cursor-pointer.grid')].filter(e => e.getClientRects().length &&
    [...e.querySelectorAll('*')].some(n => !n.childElementCount && n.innerText?.trim() === ${JSON.stringify(CONFIG.name)}));
    return cards.length === 1 ? cards[0] : null;
  })()`;
  await waitFor(() => js(imSid, `!!(${card})`));
  await screenshot(imSid, 'employee-card');
  const historyMark = observations.length;
  await click(imSid, im, card);
  const history = await response(imSid, im, endpoint, 'GET', historyMark);
  need(history.status === 200 && Array.isArray(await responseJson(history)), 'IM_DM_HISTORY');
  const baseline = await read(endpoint);
  need(Array.isArray(baseline) && !baseline.some(m => m.authorId === MEMBER && m.body === HELLO_TEXT), 'IM_HELLO_ALREADY_PRESENT');
  artifact.employee = EMPLOYEE;
  artifact.room = rooms[0].id;

  stage = 'send-once';
  const composer = el('[aria-label="消息撰写框"],[aria-label="Message composer"]');
  await click(imSid, im, composer);
  const textInComposer = `((${composer})?.value ?? (${composer})?.textContent)?.trim()`;
  need(!await js(imSid, textInComposer), 'COMPOSER_NOT_EMPTY');
  await command('Input.insertText', { text: HELLO_TEXT }, imSid);
  await waitFor(() => js(imSid, `${textInComposer} === ${JSON.stringify(HELLO_TEXT)}`));
  const send = `[...document.querySelectorAll('button')].find(e => e.getClientRects().length &&
    [e.title,e.getAttribute('aria-label'),e.textContent.trim()].some(label => label === '发送' || label === 'Send'))`;
  const sendMark = observations.length;
  await click(imSid, im, send, () => { sendArmed = true; });
  const posted = await response(imSid, im, endpoint, 'POST', sendMark);
  artifact.message_status = posted.status;
  need(posted.status === 202, 'IM_MESSAGE_REJECTED');
  const accepted = await responseJson(posted);
  need(typeof accepted.id === 'string' && ID.test(accepted.id), 'IM_MESSAGE_ID');
  artifact.origin = accepted.id;

  stage = 'quote-readback';
  const pair = await waitFor(async () => {
    const rows = await read(endpoint);
    if (!Array.isArray(rows)) return false;
    const sent = rows.filter(m => m.id === accepted.id && m.authorId === MEMBER);
    const replies = rows.filter(m => m.authorId === EMPLOYEE && m.quotedMessageId === accepted.id && m.id !== accepted.id);
    need(sent.length <= 1 && replies.length <= 1, 'IM_DUPLICATE_STORED_TURN');
    if (!sent.length || !replies.length) return false;
    const [original] = sent, [reply] = replies;
    need(original.body === HELLO_TEXT && reply.quoted?.body === original.body, 'IM_QUOTE_BODY_MISMATCH');
    need(typeof reply.id === 'string' && ID.test(reply.id) && typeof reply.body === 'string' && reply.body.trim(), 'IM_REPLY_INVALID');
    need(mode !== 'rehearse' || reply.body.includes(OFFLINE), 'IM_OFFLINE_MARKER_MISSING');
    return { original, reply };
  }, 105000, 800);
  artifact.body_sha256 = sha(pair.original.body);
  artifact.reply = pair.reply.id;
  artifact.reply_sha256 = sha(pair.reply.body);
  artifact.quoted_message_id = pair.reply.quotedMessageId;
  artifact.quoted_body_sha256 = sha(pair.reply.quoted.body);
  if (mode === 'rehearse') artifact.offline_marker = true;
  stage = 'quote-painted';
  const sentRow = el(`[data-msg-id="${accepted.id}"]`);
  const replyRow = el(`[data-msg-id="${pair.reply.id}"]`);
  await waitFor(() => js(imSid, `(() => {
    const sent=${sentRow}, reply=${replyRow}, quote=reply?.querySelector('button[title="跳转到原消息"],button[title="Jump to original"]');
    const visible=e=>!!e?.getClientRects().length;
    return visible(sent) && sent.innerText.includes(${JSON.stringify(HELLO_TEXT)}) && visible(reply) &&
      visible(quote) && quote.innerText.includes(${JSON.stringify(HELLO_TEXT)}) &&
      ${mode === 'rehearse' ? `reply.innerText.includes(${JSON.stringify(OFFLINE)})` : 'true'};
  })()`));
  await screenshot(imSid, 'quoted-reply');
  need(artifact.save_posts === 1 && artifact.onboard_posts === 1 && artifact.message_posts === 1, 'BROWSER_WRITE_COUNT');
}

try {
  await fs.mkdir(dir, { recursive: true });
  await run();
  need(!fatal, fatal);
  artifact.pass = true;
} catch (error) {
  // Do not output CDP payloads, response bodies, stack traces, headers or URLs.
  errorCode = fatal || (/^[A-Z][A-Z0-9_]+$/.test(error.message) ? error.message : 'BROWSER_FAILURE');
} finally {
  try {
    if (chrome) {
      await command('Browser.close', {}, undefined, 2500).catch(() => {});
      if (!await Promise.race([exiting, sleep(2500, false)])) {
        chrome.kill();
        need(await Promise.race([exiting, sleep(2500, false)]), 'CHROME_CLOSE_FAILED');
      }
    }
    if (profile) await fs.rm(profile, { recursive: true, force: true, maxRetries: 6, retryDelay: 200 });
  } catch { errorCode ??= 'BROWSER_CLEANUP_FAILED'; }
  finally { proxy?.close(); }
  if (fatal || errorCode) {
    artifact.pass = false;
    artifact.stage = stage;
    artifact.error = fatal || errorCode;
  }
  try { await fs.writeFile(path.join(dir, 'browser.json'), JSON.stringify(artifact, null, 2) + '\n'); }
  catch { process.exitCode = 2; console.error('ONBOARD_BROWSER_FAIL evidence_write'); }
  if (!artifact.pass) { process.exitCode = 2; console.error('ONBOARD_BROWSER_FAIL', mode, stage, artifact.error); }
  else if (!process.exitCode) console.log('ONBOARD_BROWSER_PASS', mode);
}
