"""Disposable two-worker stack; no real vendor traffic or credentials."""
import json,secrets,tempfile
from pathlib import Path
from resident_e2e import Trial,ROOT
from playwright.sync_api import sync_playwright,expect
class Keys(Trial):
    def compose(self,*args):
        if args[0]=='up':args=(*args,'worker2')
        return super().compose(*args)
    def provision(self,wrap):
        images={role:self.docker('image','inspect','-f','{{.Id}}','weyai-de16-'+role+':'+('offline-d1c484d9a1dbd973' if role=='im' else 'route17')) for role in ('worker','server','im')}
        services={k:dict(image=images[v]) for k,v in [('worker1','worker'),('worker2','worker'),('member','server'),('im','im'),('server','server')]}
        self.env['DE_MODEL_URL']='http://host.docker.internal:18673'
        for k in ('worker1','worker2','server'):
            services[k].update(secrets=['de_slot_wrap'])
        self.overlay=json.dumps(dict(services=services,secrets=dict(de_slot_wrap=dict(file=str(wrap)))))
        self.up();self.admin=self.env['DE_BOOTSTRAP_TOKEN'];tenant=self.api('createTenant',name='QA')['id']
        def api(op,**kw):return self.api(op,tenantId=tenant,**kw)
        dep=api('createDepartment',name='QA')['id'];member=api('createMember',name='QA',department=dep)
        secrets_=[secrets.token_hex(20) for _ in range(2)]
        with sync_playwright() as pw:
            b=pw.chromium.launch(channel='chrome');p=b.new_page();p.set_default_timeout(25000)
            p.goto('http://127.0.0.1:'+str(self.ports['server']));p.locator('#auth input').fill(self.admin);p.locator('#auth button').click();p.locator('#tenantPicker').select_option(tenant)
            expect(p.locator('#setBaseUrl button')).to_be_enabled()
            p.locator('#setBaseUrl input').fill('https://qa.invalid/v1/');p.once('dialog',lambda d:d.accept())
            with p.expect_response('**/api/setBaseUrl') as save:p.locator('#setBaseUrl button').click()
            assert save.value.ok and self.api('state')['provider']['url']=='https://qa.invalid/v1'
            expect(p.locator('#routeStatus')).to_contain_text('https://qa.invalid/v1')
            for i,n in enumerate(['一','重复','二']):
                expect(p.locator('#employeeProvider')).to_be_visible();p.locator('#onboard [name=name]').fill(n);p.locator('#onboard [name=role]').fill('销售')
                p.locator('[name=apiKey]').fill(secrets_[int(i==2)]);p.locator('[name=dshWorkspace]').check();p.once('dialog',lambda d:d.accept())
                with p.expect_response('**/api/onboard') as event:p.locator('#onboard button').click()
                res=event.value;print(i,res.status,res.json().get('error'));expect(p.locator('[name=apiKey]')).to_have_value('')
                if i==1:assert res.json().get('error')=='KEY_IN_USE'
                else:
                    assert res.ok
                    expect(p.locator('#employees article')).to_have_count(1 if i==0 else 2)
            b.close()
        self.api('setBaseUrl',url='https://second.invalid/v1')
        for _ in range(2):
            assert self.api('state')['provider']['url']=='https://second.invalid/v1'
            state=api('state');assert len(state['employees'])==2
            for e in state['employees']:
                x=api('inspect',id=e['id']);print(x['status'],x['sealed'],x['dshWorkspace']);assert x['sealed'] and x['dshWorkspace'] and x['status']=='running'
                assert not any(s in str([state,x]) for s in secrets_)
            if not _:self.compose('down');self.up()
        print('PASS per-employee enrollment, denial, readback, restart')
if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=ROOT/'dist') as folder:
        wrap=Path(folder)/'wrap';wrap.write_bytes(secrets.token_bytes(32));t=Keys(None)
        try:t.provision(wrap)
        finally:
            if hasattr(t,'overlay'):t.compose('down','-v')
