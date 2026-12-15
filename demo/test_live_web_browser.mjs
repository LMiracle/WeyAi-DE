// Windows Chrome/Edge test against an already running disposable native web seat.
// PLAYWRIGHT_CORE_PATH can point to an extracted playwright-core package directory.
// Optional --send is for a fresh test seat only; verifies one native text round trip.
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs/promises';
import path from 'node:path';
import {createRequire} from 'node:module';

const [entry, ...flags] = process.argv.slice(2);
let stage = 'arguments';
let browser;
try {
  assert(/^http:\/\/127\.0\.0\.1:[0-9]{1,5}\/start$/.test(entry ?? ''));
  const origin = new URL(entry).origin;
  assert.notEqual(new URL(entry).port, '18461');
  assert(flags.length === 0 || flags.join() === '--send');
  const require = createRequire(import.meta.url);
  const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH || 'playwright-core');
  stage = 'browser_launch';
  const candidates = [
    process.env.ProgramFiles && path.join(process.env.ProgramFiles, 'Google/Chrome/Application/chrome.exe'),
    process.env['ProgramFiles(x86)'] && path.join(process.env['ProgramFiles(x86)'], 'Microsoft/Edge/Application/msedge.exe'),
  ];
  const executablePath = (await Promise.all(candidates.filter(Boolean).map(async p => {
    try { await fs.access(p); return p; } catch { return null; }
  }))).find(Boolean);
  assert(executablePath);
  browser = await chromium.launch({executablePath, chromiumSandbox: true, headless: true, timeout: 15000,
    args: ['--no-proxy-server', '--disable-background-networking', '--disable-component-update',
           '--disable-breakpad', '--disable-crash-reporter', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']});
  const context = await browser.newContext({ locale: 'en-US', viewport: { width: 1400, height: 900 }, serviceWorkers: 'block' });
  try {
    context.setDefaultTimeout(12000);
    await context.route('**/*', route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
    const page = await context.newPage();
    const received = [];
    page.on('websocket', ws => {
      const uri = new URL(ws.url());
      if (uri.origin !== origin.replace(/^http/, 'ws') || uri.pathname !== '/ws') return;
      ws.on('framereceived', ({payload}) => {
        try { received.push(JSON.parse(payload)); } catch { /* ignore non-JSON */ }
      });
    });
    const build = JSON.parse(await fs.readFile(new URL('../qa/evidence/t04-weekly-ui-20261208-122824/build.json', import.meta.url), 'utf8'));
    const assets = new Map(build.files.map(x => [x.path, x.sha256]));
    const verified = new Set();
    page.on('response', async response => {
      const uri = new URL(response.url());
      const name = uri.pathname.slice(1) || 'index.html';
      if (uri.origin === origin && response.ok() && assets.has(name)) {
        try {
          const digest = crypto.createHash('sha256').update(await response.body()).digest('hex');
          if (digest === assets.get(name)) verified.add(name);
        } catch { /* reported as missing pin assertion */ }
      }
    });
    const wait = async fn => {
      const end = Date.now() + 12000;
      while (Date.now() < end) {
        if (fn()) return;
        await new Promise(resolve => setTimeout(resolve, 60));
      }
      assert.fail('expectation timed out');
    };
    stage = 'auth_me';
    const authed = page.waitForResponse(r => r.url() === origin + '/api/auth/me' && r.ok());
    const deviceDenied = page.waitForResponse(r => r.url() === origin + '/api/computers' && r.status() === 404);
    await page.goto(entry, {waitUntil: 'domcontentloaded'});
    const me = await (await authed).json();
    assert.equal(me.user.id, 'A-backup');
    assert.deepEqual(me.companies.map(c => [c.id, c.role]), [['A', 'member']]);
    assert.equal(new URL(page.url()).pathname, '/');
    assert.equal(new URL(page.url()).search + new URL(page.url()).hash, '');
    stage = 'official_assets';
    await wait(() => verified.has('index.html') && [...verified].some(x => x.endsWith('.js')) && [...verified].some(x => x.endsWith('.css')));
    await deviceDenied;
    stage = 'ws_hello';
    await wait(() => received.some(x => x.type === 'hello'));
    stage = 'employee_room_history';
    const roomHistory = page.waitForResponse(r => r.ok() && r.request().method() === 'GET' &&
      /^\/api\/conversations\/[A-Za-z0-9_-]+\/messages$/.test(new URL(r.url()).pathname));
    await page.locator('div.cursor-pointer.grid').filter({has: page.getByText('Agent A-sales', {exact: true})}).click();
    const history = await roomHistory;
    const messages = new URL(history.url());
    assert(Array.isArray(await history.json()));
    let textVerified = false;
    if (flags.length) {
      stage = 'native_text_send';
      const text = 'Local native UI smoke ' + crypto.randomUUID();
      await page.getByRole('textbox', {name: 'Message composer', exact: true}).fill(text);
      const pending = page.waitForResponse(r => r.url() === origin + messages.pathname && r.request().method() === 'POST');
      await page.getByRole('button', {name: 'Send', exact: true}).click();
      const posted = await pending;
      assert.equal(posted.status(), 202);
      const {id} = await posted.json();
      assert(/^[A-Za-z0-9_-]+$/.test(id));
      stage = 'native_message_event';
      await wait(() => received.some(x => x.type === 'message.new' && x.message?.id === id && x.message?.body === text));
      await page.locator(`[data-msg-id="${id}"]`).getByText(text, {exact: true}).waitFor({state: 'visible'});
      stage = 'native_message_readback';
      const entries = await page.evaluate(async uri => {
        const authAdapterMarker = localStorage.getItem('cumora.auth.token');
        const response = await fetch(uri, {headers: {authorization: 'Bearer ' + authAdapterMarker}});
        return response.ok ? response.json() : null;
      }, messages.pathname);
      assert(entries?.some(x => x.id === id && x.body === text && x.authorId === 'A-backup'));
      textVerified = true;
    }
    console.log(`PASS native official Cumora UI; A-backup/member; A-sales; real history and WS hello${textVerified ? '; native send, live WS message and readback' : ''}`);
  } finally { await context.close(); }
} catch (error) {
  // No raw Playwright error, response, or URL is emitted.
  console.error('FAIL native web', stage, error.constructor.name);
  process.exitCode = 2;
} finally {
  if (browser) await browser.close();
}
