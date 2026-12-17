"""uv run --no-project --with playwright python ui_fixture.py [screenshot_directory]"""
import sys
from pathlib import Path
from time import monotonic
from playwright.sync_api import sync_playwright, expect


def exercise(browser, client):
    ctx = browser.new_context(viewport=dict(width=1280, height=800), reduced_motion='reduce')
    page = ctx.new_page()
    page.set_default_timeout(6000)
    errors, polls, writes, exits = [], [], [], []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    people = [dict(id='a', name='数据分析师', role='经营分析', status='paired'),
              dict(id='b', name='文案助手', role='市场运营', status='paired'),
              dict(id='c', name='运营专员', role='内容运营', status='retired')]
    rooms = {'': [], 'a': [dict(id='1', author='u', body='请整理本周的销售数据。', files=[]),
                          dict(id='2', author='a', body='已按区域汇总，详见附件。', quote='1', files=['周报.md'])], 'b': [], 'c': []}

    def route(r):
        req = r.request
        path = req.url.removeprefix('https://im.test')
        if path in ('/', '/?desktop=1'):
            return r.fulfill(path=Path(__file__).with_name('index.html'), content_type='text/html')
        if path == '/authorize':
            return r.fulfill(content_type='text/html', body='SSO')
        if path == '/favicon.ico':
            return r.fulfill(status=204)
        assert req.method == 'POST', path
        body = req.post_data_json if req.post_data else {}
        if path == '/sso/start':
            assert body == {'client': client}
            return r.fulfill(json=dict(url='https://im.test/authorize', nonce='challenge'))
        if path == '/sso/poll':
            assert body == dict(nonce='challenge')
            polls.append(monotonic())
            return r.fulfill(json=dict(pending=True) if len(polls)==1 else dict(session='fixture'))
        assert req.headers['authorization'] == 'Bearer fixture'
        if path == '/sso/logout':
            exits.append(True)
            return r.fulfill(json=dict(ok=True))
        if path == '/member/me':
            return r.fulfill(json=dict(member='u', name='林青', department='销售部', people=people))
        room = body['employee']
        if path == '/member/history':
            return r.fulfill(json=dict(rows=rooms[room] if not body['archive'] else [dict(id='3',author='a',body='存档消息',files=[])]))
        if path == '/member/download':
            assert body == dict(employee='a',mid='2',index=0,archive=False)
            return r.fulfill(json=dict(name='周报.md', data='YWJj'))
        assert path == '/member/send'
        if body['text']=='拒绝':
            return r.fulfill(status=403,json=dict(error='FORBIDDEN'))
        writes.append(body)
        rooms[room].append(dict(id=str(10+len(writes)),author='u',body=body['text'],files=[]))
        r.fulfill(json=dict(id=rooms[room][-1]['id']))

    def shot(name):
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        if len(sys.argv)>1:
            page.screenshot(path=Path(sys.argv[1])/(name+'.png'))

    ctx.route('**/*',route)
    page.goto('https://im.test/'+('?desktop=1' if client=='desktop' else ''))
    q = page.locator
    click = lambda name: page.get_by_role('button',name=name,exact=True).click()
    assert not q('input[type=password]').count()
    with ctx.expect_page() as opened:
        click('进入企业空间')
    expect(opened.value).to_have_url('https://im.test/authorize')
    opened.value.close()
    expect(q('#chat')).to_be_visible(timeout=8500)
    assert len(polls)==2 and 1.85 < polls[1]-polls[0] < 3
    if client=='web':
        assert q('.rail').bounding_box()['width']==72 and q('.sidebar').bounding_box()['width']==292
        q('#send textarea').fill('群里好')
        q('#send textarea').press('Enter')
        expect(q('.messages')).to_contain_text('群里好')
        assert writes[-1]==dict(employee='',text='群里好')
        click('通讯录')
        q('#search').fill('分析')
        expect(q('.session')).to_have_count(1)
        q('.session').click()
        expect(q('.messages')).to_contain_text('周报.md')
        shot('desktop')
        page.set_viewport_size(dict(width=375,height=812))
        shot('narrow')
        with page.expect_download() as f:
            q('.file-card').click()
        assert f.value.path().read_bytes()==b'abc'
        q('#attachment').set_input_files(dict(name='a.txt',mimeType='text/plain',buffer=b'abc'))
        q('#send textarea').fill('核对')
        click('发送')
        expect(q('.messages')).to_contain_text('核对')
        assert writes[-1]['file']['dataBase64']=='YWJj'
        q('#archive').check()
        expect(q('.messages')).to_contain_text('存档消息')
        expect(q('#send')).to_be_hidden()
        q('#archive').uncheck()
        click('转交副本')
        q('#target').select_option('b')
        q('#task').fill('请润色')
        click('确认转交')
        expect(q('.messages')).to_contain_text('请润色')
        assert writes[-1]==dict(employee='b',text='请润色',share=dict(source='a',mid='2',index=0))
        q('#send textarea').fill('拒绝')
        click('发送')
        expect(q('#hint')).to_contain_text('权限')
        expect(q('#send textarea')).to_have_value('拒绝')
        click('返回列表')
        q('.session').filter(has_text='运营专员').click()
        expect(q('#send')).to_be_hidden()
        click('知识库')
        expect(q('#knowledge')).to_contain_text('企业知识库未授权')
        expect(q('#knowledge button')).to_have_count(0)
        shot('knowledge')
    click('退出登录')
    expect(q('#login')).to_be_visible()
    assert exits==[True] and not errors, errors
    ctx.close()
    print(client,'PASS',len(writes),'writes')


if __name__=='__main__':
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome')
        try:
            print('Chrome',browser.version)
            for mode in ('web','desktop'):
                exercise(browser,mode)
        finally:
            browser.close()
