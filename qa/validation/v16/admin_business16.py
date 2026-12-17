"""Disposable stack only. No user tenant or browser profile."""
from playwright.sync_api import sync_playwright,expect

def verify(page,url,token):
    page.goto(url)
    expect(page.locator('#login')).to_contain_text('超级管理员')
    page.locator('#auth input').fill(token);page.locator('#auth button').click()
    expect(page.locator('#platform')).to_be_visible()
    expect(page.locator('[name=adminName],[name=limit]')).to_have_count(0)
    for name in ['北区测试','南区测试']:
        page.locator('#createTenant input').fill(name);page.locator('#createTenant button').click()
        expect(page.locator('#tenantPicker option:checked')).to_have_text(name)
        expect(page.locator('#departments')).not_to_contain_text('北区业务')
        page.locator('#createDepartment input').fill(name[:2]+'业务');page.locator('#createDepartment button').click()
        expect(page.locator('#departments')).to_contain_text(name[:2]+'业务')
    page.locator('#tenantPicker').select_option(label='北区测试')
    expect(page.locator('#departments')).to_contain_text('北区业务')
    expect(page.locator('#departments')).not_to_contain_text('南区业务')
    expect(page.locator('[name=modelName]')).to_have_value('openai/gpt-6.2-sol')
    expect(page.locator('#modelHint')).to_contain_text('未授权')
    page.locator('[name=modelName]').select_option('qwen2.5:1.5b')
    expect(page.locator('#pluginBox input[value=tool-fs],#pluginBox input[value=tool-todo],#pluginBox input[value=tool-fs-search]')).to_have_count(0)
    page.once('dialog',lambda d:d.accept());page.locator('#tenants .line').filter(has_text='南区测试').get_by_text('删除企业').click()
    expect(page.locator('#tenantPicker option')).to_have_count(2)
    expect(page.locator('#departments')).to_contain_text('北区业务')

    page.locator('#createMember input').fill('测试成员');page.locator('#createMember button').click()
    expect(page.locator('dialog')).to_be_visible();member=page.locator('#issued').input_value();page.locator('#saved').click()
    expect(page.locator('#members')).to_contain_text('测试成员')
    page.locator('[name=modelName]').select_option('qwen2.5:1.5b')
    page.locator('#onboard [name=name]').fill('小林');page.locator('#onboard [name=role]').fill('销售')
    page.locator('#onboard button').click();expect(page.locator('#employees')).to_contain_text('运行中',timeout=45000)
    page.locator('#employees').get_by_text('查询用量').click();expect(page.locator('#employees output')).to_contain_text('累计调用')
    page.once('dialog',lambda d:d.accept());page.locator('#tenants .line').filter(has_text='北区测试').get_by_text('删除企业').click()
    expect(page.locator('#error')).to_contain_text('离职')
    return member,page.locator('#employees article').get_attribute('data-id')

if __name__=='__main__':
    from resident_e2e import Trial
    from types import SimpleNamespace
    import time
    class Browser(Trial):
        def run(self):
            self.up()
            with sync_playwright() as pw:
                b=pw.chromium.launch(channel='chrome');page=b.new_page();page.on('pageerror',lambda e:print(str(e)[:140]));page.on('response',lambda r:print(r.url.split('/')[-1],r.status) if '/api/' in r.url else None)
                try:self.member,key=verify(page,'http://127.0.0.1:'+str(self.ports['server']),self.env['DE_BOOTSTRAP_TOKEN'])
                except Exception:
                    print(page.locator('#error').inner_text());raise
                finally:b.close()
            self.record('admin',bool(key));mid=self.api('send',employee=key,text='请只回复：QAOK')['id']
            for _ in range(100):
                rows=[r for r in self.api('history',employee=key)['rows'] if r['author']==key and r['quote']==mid]
                if rows:break
                time.sleep(.5)
            print('reply',[r['body'][:60] for r in rows]);print('tools',[e['toolnames'] for e in self.events]);self.record('reply',len(rows)==1 and 'QAOK' in rows[0]['body'])
    trial=Browser(SimpleNamespace(worker='weyai-de16-worker:superqa',server='weyai-de16-server:superqa',im='weyai-de16-im:offline-d1c484d9a1dbd973',wait=130));trial.execute();assert trial.report['passed']
