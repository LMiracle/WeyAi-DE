"""Two real tenants; same names, different IDs, real DSH session recovery in disposable volumes."""
import json,secrets,sys,time
from resident_e2e import ROOT,sales_model,observer,check
from team_native16 import Team
sys.path.insert(0,str(ROOT/'deploy/enterprise16'))
from tenant_files16 import transfer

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
        self.up();people=[];saved=[]
        codes=[['DM'+secrets.token_hex(4).upper() for _ in range(2)] for i in range(2)]
        self.report['codes']=codes
        for n in (1,2):
            self.admin=self.env['DE_BOOTSTRAP_TOKEN'];org=self.api('createTenant',name='Tenant'+str(n),adminName='Admin');self.admin=org['token']
            dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
            key=self.api('onboard',name='Lin',role='Sales',owner=self.api('me')['member'],plugins=['tool-fs'],limit=8,modelName=sales_model.MODEL)['id']
            people.append((org['id'],key,self.admin,self.member))
            reply,_,_=self.ask(key,'请原样重复以下字符串，不要解释或介绍自己：'+codes[n-1][0])
            self.record('first_'+str(n),codes[n-1][0] in reply)
            self.api('pause',id=key)
        a,b=[p[0] for p in people];self.report['bindings']=[p[:2] for p in people]
        name='de16files-'+secrets.token_hex(10);self.report['backup']=name
        self.compose('stop');pin=transfer('pack',self.project,a,name,sessions=True);self.report['digest']=pin
        self.up()
        for i,(_,key,self.admin,self.member) in enumerate(people):
            self.api('resume',id=key)
            reply,context,rows=self.ask(key,'请原样重复以下新代号，不要解释：'+codes[i][1])
            self.record('second_'+str(i),codes[i][1] in reply and codes[i][0] in context)
            self.api('pause',id=key);saved.append((rows,self.api('inspect',id=key)))
        self.compose('stop')
        try:transfer('restore',self.project,a,name,pin)
        except ValueError as e:self.record('mode_confusion_denied',str(e)=='BACKUP_SCOPE')
        else:raise AssertionError('session archive accepted as files')
        self.report['undo']=transfer('restore',self.project,a,name,pin,sessions=True)
        self.compose('down');self.up()
        for i,(_,key,self.admin,self.member) in enumerate(people):
            previous,state=saved[i];live=self.api('inspect',id=key)
            self.record('preserved_'+str(i),previous==self.api('history',employee=key)['rows'] and live['used']==state['used']==2 and live['tokens']==state['tokens'] and live['status']=='paused')
            self.api('resume',id=key)
            reply,context,rows=self.ask(key,'请逐条查看之前的对话。只原样重复你紧接在本问题之前的最后一条助手回复，不要解释。')
            trace=[m['content'] for m in self.events[-1]['messages'] if m['role']=='assistant']
            order=[c for m in trace for c in codes[i] if c in str(m)]
            self.report['turns'][-1]['prior_assistant_codes']=order
            self.record('ordered_'+str(i),order==codes[i][:i+1])
            self.record('context_'+str(i),codes[i][i] in context and (codes[0][1] not in context if i==0 else codes[1][0] in context) and all(x not in context for x in codes[1-i]))
            self.record('recall_'+str(i),codes[i][i] in reply and codes[i][1-i] not in reply)
            self.record('cursor_'+str(i),len(rows)==len(previous)+2 and self.api('inspect',id=key)['used']==3)
        for v in [name,name+'-undo']:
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
    t=Selective(None);path=ROOT/'dist/dsh16'/('tenant-sessions-'+t.project+'.json');print(path,flush=True)
    try:t.execute()
    except Exception as exc:
        t.report['errors'].append([t.stage,type(exc).__name__]);raise
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])