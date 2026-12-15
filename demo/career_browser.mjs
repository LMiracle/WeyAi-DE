// node demo/career_browser.mjs <ready|rehearse|paid-check|weekly-fixture|weekly-live> <outdir>
// paid-check additionally requires WEYAI_AUTHORIZE_FREE_CHAT=1 for this invocation.
// Weekly modes are driven by verify_career_weekly_report.py, which owns the model gate.
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { once } from 'node:events';
import fs from 'node:fs/promises';
import { createServer } from 'node:http';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';

const [mode, outdir, ...extra] = process.argv.slice(2);
const ports = { ready: [18473, 18474], rehearse: [18475, 18476], 'paid-check': [18477, 18478],
  'weekly-fixture': [18483, 18484], 'weekly-live': [18485, 18486] };
const weekly = mode === 'weekly-fixture' || mode === 'weekly-live';
const seat = Object.hasOwn(ports, mode) && ports[mode];
if (!seat || !outdir || extra.length || (mode === 'paid-check' && process.env.WEYAI_AUTHORIZE_FREE_CHAT !== '1') ||
    (mode === 'weekly-live' && process.env.WEYAI_AUTHORIZE_CAREER_WEEKLY_REPORT !== '1')) {
  console.error('CAREER_BROWSER_REFUSED: check mode, outdir and paid authorization');
  process.exit(2);
}

const [admin, im] = seat.map(port => `http://127.0.0.1:${port}`);
const QUESTIONS = weekly ? ['帮我查询一下本周销售总额和各区域的销售汇总吧'] :
  ['我们把本次销售演练叫作青禾七号。请只回复这个代号。', '刚才约定的代号是什么？只回复代号。'];
const CODE_NAME = '青禾七号';
const CONFIG = { name: '销售顾问小禾', capability: 'weekly', server: 'wsl-local' };
const MEMBER = 'A-backup', EMPLOYEE = 'A-sales';
const ID = /^[A-Za-z0-9_-]{1,128}$/;
const CLEAN = ['agent_stopped', 'workspace_removed', 'install_removed', 'device_revoked', 'history_preserved'];
const messageRoute = /^\/api\/conversations\/[\w-]+\/messages$/;
const el = selector => `document.querySelector(${JSON.stringify(selector)})`;
const sha = text => createHash('sha256').update(text, 'utf8').digest('hex');
const cdpCode = method => 'CDP_' + method.replace('.', '_').toUpperCase();
function need(ok, code) { if (!ok) throw new Error(code); }
function parseJson(text) { try { return JSON.parse(text); } catch { return null; } }
function configIs(config) {
  return config && Object.keys(config).length === Object.keys(CONFIG).length && Object.keys(CONFIG).every(k => config[k] === CONFIG[k]);
}

