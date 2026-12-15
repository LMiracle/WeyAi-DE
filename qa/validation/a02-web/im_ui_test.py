"""Private Playwright worker, or explicit send-only smoke (not A-02 evidence)."""
import hashlib
import json
import os
import re
import sys
import time
from urllib.parse import urlsplit


def need(condition, code):
    if not condition:
        raise RuntimeError(code)


def browser_worker():
    from playwright.sync_api import expect, sync_playwright

    stage = 'input'
    try:
        need(os.getuid() == os.geteuid() == 61132 and not os.getgroups(), 'browser uid')
        need(not os.path.exists('/mnt') and not os.path.exists('/root'), 'browser filesystem view')
        frame = json.load(sys.stdin)
        port, room, question, answer = (frame[k] for k in ('port', 'room', 'question', 'answer'))
        token, asset_hashes = frame['member'], frame['assets']
        need(type(port) is int and 0 < port < 65536, 'port')
        need(re.fullmatch(r'[A-Za-z0-9_-]+', room), 'room')
        origin = f'http://127.0.0.1:{port}'
        ws_origin = f'ws://127.0.0.1:{port}'
        messages = f'{origin}/api/conversations/{room}/messages'
        proof = {'room': room}

        with sync_playwright() as pw:
            stage = 'chrome_launch'
            browser = pw.chromium.launch(
                executable_path='/opt/google/chrome/chrome', headless=True, chromium_sandbox=True,
                timeout=15_000, args=['--disable-background-networking', '--disable-component-update',
                                      '--disable-breakpad', '--disable-crash-reporter', '--no-proxy-server',
                                      '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'],
            )
            try:
                stage = 'chrome_sandbox'
                sandbox = browser.new_page()
                try:
                    sandbox.goto('chrome://sandbox', wait_until='domcontentloaded', timeout=8_000)
                    expect(sandbox.get_by_text('You are adequately sandboxed.', exact=True)).to_be_visible(timeout=5_000)
                finally:
                    sandbox.close()

                context = browser.new_context(locale='en-US', viewport={'width': 1496, 'height': 1000},
                                              timezone_id='Asia/Shanghai', service_workers='block')
                try:
                    context.set_default_timeout(12_000)
                    # Guard the connection origin without fulfilling or editing any product response.
                    context.route('**/*', lambda route: route.continue_()
                                  if urlsplit(route.request.url)[:2] == ('http', f'127.0.0.1:{port}')
                                  else route.abort())

                    def route_ws(route):
                        parts = urlsplit(route.url)
                        if (parts.scheme + '://' + parts.netloc, parts.path) == (ws_origin, '/ws'):
                            route.connect_to_server()
                        else:
                            route.close()

                    context.route_web_socket('**/*', route_ws)
                    context.add_init_script(
                        'if(location.origin===' + json.dumps(origin) + '){'
                        'localStorage.setItem("cumora.auth.token",' + json.dumps(token) + ');'
                        'localStorage.setItem("cumora.auth.company","A");}'
                    )
                    page = context.new_page()
                    frames = []

                    def received(payload):
                        try:
                            record = json.loads(payload)
                        except (ValueError, TypeError):
                            return
                        if isinstance(record, dict) and record.get('type') in ('hello', 'message.new'):
                            frames.append(record)

                    page.on('websocket', lambda ws: ws.on('framereceived', received))

                    def await_data(select, seconds):
                        # A bounded wait also drives the sync Playwright dispatch loop.
                        deadline = time.monotonic() + seconds
                        while time.monotonic() < deadline:
                            result = select()
                            if result is not None:
                                return result
                            page.evaluate('() => new Promise(r => setTimeout(r, 80))')
                        raise RuntimeError('browser observation timed out')

                    stage = 'authenticated_load'
                    seen_assets = set()

                    def note(response):
                        path = urlsplit(response.url).path.lstrip('/') or 'index.html'
                        if response.ok and path in asset_hashes:
                            digest = hashlib.sha256(response.body()).hexdigest()
                            if digest == asset_hashes[path]:
                                seen_assets.add(path)

                    page.on('response', note)
                    with page.expect_response(lambda r: r.url == origin + '/api/auth/me' and r.ok) as identity:
                        page.goto(origin, wait_until='domcontentloaded')
                    me = identity.value.json()
                    need(me['user']['id'] == 'A-backup' and
                         [(c['id'], c['role']) for c in me['companies']] == [('A', 'member')],
                         'not the ordinary member')
                    await_data(lambda: True if any(f['type'] == 'hello' for f in frames) else None, 12)

                    stage = 'room_click'
                    target = page.locator('div.cursor-pointer.grid').filter(
                        has=page.get_by_text('Agent A-sales', exact=True))
                    with page.expect_response(lambda r: r.url.split('?')[0] == messages and
                                              r.request.method == 'GET' and r.ok) as history:
                        target.click()
                    need(isinstance(history.value.json(), list), 'wrong DM history')
                    need('index.html' in seen_assets and any(p.endswith('.js') for p in seen_assets)
                         and any(p.endswith('.css') for p in seen_assets), 'frozen assets not seen')

                    stage = 'send_click'
                    composer = page.get_by_role('textbox', name='Message composer', exact=True)
                    composer.click()
                    composer.fill(question)
                    with page.expect_response(lambda r: r.url == messages and r.request.method == 'POST') as pending:
                        page.get_by_role('button', name='Send', exact=True).click()
                    posted = pending.value
                    need(posted.status == 202 and posted.request.post_data_json.get('body') == question,
                         'question not accepted')
                    origin_id = posted.json()['id']
                    need(re.fullmatch(r'[A-Za-z0-9_-]+', origin_id), 'origin id')
                    original = page.locator(f'[data-msg-id="{origin_id}"]')
                    expect(original.get_by_text(question, exact=True)).to_be_visible()
                    proof.update(origin=origin_id, reply=None, authMeId='A-backup', memberRole='member',
                                 quoteJump=False, chromiumSandbox=True, chromeVersion=browser.version)

                    if answer is not None:
                        stage = 'employee_live_reply'

                        def employee_reply():
                            for f in frames:
                                if (f.get('type'), f.get('companyId'), f.get('conversationId')) != (
                                        'message.new', 'A', room):
                                    continue
                                m = f.get('message', {})
                                if (m.get('authorId'), m.get('conversationId'), m.get('quotedMessageId')) == (
                                        'A-sales', room, origin_id):
                                    return m
                            return None

                        message = await_data(employee_reply, 85)
                        reply = message['id']
                        need(re.fullmatch(r'[A-Za-z0-9_-]+', reply) and reply != origin_id and
                             message['kind'] == 'text' and message['body'] == answer and
                             message['quoted']['id'] == origin_id and message['quoted']['body'] == question,
                             'wrong employee reply')
                        stage = 'reply_paint'
                        row = page.locator(f'[data-msg-id="{reply}"]')
                        expect(row.get_by_text(answer, exact=True)).to_be_visible()
                        stage = 'quote_jump'
                        quote = row.get_by_title('Jump to original', exact=True)
                        expect(quote.get_by_text(question.replace('\n', ' ')[:140], exact=True)).to_be_visible()
                        quote.click()
                        jump = original.locator(f'[id="m-{origin_id}"].quote-jump-flash')
                        expect(jump).to_be_visible(timeout=2_000)
                        expect(jump.get_by_text(question, exact=True)).to_be_in_viewport(timeout=2_000)
                        proof.update(reply=reply, quoteJump=True)
                finally:
                    context.close()
            finally:
                browser.close()
        print(json.dumps(proof), flush=True)
        return 0
    except Exception as exc:
        # No traceback, browser log, request object, frame, URL or credential leaves the worker.
        print(f'UI_FAILED:{stage}:{type(exc).__name__}', flush=True)
        return 2


