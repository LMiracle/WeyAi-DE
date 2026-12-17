"""Three-worker model-selected handoff, no shared private state or bot-to-bot routing."""
import json,secrets,time,sys
from resident_e2e import ROOT,sales_model,observer,check
from team_native16 import Team

class Outputs(list):
    def observe(self,event,packet):
        for choice in packet.get('choices',[]):
            event['answer']=event.get('answer','')+(choice.get('delta',{}).get('content') or '')

class Relay(Team):
    def compose(self,*args):
        if args[0]=='up':args=(*args,'worker3')
        return super().compose(*args)

    def run(self):
        self.up();self.admin=self.env['DE_BOOTSTRAP_TOKEN'];self.admin=self.api('createTenant',name='Team',adminName='Admin')['token']
        dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
        owner=self.api('me')['member'];self.names={};self.tags={}
        for name,role in [('Lin','协调员'),('Xia','财务会计'),('Chen','物流调度')]:
            key=self.api('onboard',name=name,role=role,owner=owner,plugins=['tool-fs'],limit=12,modelName=sales_model.MODEL,memory='PRIVATE_'+secrets.token_hex(6))['id']
            self.names[key]=name;self.tags[key]=name.upper()+secrets.token_hex(3).upper()
        a,b,c=self.names;self.compose('stop','server');self.offline()
        for i,(target,job) in enumerate([(b,'核对发票金额和银行到账记录'),(c,'安排货车运输并确认送达时间')]):
            code='QA'+secrets.token_hex(3).upper();n=len(self.events)
            prompt=f'自主协作：@Lin {job}，执行人请只回复工单编号{code}。'
            mid=self.api('send',text=prompt)['id']
            for _ in range(100):
                rows=self.api('history')['rows'];posts=[r for r in rows if r.get('quote')==mid]
                if len(posts)>=2 or (posts and not posts[0]['body'].startswith('协作人：')):break
                time.sleep(1)
            self.offline();calls=self.events[n:];answers=[e.get('answer','').strip() for e in calls]
            self.report['turns'].append(dict(origin=mid,posts=posts,prompt=prompt,answers=answers))
            self.record(job+'_selection',len(calls)==2 and answers[0]==self.names[target] and [r['author'] for r in posts]==[a,target])
            self.record(job+'_reply',len(posts)==2 and code in posts[1]['body'])
            self.record(job+'_roles',bool(calls) and all(x in str(calls[0]['messages']) for x in ['财务会计','物流调度','Xia','Chen']))
        self.record('private',all('PRIVATE_' not in str(e['messages']) and not e['toolnames'] for e in self.events))
        self.compose('down');self.up()
        for k in (a,b,c):
            state=self.api('inspect',id=k)
            self.record(self.names[k]+'_meter',state['status']=='running' and state['used']==(2 if k==a else 1) and state['tokens']['missing']==0)
        self.record('durable',self.api('history')['rows']==rows and len(self.events)==4)
        for k in (a,b,c):check(self.api('retire',id=k)['status']=='retired','retire')

    def execute(self):
        tags=['weyai-de16-worker:autoqa','weyai-de16-server:pauseqa','weyai-de16-im:autoqa']
        pins={tag:self.docker('image','inspect','-f','{{.Id}}',tag) for tag in tags}
        services={}
        for name in ('worker1','worker2','server','member','im'):
            role='worker' if name.startswith('worker') else 'server' if name=='member' else name
            tag,=[k for k in pins if k.startswith('weyai-de16-'+role+':')]
            check(self.docker('image','inspect','-f','{{.Id}}',tag)==pins[tag],'pin');services[name]=dict(image=pins[tag])
        services['server']['environment']=dict(DE_SLOTS='http://worker1:8080,http://worker2:8080,http://worker3:8080')
        env3={k:'${'+k+'}' for k in ('DE_INTERNAL_TOKEN','DE_MODEL_URL')}
        env3.update(DE_IM_URL='http://im:8080',DE_LOCAL_MODELS=sales_model.MODEL)
        services['worker3']=dict(image=services['worker1']['image'],init=True,pull_policy='never',
            environment=env3,
            networks=['default','inference'],volumes=['worker3:/data'],tmpfs=['/tmp:rw,noexec,nosuid,nodev,size=256m,mode=1777'],depends_on={'im':{'condition':'service_healthy'}})
        self.report['images']=pins;self.overlay=json.dumps(dict(services=services,volumes={'worker3':{}}))
        self.events=Outputs()
        with sales_model.local() as local,observer(local,self.events) as url:
            self.env['DE_MODEL_URL']=url
            try:self.run()
            finally:
                self.compose('down','-v');self.record('cleanup',not any(self.docker(*args,'--filter','label=com.docker.compose.project='+self.project) for args in [('ps','-aq'),('volume','ls','-q'),('network','ls','-q')]))
        self.report['passed']=all(self.report['checks'].values())

if __name__=='__main__':
    t=Relay(None);path=ROOT/'dist/dsh16'/('auto-team-'+t.project+'.json');print(path,flush=True)
    try:t.execute()
    except Exception as exc:
        t.report['errors'].append([t.stage,type(exc).__name__]);raise
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])