const artifact = { mode, pass: false, turns: [], save_posts: 0, onboard_posts: 0, message_posts: 0, offboard_posts: 0, screenshots: [] };
let stage = 'launch', errorCode, adminGate, expectedDeparture, chatArmed = false, sendArmed = false, endpoint, chrome, proxy, profile;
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
      if (!search && ['/', '/api/state', '/favicon.ico'].includes(pathname)) return true;
      return !search && mode !== 'ready' && chatArmed && (pathname === '/im/start' || (pathname === '/im/history' && artifact.offboard_posts===1)) && resourceType === 'Document';
    }
    if (mode === 'ready') { fatal ??= 'READY_UNEXPECTED_WRITE'; return false; }
    const field = { '/api/save': 'save_posts', '/api/onboard': 'onboard_posts', '/api/offboard': 'offboard_posts' }[pathname];
    if (method === 'POST' && !search && field) {
      const payload = parseJson(request.postData);
      const valid = field === 'save_posts' ? Object.keys(payload ?? {}).length === 2 && configIs(payload?.config) :
        field === 'onboard_posts' ? Object.keys(payload ?? {}).length === 1 :
        expectedDeparture && Object.keys(payload ?? {}).length === 4 && Object.keys(expectedDeparture).every(k => payload?.[k] === expectedDeparture[k]);
      if (adminGate !== pathname || artifact[field] || !Number.isSafeInteger(payload?.revision) ||
          !valid) {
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
    if (pathname !== endpoint || !sendArmed || artifact.message_posts >= QUESTIONS.length || payload?.body !== QUESTIONS[artifact.message_posts] ||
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
const visible = selector => `!!${el(selector)}?.getClientRects().length`;
function sameDeployment(state, expected) {
  return state?.revision === expected.revision && state.proof?.profile === expected.profile && state.proof?.device === expected.device;
}
async function managementState(sid, mark) {
  const received = await response(sid, admin, '/api/state', 'GET', mark);
  need(received.status === 200, 'MANAGEMENT_STATE_REJECTED');
  return responseJson(received);
}

async function run() {
  need(process.platform === 'win32', 'WINDOWS_CHROME_REQUIRED');
  // The isolated profile belongs to this run and is removed before writing its receipt.
  profile = await fs.mkdtemp(path.join(dir, 'career-chrome-'));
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
    `--proxy-bypass-list=<-loopback>;${mode === 'ready' ? admin : `${admin};${im};${im.replace(/^http:/, 'ws:')}`}`,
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
  }) && !(${visible('#chat')}) && !(${visible('#offboard')})`));
  need(await js(adminSid, `!!${el('#mode')} && ${el('#mode')}.hidden === ${mode !== 'rehearse' && mode !== 'weekly-fixture'}`), 'MANAGEMENT_MODE_MISMATCH');
  artifact.draft = true;
  if (mode === 'ready') {
    await screenshot(adminSid, 'ready-draft');
    need(artifact.save_posts === 0 && artifact.onboard_posts === 0 && artifact.message_posts === 0 && artifact.offboard_posts === 0, 'READY_WROTE');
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
  stage = 'chat-auth-response';
  const auth = await waitFor(() => observations.slice(chatMark).find(r => r.origin === im && r.route === '/api/auth/me' && r.method === 'GET'), 35000);
  const imSid = auth.sid;
  stage = 'chat-auth-readback';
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
  need(Array.isArray(baseline) && !baseline.some(m => m.authorId === MEMBER && QUESTIONS.includes(m.body)), 'IM_QUESTION_ALREADY_PRESENT');
  if (weekly) need(baseline.length === 0, 'WEEKLY_DM_NOT_EMPTY');
  artifact.employee = EMPLOYEE;
  artifact.room = rooms[0].id;

  const composer = el('[aria-label="消息撰写框"],[aria-label="Message composer"]');
  const textInComposer = `((${composer})?.value ?? (${composer})?.textContent)?.trim()`;
  const send = `[...document.querySelectorAll('button')].find(e => e.getClientRects().length &&
    [e.title,e.getAttribute('aria-label'),e.textContent.trim()].some(label => label === '发送' || label === 'Send'))`;
  const seen = new Set(baseline.map(m => m.id));
  function pairFrom(rows, origin, question) {
    if (!Array.isArray(rows)) return false;
    const sent = rows.filter(m => m.authorId === MEMBER && m.body === question);
    const replies = rows.filter(m => m.authorId === EMPLOYEE && m.quotedMessageId === origin && m.id !== origin);
    need(sent.length <= 1 && replies.length <= 1, 'IM_DUPLICATE_STORED_TURN');
    if (!sent.length || !replies.length) return false;
    const [original] = sent;
    const [reply] = replies;
    need(original.id === origin && reply.quoted?.body === question, 'IM_QUOTE_BODY_MISMATCH');
    need(typeof reply.id === 'string' && ID.test(reply.id) && typeof reply.body === 'string' &&
      (weekly ? !!reply.body.trim() : reply.body.includes(CODE_NAME)), weekly ? 'WEEKLY_REPLY_EMPTY' : 'IM_REPLY_MISSING_CODE');
    if (weekly) {
      need(rows.length === 2 && original.conversationId === artifact.room && reply.conversationId === artifact.room &&
        original.quotedMessageId === null && reply.quoted.id === origin && reply.quoted.authorId === MEMBER &&
        reply.quoted.sequence === original.sequence &&
        Number.isSafeInteger(original.sequence) && Number.isSafeInteger(reply.sequence) &&
        original.sequence < reply.sequence, 'WEEKLY_HTTP_PAIR');
    }
    return { origin, reply: reply.id, reply_sha256: sha(reply.body) };
  }
  for (const [i, question] of QUESTIONS.entries()) {
    stage = `send-${i + 1}`;
    await click(imSid, im, composer);
    need(!await js(imSid, textInComposer), 'COMPOSER_NOT_EMPTY');
    await command('Input.insertText', { text: question }, imSid);
    await waitFor(() => js(imSid, `${textInComposer} === ${JSON.stringify(question)}`));
    if (weekly) {
      // Capture the literal composer text before releasing the only send.
      need(await js(imSid, `((${composer})?.value ?? (${composer})?.textContent)`) === question, 'WEEKLY_COMPOSER_TEXT');
      await screenshot(imSid, 'weekly-question');
    }
    const sendMark = observations.length;
    await click(imSid, im, send, () => { sendArmed = true; });
    const posted = await response(imSid, im, endpoint, 'POST', sendMark);
    need(posted.status === 202, 'IM_MESSAGE_REJECTED');
    const receipt = await responseJson(posted);
    const { id: origin } = receipt;
    need(typeof origin === 'string' && ID.test(origin) && !seen.has(origin), 'IM_MESSAGE_ID');
    seen.add(origin);

    stage = `quote-readback-${i + 1}`;
    const pair = await waitFor(async () => pairFrom(await read(endpoint), origin, question), weekly ? 142000 : 105000, 800);
    need(!seen.has(pair.reply), 'IM_REPLY_ID_REUSED');
    seen.add(pair.reply);
    artifact.turns.push(pair);
    stage = `quote-painted-${i + 1}`;
    const sentRow = el(`[data-msg-id="${origin}"]`), replyRow = el(`[data-msg-id="${pair.reply}"]`);
    if (weekly) {
      const painted = await waitFor(() => js(imSid, `(async () => {
        const sent=${sentRow}, reply=${replyRow}, bubble='div.inline-block.break-words';
        const q=sent?.querySelector(bubble), a=reply?.querySelector(bubble);
        const quote=reply?.querySelector('button[title="跳转到原消息"],button[title="Jump to original"]');
        const quotedText=quote?.querySelector('span.truncate:last-child');
        const visible=e=>!!e?.getClientRects().length;
        if (![q,a,quote,quotedText].every(visible)) return false;
        const framed=e=>{const r=e.getBoundingClientRect();return r.top >= 0 && r.bottom <= innerHeight;};
        if (![q,a,quote].every(framed)) reply.scrollIntoView({block:'center'});
        await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
        if (![q,a,quote].every(framed)) return false;
        return q.innerText === ${JSON.stringify(question)} && quotedText.innerText === ${JSON.stringify(question)} && a.innerText.trim()
          ? { question:q.innerText, quote:quotedText.innerText, answer:a.innerText } : false;
      })()`));
      artifact.weekly_dom = painted;
      artifact.weekly_receipt = { id: origin, sequence: receipt.sequence, status: posted.status };
    } else await waitFor(() => js(imSid, `(() => {
      const sent=${sentRow}, reply=${replyRow}, quoteSelector='button[title="跳转到原消息"],button[title="Jump to original"]';
      const quote=reply?.querySelector(quoteSelector), visible=e=>!!e?.getClientRects().length;
      if (!visible(sent) || !visible(reply) || !visible(quote)) return false;
      const body=reply.cloneNode(true);
      body.querySelector(quoteSelector).remove();
      return sent.innerText.includes(${JSON.stringify(question)}) && quote.innerText.includes(${JSON.stringify(question)}) &&
        body.textContent.includes(${JSON.stringify(CODE_NAME)});
    })()`));
    await screenshot(imSid, `quoted-reply-${i + 1}`);
  }
  stage = 'both-turns-readback';
  const settled = await read(endpoint);
  for (const [i, turn] of artifact.turns.entries()) {
    const pair = pairFrom(settled, turn.origin, QUESTIONS[i]);
    need(pair?.reply === turn.reply && pair.reply_sha256 === turn.reply_sha256, 'IM_TURN_CHANGED');
  }
  if (weekly) {
    const [turn] = artifact.turns;
    need(settled.find(m => m.id === turn.origin)?.sequence === artifact.weekly_receipt.sequence, 'WEEKLY_POST_SEQUENCE');
    artifact.weekly_http = settled.map(m => ({ id:m.id, room:m.conversationId, author:m.authorId,
      body:m.body, quote:m.quotedMessageId, sequence:m.sequence }));
  }

  stage = 'return-to-management';
  await command('Page.bringToFront', {}, adminSid);
  const returnMark = observations.length;
  const reopened = await command('Page.navigate', { url: admin + '/' }, adminSid);
  need(!reopened.errorText, 'MANAGEMENT_RETURN_FAILED');
  const online = await managementState(adminSid, returnMark);
  const { proof } = online;
  need(online.phase === 'online' && Number.isSafeInteger(online.revision) && configIs(online.config) &&
    proof?.employee === EMPLOYEE && proof.display_name === CONFIG.name &&
    typeof proof.profile === 'string' && proof.profile && typeof proof.device === 'string' && proof.device, 'DEPARTURE_TARGET_MISSING');
  expectedDeparture = { revision: online.revision, profile: proof.profile, device: proof.device, confirm: true };
  await waitFor(() => duringNav(() => phase(adminSid, 'online')));

  stage = 'offboard-cancel';
  const dialog = '#offboard-dialog[open]';
  await click(adminSid, admin, el('#offboard'));
  await waitFor(() => js(adminSid, `${visible(dialog)} && ${el('#offboard-target')}?.innerText.includes(${JSON.stringify(proof.device)})`));
  await screenshot(adminSid, 'offboard-confirmation');
  await click(adminSid, admin, el('#offboard-cancel'));
  await waitFor(() => js(adminSid, `!(${visible(dialog)}) && ${visible('#offboard')} && ${visible('#chat')}`));
  const cancelMark = observations.length;
  await click(adminSid, admin, el('#refresh'));
  const cancelled = await managementState(adminSid, cancelMark);
  need(cancelled.phase === 'online' && cancelled.chat_url === online.chat_url &&
    sameDeployment(cancelled, expectedDeparture) && artifact.offboard_posts === 0, 'CANCEL_CHANGED_STATE');

  stage = 'offboard-confirm';
  await click(adminSid, admin, el('#offboard'));
  await waitFor(() => js(adminSid, visible(dialog)));
  const offboardMark = observations.length;
  await click(adminSid, admin, el('#offboard-confirm'), () => { adminGate = '/api/offboard'; });
  const offboard = await response(adminSid, admin, '/api/offboard', 'POST', offboardMark, 25000);
  need(offboard.status === 202, 'OFFBOARD_REJECTED');
  const cleaning = await responseJson(offboard);
  need(cleaning.phase === 'offboarding' && cleaning.chat_url === null && sameDeployment(cleaning, expectedDeparture), 'OFFBOARD_RECEIPT');
  await waitFor(async () => {
    need(!await phase(adminSid, 'error'), 'OFFBOARD_ERROR');
    return phase(adminSid, 'departed');
  }, 100000);

  stage = 'departed-reload';
  const beforeReload = await js(adminSid, 'performance.timeOrigin');
  const reloadMark = observations.length;
  await command('Page.reload', { ignoreCache: true }, adminSid);
  const departed = await managementState(adminSid, reloadMark);
  need(departed.phase === 'departed' && departed.chat_url === null && departed.history_url === '/im/history' &&
    departed.departure?.device === expectedDeparture.device && departed.departure?.profile === expectedDeparture.profile &&
    departed.departure?.employee === EMPLOYEE && CLEAN.every(key => departed.departure?.[key] === true), 'DEPARTURE_READBACK');
  await waitFor(() => duringNav(async () => await js(adminSid, 'performance.timeOrigin') !== beforeReload &&
    await phase(adminSid, 'departed') && await js(adminSid, `${visible('#departure')} && !(${visible('#chat')}) && !(${visible('#offboard')})`)));
  await screenshot(adminSid, 'departed');
  stage = 'read-departed-history';
  await click(adminSid, admin, el('#history'));
  const expectedIds=artifact.turns.flatMap(t=>[t.origin,t.reply]);
  await waitFor(()=>duringNav(()=>js(adminSid,`location.pathname==='/im/history' && !document.querySelector('textarea, [contenteditable=true]') && ${JSON.stringify(expectedIds)}.every(id=>document.querySelector('[data-mid="'+id+'"]'))`)));
  if (weekly) {
    const [turn] = artifact.turns;
    const sent = el(`[data-mid="${turn.origin}"] > p`), reply = el(`[data-mid="${turn.reply}"] > p`);
    const quote = el(`[data-mid="${turn.reply}"] > blockquote`);
    const archived = await js(adminSid, `({question:${sent}?.textContent, quote:${quote}?.textContent, answer:${reply}?.textContent})`);
    need(archived?.question === QUESTIONS[0] && archived.quote === QUESTIONS[0] && typeof archived.answer === 'string' &&
      sha(archived.answer) === turn.reply_sha256, 'WEEKLY_DEPARTED_HISTORY');
    await screenshot(adminSid, 'weekly-departed-history');
    artifact.weekly_message_http_statuses = observations.filter(r => r.origin === im && r.route === endpoint && r.method === 'POST').map(r => r.status);
  }
  artifact.history_readonly=true;
  need(artifact.save_posts === 1 && artifact.onboard_posts === 1 && artifact.message_posts === QUESTIONS.length &&
    artifact.turns.length === QUESTIONS.length && artifact.offboard_posts === 1, 'BROWSER_WRITE_COUNT');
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
  catch { process.exitCode = 2; console.error('CAREER_BROWSER_FAIL evidence_write'); }
  if (!artifact.pass) { process.exitCode = 2; console.error('CAREER_BROWSER_FAIL', mode, stage, artifact.error); }
  else if (!process.exitCode) console.log('CAREER_BROWSER_PASS', mode);
}
