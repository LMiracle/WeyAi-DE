"""Isolated Chrome acceptance for the resident console. No service or IM account needed.

Run from the repository root: uv run --offline --no-project --with playwright==1.66.0 python -B qa/validation/resident-pilot/test_console_browser.py -v
Omit --offline if Playwright is not already cached. Uses installed Chrome.
"""
import unittest
from copy import deepcopy
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

try:
    from playwright.sync_api import expect, sync_playwright  # ty: ignore[import-not-found] (isolated uv runner)
except ModuleNotFoundError as exc:
    if __name__ == '__main__' or exc.name != 'playwright':
        raise
    raise unittest.SkipTest('Playwright is optional; use the documented uv browser command.') from exc


CONSOLE = Path(__file__).resolve().parents[3] / 'de-server' / 'resident' / 'console.html'
ORIGIN = 'http://resident-console.test'
GRANT = 'fixture-console-grant'
INITIAL: dict[str, Any] = {
    'revision': 1,
    'profile': dict(name='销售助理甲', role='销售助理', agent='销售任务', soul='谨慎',
                    memory='只记授权事项', rules='金额须核对', owner='A-backup',
                    model='local', limit=20),
    'status': 'draft', 'host': '本机 WSL', 'device': '设备-42', 'version': '1.2.0-test',
    'heartbeat': '', 'workspace': '/fixture/销售工作区', 'used': 0,
}


class Fixture:
    def __init__(self):
        self.state = deepcopy(INITIAL)
        self.calls = []
        self.denied = []
        self.failure = None
        self.im_referers = []
        self.im_url = ORIGIN + '/im-fixture'

    def respond(self, route):
        req = route.request
        url = urlsplit(req.url)
        if f'{url.scheme}://{url.netloc}' != ORIGIN or url.query:
            self.denied.append(req.url)
            route.abort()
            return
        path = url.path
        if path == '/' and req.method == 'GET':
            if CONSOLE.is_file():
                route.fulfill(status=200, content_type='text/html; charset=utf-8', body=CONSOLE.read_bytes(), headers={
                    'Content-Security-Policy': "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                    "connect-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
                })
            else:
                route.fulfill(status=404, body='console.html not implemented')
            return
        if path == '/im-fixture' and req.method == 'GET':
            self.im_referers.append((req.headers.get('referer'), req.headers.get('authorization')))
            route.fulfill(status=200, content_type='text/html', body='<title>Fixture IM</title><h1>Fixture IM</h1>')
            return
        if path not in ('/state', '/save', '/onboard', '/pause', '/resume', '/restart', '/retire', '/chat'):
            self.denied.append(req.url)
            route.abort()
            return
        body = req.post_data_json if req.post_data else None
        self.calls.append((req.method, path, req.headers.get('authorization'), body))
        if req.headers.get('authorization') != f'Bearer {GRANT}':
            route.fulfill(status=403, json={'error': 'AUTH'})
            return
        if self.failure and self.failure[0] == path:
            _, status, result = self.failure
            self.failure = None
            if status is None:
                route.abort('failed')
            elif isinstance(result, str):
                route.fulfill(status=status, content_type='text/plain', body=result)
            else:
                route.fulfill(status=status, json=result)
            return
        if path == '/state' and req.method == 'GET':
            route.fulfill(json=self.state)
            return
        if req.method != 'POST' or not isinstance(body, dict) or body.get('revision') != self.state['revision']:
            route.fulfill(status=409, json={'error': 'STALE_REVISION'})
            return
        keys = {'revision', 'profile'} if path == '/save' else {'revision'}
        if path=='/onboard' and self.state['profile']['model']=='online':keys.add('shareProfile')
        if body.keys() != keys or not req.headers.get('content-type', '').startswith('application/json'):
            route.fulfill(status=400, json={'error': '请求体不符合契约'})
            return
        if path == '/chat':
            route.fulfill(json={'imUrl': self.im_url})
            return
        if path == '/save':
            self.state['profile'] = body['profile']
        else:
            self.state['status'] = {
                '/onboard': 'running', '/pause': 'paused', '/resume': 'running',
                '/restart': 'running', '/retire': 'retired',
            }[path]
            self.state['heartbeat'] = '2026-12-15T12:36:00+08:00'
        self.state['revision'] += 1
        route.fulfill(json=self.state)


class ConsoleBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        cls.browser = cls.playwright.chromium.launch(
            channel='chrome', headless=True, args=['--proxy-server=http://127.0.0.1:9'])
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.fixture = Fixture()
        self.context = self.browser.new_context(service_workers='block', viewport={'width': 1440, 'height': 900})
        self.addCleanup(self.context.close)
        self.context.route('**/*', self.fixture.respond)
        self.page = self.context.new_page()
        self.page.set_default_timeout(4000)
        self.page_errors = []
        self.page.on('pageerror', lambda exc: self.page_errors.append(exc.message))
        self.page.on('console', lambda msg: self.page_errors.append(msg.text)
                     if msg.type == 'error' and 'Content Security Policy' in msg.text else None)

    def tearDown(self):
        self.assertEqual(self.fixture.denied, [], 'Unexpected route, query, or external asset')
        self.assertEqual(self.page_errors, [], 'Renderer emitted an uncaught error')

    def go(self, suffix='#' + GRANT):
        response = self.page.goto(ORIGIN + '/' + suffix)
        assert response is not None, 'Expected a new document navigation, not a hash change'
        self.assertEqual(response.status, 200, 'The packaged console must be served')
        expect(self.page.get_by_role('heading', name='数字员工', exact=True)).to_be_visible(timeout=4000)

    def load_draft(self):
        self.go()
        expect(self.status).to_have_text('草稿', timeout=4000)

    @property
    def status(self):
        return self.page.get_by_test_id('employee-status')

    def button(self, name):
        return self.page.get_by_role('button', name=name, exact=True)

    def field(self, name):
        return self.page.get_by_label(name, exact=True)

    def test_draft_and_lifecycle_with_real_clicks_and_new_tab(self):
        self.load_draft()
        self.assertEqual(self.page.url, ORIGIN + '/')
        self.assertEqual(self.fixture.calls, [('GET', '/state', 'Bearer ' + GRANT, None)])
        self.assertEqual(self.page.evaluate('() => [localStorage.length, sessionStorage.length, document.cookie]'), [0, 0, ''])
        for text in ('本机 WSL', '设备-42', '1.2.0-test', '/fixture/销售工作区'):
            expect(self.page.get_by_text(text, exact=True)).to_be_visible()
        expect(self.field('负责人')).to_have_value('A-backup')
        expect(self.page.get_by_test_id('usage')).to_have_text('0 / 20')
        self.field('员工名称').fill('销售助理乙')
        for label, value in [('岗位', '区域销售'), ('工作说明（AGENT）', '跟进订单'), ('行事风格（SOUL）', '简明'),
                             ('记忆约定（MEMORY）', '保留摘要'), ('行为规则（RULES）', '只回答销售')]:
            self.field(label).fill(value)
        expect(self.button('办理入职')).to_be_disabled()
        self.button('保存草稿').click()
        profile = dict(INITIAL['profile'], name='销售助理乙', role='区域销售', agent='跟进订单', soul='简明',
                       memory='保留摘要', rules='只回答销售')
        self.assertEqual(self.fixture.calls[-1], ('POST', '/save', 'Bearer ' + GRANT,
                                                {'revision': 1, 'profile': profile}))
        with self.page.expect_response(ORIGIN + '/state') as pending_read:
            self.button('刷新状态').click()
        self.assertEqual(pending_read.value.json()['profile'], profile)
        expect(self.field('员工名称')).to_have_value('销售助理乙')
        self.assertEqual(self.fixture.calls[-1], ('GET', '/state', 'Bearer ' + GRANT, None))
        self.button('办理入职').click()
        expect(self.status).to_have_text('运行中')
        expect(self.field('员工名称')).to_be_disabled()
        expect(self.page.get_by_text('2026-12-15T12:36:00+08:00', exact=True)).to_be_visible()
        with self.context.expect_page() as pending:
            self.button('打开负责人对话').click()
        tab = pending.value
        expect(tab.get_by_role('heading', name='Fixture IM')).to_be_visible()
        self.assertIsNone(tab.evaluate('window.opener'))
        self.assertEqual(self.fixture.im_referers, [(None, None)])
        tab.close()
        self.button('暂停').click()
        expect(self.status).to_have_text('已暂停')
        self.button('恢复运行').click()
        expect(self.status).to_have_text('运行中')
        self.button('重启').click()
        expect(self.page.get_by_text('重启请求已完成。', exact=True)).to_be_visible()
        self.button('办理离职').click()
        dialog = self.page.get_by_role('dialog', name='确认办理离职')
        expect(dialog).to_be_visible()
        expect(dialog.get_by_text('销售助理乙', exact=True)).to_be_visible()
        dialog.get_by_role('button', name='取消', exact=True).click()
        self.assertNotIn('/retire', [call[1] for call in self.fixture.calls])
        self.button('办理离职').click()
        dialog.get_by_role('button', name='确认离职', exact=True).click()
        expect(self.status).to_have_text('已离职')
        expect(self.button('打开负责人对话')).to_have_count(0)
        with self.context.expect_page() as history_tab:
            self.button('查看对话历史').click()
        expect(history_tab.value.get_by_role('heading', name='Fixture IM')).to_be_visible()
        history_tab.value.close()
        expect(self.status).to_have_text('已离职')
        self.assertEqual([(path, body) for method, path, _, body in self.fixture.calls if method == 'POST'], [
            ('/save', {'revision': 1, 'profile': profile}), ('/onboard', {'revision': 2}),
            ('/chat', {'revision': 3}), ('/pause', {'revision': 3}), ('/resume', {'revision': 4}),
            ('/restart', {'revision': 5}), ('/retire', {'revision': 6}), ('/chat', {'revision': 7}),
        ])
        self.assertEqual(self.fixture.state['status'], 'retired')

    def test_profile_consent_before_online_deployment(self):
        self.fixture.state['profile']['model']='online'
        self.load_draft()
        self.page.once('dialog',lambda box:box.dismiss())
        self.button('办理入职').click()
        self.assertNotIn('/onboard',[c[1] for c in self.fixture.calls])
        self.page.once('dialog',lambda box:box.accept())
        with self.page.expect_request('**/onboard') as event:self.button('办理入职').click()
        self.assertEqual(event.value.post_data_json,dict(revision=1,shareProfile=True))

    def test_online_only_text_and_limit_on_mobile(self):
        self.page.set_viewport_size({'width': 375, 'height': 667})
        self.page.emulate_media(reduced_motion='reduce')
        self.load_draft()
        self.field('模型模式').select_option('online')
        expect(self.page.get_by_text('在线推理可能计费；会向 api.weytoken.com 发送姓名、岗位、SOUL、AGENT、MEMORY、RULES、当前问题和公开网页摘要，不自动上传工作区文件。请勿填写密钥或未经授权的资料。', exact=True)).to_be_visible()
        expect(self.field('调用上限')).to_have_attribute('max', '100')
        self.field('调用上限').fill('101')
        self.button('保存草稿').click()
        self.assertEqual(len(self.fixture.calls), 1)
        self.field('调用上限').fill('100')
        self.button('保存草稿').click()
        expect(self.page.get_by_text('草稿已保存。', exact=True)).to_be_visible()
        self.assertEqual(self.fixture.calls[-1][3], {
            'revision': 1, 'profile': dict(INITIAL['profile'], model='online', limit=100),
        })
        for width, height in [(320, 640), (375, 667), (667, 375), (768, 1024), (1440, 900)]:
            self.page.set_viewport_size({'width': width, 'height': height})
            self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (width, height))
            self.assertGreaterEqual(self.button('保存草稿').bounding_box()['height'], 44)
        self.page.evaluate('scrollTo(0, 0)')
        expect(self.button('保存草稿')).to_be_in_viewport()

    def test_auth_failure_and_no_grant(self):
        self.go('')
        expect(self.page.get_by_role('alert')).to_contain_text('缺少访问授权')
        expect(self.button('办理入职')).to_be_disabled()
        self.assertEqual(self.fixture.calls, [])
        self.page.goto('about:blank')
        self.go('#grant=wrong-fixture-grant')
        expect(self.page.get_by_role('alert')).to_contain_text('授权无效或已过期')
        self.assertEqual(self.page.url, ORIGIN + '/')
        expect(self.button('刷新状态')).to_be_disabled()

    def test_service_errors_stale_revision_and_uncertain_dispatch(self):
        self.load_draft()
        self.field('员工名称').fill('未保存的草稿')
        self.fixture.failure = ('/save', 422, {'error': '无效配置 <b>请核对</b> ' + GRANT})
        self.button('保存草稿').click()
        alert = self.page.get_by_role('alert')
        expect(alert).to_contain_text('无效配置 <b>请核对</b>')
        expect(alert).not_to_contain_text(GRANT)
        self.assertEqual(alert.locator('b').count(), 0)
        expect(self.field('员工名称')).to_have_value('未保存的草稿')
        self.fixture.state['revision'] += 1
        self.button('保存草稿').click()
        expect(alert).to_contain_text('版本已更新')
        expect(self.button('保存草稿')).to_be_disabled()
        expect(self.field('员工名称')).to_have_value('未保存的草稿')
        self.page.once('dialog', lambda dialog: dialog.dismiss())
        self.button('刷新状态').click()
        expect(self.field('员工名称')).to_have_value('未保存的草稿')
        self.page.once('dialog', lambda dialog: dialog.accept())
        self.button('刷新状态').click()
        expect(self.field('员工名称')).to_have_value('销售助理甲')
        self.fixture.failure = ('/onboard', None, None)
        self.button('办理入职').click()
        expect(alert).to_contain_text('结果待核实')
        expect(self.button('办理入职')).to_be_disabled()
        self.assertEqual([call[1] for call in self.fixture.calls].count('/onboard'), 1)
        self.fixture.state.update(status='unknown', error='设备状态未确认')
        self.button('刷新状态').click()
        expect(self.status).to_have_text('状态未知')
        expect(alert).to_contain_text('设备状态未确认')
        for name in ('办理入职', '暂停', '恢复运行', '重启', '办理离职', '打开负责人对话'):
            expect(self.button(name)).to_be_disabled()

    def test_malformed_response_and_unsafe_chat_link_fail_closed(self):
        self.fixture.failure = ('/state', 200, 'not JSON')
        self.go()
        expect(self.page.get_by_role('alert')).to_contain_text('无法解析服务响应')
        expect(self.button('办理入职')).to_be_disabled()
        self.fixture.state['status'] = 'running'
        self.fixture.im_url = 'javascript:document.body.textContent="不应运行"'
        self.button('刷新状态').click()
        expect(self.status).to_have_text('运行中')
        self.button('打开负责人对话').click()
        expect(self.page.get_by_role('alert')).to_contain_text('聊天链接无效')
        self.assertEqual(len(self.context.pages), 1)
        self.assertEqual(self.fixture.im_referers, [])

    def test_success_http_without_requested_transition_stays_unconfirmed(self):
        self.fixture.state.update(status='running', used=2)
        self.go()
        expect(self.status).to_have_text('运行中')
        self.fixture.failure = ('/pause', 200, dict(self.fixture.state, revision=2))
        self.button('暂停').click()
        expect(self.page.get_by_role('alert')).to_contain_text('结果待核实')
        expect(self.button('暂停')).to_be_disabled()
        expect(self.button('重启')).to_be_disabled()
        expect(self.page.get_by_text('暂停请求已完成。', exact=True)).to_have_count(0)
        self.assertEqual([call[1] for call in self.fixture.calls].count('/pause'), 1)
        self.fixture.failure = ('/state', 409, dict(self.fixture.state, error='TARGET_DRIFT'))
        self.button('刷新状态').click()
        expect(self.page.get_by_role('alert')).to_contain_text('运行设备与管理记录不一致')
        expect(self.button('暂停')).to_be_disabled()
        self.button('刷新状态').click()
        expect(self.button('暂停')).to_be_enabled()

    def test_draft_has_no_file_authorization(self):
        self.load_draft()
        self.assertEqual(self.page.locator('#skill,#region,input[type=file]').count(),0)
        expect(self.button('办理入职')).to_be_enabled()

if __name__ == '__main__':
    unittest.main()
