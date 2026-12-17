"""Two real tenants; same names, different IDs, directory moves, revocations and IM reconciliation in disposable volumes."""
import json,secrets,sys,time
from resident_e2e import ROOT,sales_model,observer,check
from team_native16 import Team
sys.path.insert(0,str(ROOT/'deploy/enterprise16'))
from tenant_files16 import transfer

class Selective(Team):
    def run(self):
        self.up();orgs=[]
        for n in (1,2):
            self.admin=self.env['DE_BOOTSTRAP_TOKEN'];org=self.api('createTenant',name='Tenant'+str(n),adminName='Admin');self.admin=org['token']
            old=self.api('createDepartment',name='Ops')['id'];new=self.api('createDepartment',name='Sales',parent=old)['id']
            person=self.api('createMember',department=old,name='Lin');off=self.api('createMember',department=old,name='Disabled')
            orgs.append((org,old,new,person,off))
        a,b=[p[0]['id'] for p in orgs];self.report['tenants']=[a,b]
        name='de16files-'+secrets.token_hex(10);self.report['backup']=name
        def move(snapshot,action,tenant=a,pin=''):
            return transfer(action,self.project,tenant,snapshot,pin,directory=True)
        self.compose('stop');pin=move(name,'pack');self.up();after=[]
        for org,old,new,person,off in orgs:
            self.admin=org['token'];self.member=person['token']
            self.api('moveMember',id=person['id'],department=new);self.api('setMember',id=off['id'],active=False)
            late=self.api('createMember',department=new,name='Late');after.append(late['id'])
            check(self.api('me')['department']==new,'move')
        self.compose('stop')
        for label,tenant,digest,reason in [('other',b,pin,'BACKUP_SCOPE'),('bad_pin',a,'0'*64,'BAD_DIGEST')]:
            try:move(name,'restore',tenant,digest)
            except ValueError as e:self.record(label,str(e)==reason)
            else:raise RuntimeError(label)
        undo=move(name,'restore',pin=pin);self.compose('down');self.up()
        def verify(restored):
            for i,(org,old,new,person,off) in enumerate(orgs):
                self.admin=org['token'];self.member=person['token'];expected=old if restored and i==0 else new
                for _ in range(25):
                    state=self.api('state')
                    if state['sync']=='synced':break
                    time.sleep(1)
                rows={m['id']:m for m in state['members']};prefix=('restore' if restored else 'undo')+'_'+str(i)
                me=self.api('me');self.report['turns'].append(dict(stage=prefix,tenant=org['id'],person=person['id'],expected=expected,server=rows[person['id']]['department'],im=me['department']))
                self.record(prefix+'_synced',state['sync']=='synced' and me['department']==rows[person['id']]['department']==expected and me['member']==person['id'])
                self.member=off['token'];self.api('me',status=401)
                self.record(prefix+'_revoked',not rows[off['id']]['active'])
                self.record(prefix+'_added',rows[after[i]]['department']==new)
        verify(True);self.compose('stop');move(name+'-undo','restore',pin=undo);self.up();verify(False)
        for v in [name,name+'-undo',name+'-undo-undo']:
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
    t=Selective(None);path=ROOT/'dist/dsh16'/('tenant-org-'+t.project+'.json');print(path,flush=True)
    try:t.execute()
    except Exception as exc:
        t.report['errors'].append([t.stage,type(exc).__name__]);raise
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])