def smoke():
    import im_web

    question = 'A-02 本地发送测试：只验证真实网页写入，不等待员工回复。'
    with im_web.company() as im:
        state = im._directory
        need(im.rows() == [], 'room did not start empty')
        # Free-tier Cumora gates the real UI on a paired device. Exercise that
        # native prerequisite but do not connect a worker or post any reply.
        code = im_web._api(im.port, '/api/computers', im.owner, body={}, expected=201)['code']
        pairing = im_web._api(im.port, '/api/computers/pair', None,
                              body={'code': code, 'hostName': 'A02-send-only', 'engines': ['claude']})
        need(pairing['companyId'] == 'A', 'native pairing failed')
        del code, pairing
        ui = im._send_only(question)
        need(ui['reply'] is None and ui['quoteJump'] is False and ui['authMeId'] == 'A-backup', 'UI proof')
        need(im.rows() == [dict(id=ui['origin'], room=im.room, author='A-backup', body=question, quote=None)],
             'independent SQL differs from UI')
    need(not state.exists(), 'fixture state survived cleanup')
    print('PASS A02_WEB_SEND_ONLY: real Chrome, sandbox, A-backup, native send, independent PostgreSQL; no DSH/reply/jump')


if __name__ == '__main__':
    if sys.argv[1:] == ['--worker']:
        sys.exit(browser_worker())
    if sys.argv[1:] != ['--send-only-smoke']:
        sys.exit('expected --send-only-smoke')
    smoke()
