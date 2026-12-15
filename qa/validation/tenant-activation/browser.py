"""A02-sandboxed Chromium actor: one real tenant-console activation click."""
import json
import os
import re
import socket
import sys
from urllib.parse import urlsplit


def need(condition, code):
    if not condition:
        raise ValueError(code)


def main():
    from playwright.sync_api import expect, sync_playwright

    stage = 'input'
    try:
        need(os.getresuid() == (61132,) * 3 and not os.getgroups() and
             {name for _, name in socket.if_nameindex()} == {'lo'} and
             not any(os.path.exists(p) for p in ('/root', '/mnt', '/run/weyai-de')), 'BROWSER_SCOPE')
        frame = json.load(sys.stdin)
        digest, actor, org, employee, port = (frame[k] for k in ('digest', 'actor', 'org', 'employee', 'port'))
        need(type(port) is int and 0 < port < 65536 and re.fullmatch('[a-f0-9]{64}', digest) and
             all(re.fullmatch('[A-Za-z0-9_.-]+', x) for x in (actor, org, employee)), 'BROWSER_FRAME')
        origin = f'http://127.0.0.1:{port}'
        detail = f'/api/tenants/{org}/employees/{employee}'
        activate, presence = origin + detail + '/activate', origin + detail + '/presence/' + digest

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

                context = browser.new_context(service_workers='block')
                try:
                    context.set_default_timeout(10_000)
                    page = context.new_page()
                    post_paths, verified, queued, nonlocal_attempts = [], [], [], []
                    hold_presence = False

                    def route_request(route):
                        req = route.request
                        u = urlsplit(req.url)
                        if (u.scheme, u.netloc) != ('http', f'127.0.0.1:{port}'):
                            nonlocal_attempts.append(True)
                            route.abort()
                        else:
                            if req.method == 'POST':
                                post_paths.append(u.path)
                            if hold_presence and req.method == 'GET' and req.url == presence:
                                queued.append(route)
                            else:
                                route.continue_()

                    def observe_response(response):
                        if response.url == presence and response.status == 200:
                            # Retain handles only; don't do synchronous reads in the event handler.
                            verified.append(response)

                    context.route('**/*', route_request)
                    context.route_web_socket('**/*', lambda route: (nonlocal_attempts.append(True), route.close()))
                    page.on('response', observe_response)
                    stage = 'admin_session'
                    with page.expect_response(lambda r: r.url == origin + '/api/tenants' and r.ok) as listing:
                        page.goto(origin + '/#' + frame.pop('grant'), wait_until='domcontentloaded')
                    tenants = listing.value.json()
                    need(tenants['actor'] == actor and any(t['org'] == org for t in tenants['tenants']) and
                         urlsplit(page.url).fragment == '', 'ADMIN_SCOPE')
                    expect(page.locator('#actor')).to_have_text(actor)
                    stage = 'employee_detail'
                    row = page.locator('#roster button').filter(has_text=f' · {employee}')
                    with page.expect_response(lambda r: r.url == origin + detail and r.ok) as selected:
                        row.click()
                    data = selected.value.json()
                    need(data['employee'] == employee and data['digest'] == digest and
                         data['delivery']['state'] == 'config_installed', 'EMPLOYEE_DETAIL')
                    button, chat = page.locator('#activate'), page.locator('#imChat')
                    expect(button).to_be_visible()
                    expect(button).to_be_enabled()
                    stage = 'pre_click'
                    initial = page.evaluate('async path => { const r = await fetch(path); return [r.status, await r.json()] }', presence)
                    need(initial == [200, {'im_online': None, 'chat_available': False}] and not chat.is_visible(),
                         'PRE_CLICK_CHAT_GATE')
                    verified.clear()
                    stage = 'activation_click'
                    # Hold real GETs at the browser boundary until 202 is observed; no
                    # requests/responses are rewritten and no product timer is invoked by QA.
                    hold_presence = True
                    with page.expect_response(lambda r: r.url == activate and r.request.method == 'POST') as accepted:
                        button.click()
                    response = accepted.value
                    body = response.json()
                    code = body.get('error')
                    if response.status != 202 and isinstance(code, str) and re.fullmatch('[A-Z_]{3,40}', code):
                        raise ValueError(code)
                    need(response.status == 202 and response.request.post_data_json == {'digest': digest} and
                         body == {'state': 'start_requested', 'digest': digest}, 'ACTIVATION_ACCEPTANCE')
                    need(not verified and not chat.is_visible(), 'ACCEPTED_CHAT_GATE')
                    stage = 'automatic_presence'
                    hold_presence = False
                    for route in queued:
                        route.continue_()
                    expect(chat).to_be_visible(timeout=40_000)
                    expect(chat).to_have_attribute('href', detail + '/chat/' + digest)
                    facts = [r.json() for r in verified]
                    hits = [f for f in facts if f.get('im_online') is True and f.get('chat_available') is True]
                    need(bool(hits) and hits[-1]['revision'] == data['revision'], 'NO_FRESH_PRESENCE')
                    computer = hits[-1]['computer']
                    need(type(computer) is str and re.fullmatch('[A-Za-z0-9_.-]{1,80}', computer), 'PRESENCE_COMPUTER')
                    need(post_paths == ['/api/session', detail + '/activate'] and not nonlocal_attempts,
                         'UNEXPECTED_BROWSER_REQUEST')
                    proof = dict(chromium=browser.version, sandbox=True, actor=actor, employee=employee,
                                 revision=data['revision'], digest=digest, activation_posts=1, status=202,
                                 accepted_without_online=True, chat_hidden_before_click=True,
                                 chat_hidden_at_acceptance_without_presence=True, auto_presence_verified=True,
                                 presence_computer=computer, chat_link_rendered=True, nonlocal_requests=0)
                finally:
                    context.close()
            finally:
                browser.close()
        print(json.dumps(proof), flush=True)
        return 0
    except Exception as exc:
        # Playwright exceptions can contain a URL with the private login grant.
        code = str(exc) if type(exc) is ValueError and re.fullmatch('[A-Z][A-Z_0-9]{1,79}', str(exc)) else type(exc).__name__
        print(json.dumps({'stage': stage, 'error': code}), flush=True)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
