"""Optional local browser check: uv run --offline --no-project --with playwright python -B de-server/tenant/browser_workspace16.py"""
import json
import os
import secrets
import threading
from playwright.sync_api import sync_playwright, expect
from console16 import serve
from org16 import Org
from test_workspace16 import Workspace


def run(test):
    root=secrets.token_hex(32)
    org=Org(test.path/'org.sqlite',root)
    tenant=org.dispatch(root,'createTenant',dict(name='Example',adminName='Admin'))
    token=tenant['token']
    dept=org.dispatch(token,'createDepartment',dict(name='QA'))
    member=org.dispatch(token,'createMember',dict(name='Owner',department=dept['id']))
    os.environ['DE_MODEL_REMOTE_TENANT']=tenant['id']
    with serve(('127.0.0.1',0),test.path,root,send=lambda x:None) as server:
        base='http://127.0.0.1:'+str(server.server_port)
        server.retry()
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            with sync_playwright() as pw:
                chrome=pw.chromium.launch(channel='chrome',args=['--proxy-server=http://127.0.0.1:1','--proxy-bypass-list=127.0.0.1','--disable-background-networking'])
                try:
                    page=chrome.new_page(viewport={'width':375,'height':850})
                    page.set_default_timeout(6000)
                    page.route('**/*',lambda r:r.continue_() if r.request.url.startswith(base+'/') else r.abort())
                    for other in (root,member['token']):
                        headers={'Authorization':'Bearer '+other}
                        assert page.request.post(base+'/api/onboard',headers=headers,data=test.body).status==403
                        assert 'dshWorkspaceModels' not in page.request.post(base+'/api/state',headers=headers,data={}).json()
                    page.goto(base)
                    page.get_by_label('管理凭证').fill(token)
                    page.get_by_text('登录',exact=True).click()
                    model=page.locator('[name=modelName]')
                    model.select_option('openai/qa')
                    consent=page.locator('[name=dshWorkspace]')
                    plugin=page.locator('[value=tool-fs]')
                    expect(consent).not_to_be_checked()
                    expect(plugin).to_be_hidden()
                    consent.check();plugin.check()
                    model.select_option('qwen2.5:1.5b');expect(consent).to_be_hidden()
                    model.select_option('openai/qa');expect(consent).not_to_be_checked()
                    consent.check();expect(plugin).not_to_be_checked()
                    page.get_by_label('员工姓名').fill('Demo')
                    page.get_by_label('岗位',exact=True).fill('QA')
                    submit=page.get_by_text('确认入职')
                    submit.click();expect(page.locator('#error')).to_contain_text('插件')
                    plugin.check()
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    page.once('dialog',lambda d:d.dismiss());submit.click()
                    test.grant.assert_not_called()
                    page.once('dialog',lambda d:d.accept())
                    with page.expect_response(base+'/api/onboard') as receipt:submit.click()
                    assert receipt.value.ok,receipt.value.text()
                    expect(page.locator('article')).to_contain_text('外部模型可处理上下文与文件')
                    assert test.boot['dshWorkspace'] is True and test.boot['plugins']==['tool-fs']
                    state=page.request.post(base+'/api/state',headers={'Authorization':'Bearer '+token},data={}).json()
                    assert state['employees'][0]['dshWorkspace'] is True and 'sealedGrant' not in json.dumps(state)
                    print('PASS enterprise console, permission denials, explicit consent, reset, cancel, plugin selection, persisted state')
                finally:chrome.close()
        finally:
            server.shutdown()
            thread.join()


if __name__=='__main__':
    fixture=Workspace()
    try:
        fixture.setUp()
        run(fixture)
    finally:fixture.doCleanups()
