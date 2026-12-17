"""Observe offline lease expiry from the real management console, no pause API."""
import json,sys,time
from types import SimpleNamespace
from expiry16 import Expiry,LEASE,ROOT,check,Events
from playwright.sync_api import sync_playwright

class Console(Expiry):
    def run(self):
        self.env['DE_LOCAL_MODELS']=Events.model;self.report.update(model=Events.model,digest=None);self.up()
        self.admin=self.env['DE_BOOTSTRAP_TOKEN'];self.admin=self.api('createTenant',name='QA',adminName='Admin')['token']
        dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
        key=self.api('onboard',owner=self.api('me')['member'],name='Lin',role='Sales',limit=12,modelName=Events.model,plugins=['tool-bash'])['id']
        end=int(self.docker('exec','-i',self.ids['worker1'],'python3','-IB','-',stdin=LEASE.replace('+55','+12')))
        self.compose('stop','server')
        self.record('offline',self.docker('inspect','-f','{{.State.Running}}',self.ids['server'])=='false')
        time.sleep(max(0,end+2-self.snapshot()['now']))
        self.record('local_pause',self.snapshot()['status']=='paused')
        self.up()
        def status():return self.api('state')['employees'][0]['status']
        for _ in range(25):
            if status()=='paused':break
            time.sleep(1)
        live=self.api('inspect',id=key)
        self.report.update(fleet=status(),worker=live['status'])
        self.record('automatic',status()==live['status']=='paused' and live['leaseExpired'])
        check(self.report['checks']['automatic'],'fleet stale: '+status()+' vs '+live['status'])
        self.compose('restart','server');self.up()
        self.record('persisted',status()=='paused')
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',args=['--disable-background-networking'])
            p=browser.new_page();errors=[];writes=[]
            p.on('pageerror',lambda e:errors.append(str(e)))
            p.on('request',lambda r:writes.append(r.url.split('/')[-1]) if r.url.endswith(('/pause','/resume')) else None)
            p.goto('http://127.0.0.1:'+str(self.ports['server']))
            p.locator('#auth input').fill(self.admin);p.locator('#auth button').click()
            row=p.locator('#employees article').filter(has_text='Lin')
            row.get_by_text('已暂停',exact=True).wait_for();row.screenshot(path=str(path.with_suffix('.png')))
            with p.expect_response('**/api/resume') as res:row.get_by_role('button',name='恢复',exact=True).click()
            check(res.value.ok and res.value.request.post_data_json==dict(id=key),'resume')
            row.get_by_text('运行中',exact=True).wait_for()
            self.record('chrome',not errors and writes==['resume'] and status()=='running' and not self.api('inspect',id=key)['leaseExpired'])
            draft=p.locator('#onboard input[name=name]');draft.fill('草稿保留')
            self.docker('exec','-i',self.ids['worker1'],'python3','-IB','-',stdin=LEASE.replace('+55','+8'))
            row.get_by_text('已暂停',exact=True).wait_for(timeout=35000)
            self.record('live_update',status()=='paused' and self.snapshot()['status']=='paused' and draft.input_value()=='草稿保留' and writes==['resume'])
            with p.expect_response('**/api/resume') as res:row.get_by_role('button',name='恢复',exact=True).click()
            row.get_by_text('运行中',exact=True).wait_for()
            self.record('second_resume',res.value.ok and writes==['resume','resume'] and not errors and status()=='running')
            browser.close()
        calls=0
        follow=self.api('send',employee=key,text='现在只回复 READY，不要操作文件。')['id']
        for _ in range(150):
            rows=self.api('history',employee=key)['rows']
            answers=[r for r in rows if r['author']==key]
            if answers:break
            time.sleep(1)
        self.report.update(follow=follow,answers=answers)
        self.record('renewed',len(answers)==1 and answers[0].get('quote')==follow and 'READY' in answers[0]['body'])
        self.record('no_replay',len(self.events)==calls+1 and not self.snapshot()['late'])
        self.api('retire',id=key)

if __name__=='__main__':
    t=Console(SimpleNamespace(server=sys.argv[2],worker=sys.argv[1],im='weyai-de16-im:offline-d1c484d9a1dbd973'))
    t.events=Events();path=ROOT/'dist/dsh16'/('lease-console-'+t.project+'.json');print(path,flush=True)
    try:t.execute()
    finally:path.write_text(json.dumps(t.report,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])