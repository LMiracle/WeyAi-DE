"""Two real tenants; same names, different IDs, offline file mutations in disposable volumes."""
import json,secrets,sys
from resident_e2e import ROOT,sales_model,observer,check
from team_native16 import Team
sys.path.insert(0,str(ROOT/'deploy/enterprise16'))
from tenant_files16 import transfer

class Selective(Team):
    def file(self,n,value=''):
        code="from pathlib import Path;import sys;p=Path('/data/employee/files/receipt.txt');print(p.write_text(sys.argv[1]) if sys.argv[1] else p.read_text())"
        return self.docker('exec',self.compose('ps','-q','worker'+str(n)),'python3','-IB','-c',code,value)
    def run(self):
        self.up();people=[]
        for n in (1,2):
            self.admin=self.env['DE_BOOTSTRAP_TOKEN'];org=self.api('createTenant',name='Tenant'+str(n),adminName='Admin');self.admin=org['token']
            dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
            key=self.api('onboard',name='Lin',role='Sales',owner=self.api('me')['member'],plugins=['tool-fs'],limit=8,modelName=sales_model.MODEL)['id']
            self.api('pause',id=key);people.append((org['id'],key,self.admin));self.file(n,'old-'+str(n))
        a,b=[p[0] for p in people];self.report['bindings']=[p[:2] for p in people]
        check(a!=b and people[0][1]!=people[1][1],'distinct')
        name='de16files-'+secrets.token_hex(10);self.report['backup']=name
        def reject(label,fn,expected):
            try:fn()
            except ValueError as e:self.record(label,str(e)==expected)
            else:raise RuntimeError(label)
        reject('live_denied',lambda:transfer('pack',self.project,a,name),'ACTIVE_VOLUME')
        self.compose('stop');pin=transfer('pack',self.project,a,name);self.report['digest']=pin
        self.up();new=['new-'+secrets.token_hex(6) for _ in people]
        for n,v in enumerate(new,1):self.file(n,v)
        self.compose('stop')
        reject('tenant_denied',lambda:transfer('restore',self.project,b,name,pin),'BACKUP_SCOPE')
        reject('digest_denied',lambda:transfer('restore',self.project,a,name,'0'*64),'BAD_DIGEST')
        self.up();self.record('reject_unchanged',[self.file(i) for i in (1,2)]==new);self.compose('stop')
        undo=name+'-undo';self.report['undo']=transfer('restore',self.project,a,name,pin)
        self.compose('down');self.up();values=[self.file(i) for i in (1,2)]
        self.report.update(new=new,observed=values);self.record('selective',values==['old-1',new[1]])
        for tenant,key,self.admin in people:
            self.record('bound_'+tenant,self.api('inspect',id=key)['status']=='paused' and self.api('state')['employees'][0]['id']==key)
        self.compose('stop');self.report['redo']=transfer('restore',self.project,a,undo,self.report['undo']);self.up()
        self.record('rollback',[self.file(i) for i in (1,2)]==new)
        for v in [name,undo,undo+'-undo']:
            check(self.docker('volume','inspect','-f','{{index .Labels "de16.source"}}',v)==self.project,'scope')
            check(not self.docker('ps','-aq','--filter','volume='+v),'busy');self.docker('volume','rm',v)
        self.record('archives_removed',not self.docker('volume','ls','-q','--filter','label=de16.source='+self.project))

    def execute(self):
        tags=['weyai-de16-worker:autoqa','weyai-de16-server:pauseqa','weyai-de16-im:shareqa']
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
    t=Selective(None);path=ROOT/'dist/dsh16'/('tenant-files-'+t.project+'.json');print(path,flush=True)
    try:t.execute()
    except Exception as exc:
        t.report['errors'].append([t.stage,type(exc).__name__]);raise
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])