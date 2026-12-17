"""Two real tenants; same names, different IDs, read-only IM archive in disposable volumes."""
import json,secrets,sys,time,base64,tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright
from resident_e2e import ROOT,sales_model,observer,check
from team_native16 import Team
sys.path.insert(0,str(ROOT/'deploy/enterprise16'))
from im_archive16 import transfer

class Selective(Team):
    def ask(self,key,text):
        idx=len(self.events);mid=self.api('send',employee=key,text=text)['id']
        for _ in range(100):
            rows=self.api('history',employee=key)['rows']
            replies=[r for r in rows if r.get('quote')==mid and r['author']==key]
            if replies:break
            time.sleep(1)
        check(len(replies)==1 and len(self.events)==idx+1,'quote or model count')
        reply=replies[0]['body'];self.report['turns'].append(dict(origin=mid,answer=reply))
        return reply,str(self.events[idx]['messages']),rows
    def run(self):
        self.up();people=[];history=[]
        data=('claim-'+secrets.token_hex(6)).encode()
        for n in (1,2):
            self.admin=self.env['DE_BOOTSTRAP_TOKEN'];org=self.api('createTenant',name='Team'+str(n),adminName='Admin');self.admin=org['token']
            dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
            other=self.api('createMember',department=dep,name='Other')
            key=self.api('onboard',name='Lin',role='Ops',owner=self.api('me')['member'],plugins=['tool-fs'],limit=8,modelName=sales_model.MODEL)['id']
            people.append((org['id'],key,self.admin,self.member,other))
            self.ask(key,'请只回复收到'+secrets.token_hex(4));self.api('pause',id=key)
            mid=self.api('send',employee=key,text='存档',file=dict(name='claim.txt',mime='text/plain',dataBase64=base64.b64encode(data).decode()))['id']
            self.api('send',text='group-'+str(n));history.append((mid,self.api('history',employee=key)['rows']))
        a,b=[x[0] for x in people]
        with tempfile.TemporaryDirectory(dir=ROOT/'dist/dsh16') as tmp:
            archive=Path(tmp)/'im.json';pin=transfer('pack',self.project,a,archive)
            self.report.update(digest=pin,tenant=a)
            for _,key,self.admin,self.member,other in people:
                self.api('send',employee=key,text='after-'+key)
            self.admin=people[0][2];department=self.api('state')['departments'][0]['id']
            late=self.api('createMember',department=department,name='Late')['token']
            self.api('setMember',id=people[0][4]['id'],active=False)
            for tenant,digest,reason in [(a,'0'*64,'BAD_DIGEST'),(b,pin,'BACKUP_SCOPE')]:
                try:transfer('restore',self.project,tenant,archive,digest)
                except ValueError as e:self.record(reason,str(e)==reason)
                else:raise AssertionError(reason)
            self.member=people[0][3];self.api('history',archive=True,status=404)
            transfer('restore',self.project,a,archive,pin)
        self.compose('down');self.up()
        for i,(_,key,self.admin,self.member,other) in enumerate(people):
            live=self.api('history',employee=key)['rows'];mid,old=history[i]
            self.record('live_'+str(i),live[:-1]==old and live[-1]['body']=='after-'+key)
            if i:
                self.api('history',employee=key,archive=True,status=404)
                self.api('download',employee=people[0][1],archive=True,mid=history[0][0],index=0,status=404)
            else:
                self.member=late;self.api('history',archive=True,status=404)
                self.api('download',employee=key,archive=True,mid=mid,index=0,status=404)
                self.member=people[0][3];self.api('send',employee=key,archive=True,text='denied',status=403)
                self.record('access_control',True)
                rows=self.api('history',employee=key,archive=True)['rows']
                self.record('history',rows==old and any(r['quote']==old[0]['id'] for r in rows))
                self.record('group',any(r['body']=='group-1' for r in self.api('history',archive=True)['rows']))
                self.record('bytes',base64.b64decode(self.api('download',employee=key,archive=True,mid=mid,index=0)['data'])==data)
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(channel='chrome');p=browser.new_page();p.goto('http://127.0.0.1:'+str(self.ports['member']))
                    p.locator('#login input').fill(self.member);p.locator('#login button').click();p.locator('#room').select_option(key)
                    p.locator('#archive').check();p.locator('#send').wait_for(state='hidden')
                    with p.expect_download() as download:p.get_by_role('button',name='claim.txt').click()
                    p.locator('main').screenshot(path=str(path.with_suffix('.png')))
                    self.record('chrome',download.value.path().read_bytes()==data and not p.get_by_text('after-'+key).count())
                    browser.close()
                self.member=other['token'];self.api('history',archive=True,status=401);self.member=people[0][3]
                self.record('archive_persisted',self.api('history',employee=key,archive=True)['rows']==old)
            self.api('resume',id=key);self.ask(key,'请回复 READY')
            self.record('no_replay_'+str(i),self.api('inspect',id=key)['used']==2 and len(self.api('history',employee=key)['rows'])==len(live)+2)
        self.record('isolation',len(self.events)==4)

    def execute(self):
        tags=['weyai-de16-worker:autoqa','weyai-de16-server:pauseqa','weyai-de16-im:archiveqa']
        pins={tag:self.docker('image','inspect','-f','{{.Id}}',tag) for tag in tags}
        services={}
        for name in ('worker1','worker2','server','member','im'):
            role='worker' if name.startswith('worker') else 'server' if name=='member' else name
            tag,=[k for k in pins if k.startswith('weyai-de16-'+role+':')]
            check(self.docker('image','inspect','-f','{{.Id}}',tag)==pins[tag],'pin');services[name]=dict(image=pins[tag])
        self.report['images']=pins;self.overlay=json.dumps(dict(services=services))
        self.events=[]
        with sales_model.local() as local,observer(local,self.events) as url:
            self.env['DE_MODEL_URL']=url
            try:self.run()
            finally:
                self.compose('down','-v');self.record('cleanup',not any(self.docker(*args,'--filter','label=com.docker.compose.project='+self.project) for args in [('ps','-aq'),('volume','ls','-q'),('network','ls','-q')]))
        self.report['passed']=all(self.report['checks'].values())

if __name__=='__main__':
    t=Selective(None);path=ROOT/'dist/dsh16'/('tenant-im-'+t.project+'.json');print(path,flush=True)
    try:t.execute()
    except Exception as exc:
        t.report['errors'].append([t.stage,type(exc).__name__]);raise
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])