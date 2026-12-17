"""Real two-worker, one-tenant Cumora fan-out, native session recovery and departure."""
import json,secrets,time,sys
from pathlib import Path
from resident_e2e import Trial,ROOT,sales_model,observer,check

class Team(Trial):
    def compose(self,*args):
        if args and args[0]=='up':args=(*args,'worker2')
        return super().compose(*args)

    def send(self,label,text,targets,previous=False):
        self.stage=label;offset=len(self.events)
        origin=self.api('send',text=text)['id'];deadline=time.monotonic()+100
        while True:
            rows=self.api('history')['rows'];posts=[r for r in rows if r['quote']==origin]
            if len(posts)>=len(targets) or time.monotonic()>deadline:break
            time.sleep(1)
        self.report['turns'].append(dict(stage=label,origin=origin,posts=posts))
        self.record(label+'_authors',len(posts)==len(targets) and {r['author'] for r in posts}==set(targets))
        calls=self.events[offset:];check(len(calls)==len(targets),'number of actual requests: '+str(len(calls)))
        self.record(label+'_route',all(x['http']==200 and x['path']=='/v1/chat/completions' for x in calls))
        for key in targets:
            alias=self.names[key];code=self.tags[key];other=next(v for k,v in self.tags.items() if k!=key)
            scoped=[m['messages'] for m in calls if code in json.dumps(m['messages'])]
            self.record(label+'_'+alias+'_private',len(scoped)==1 and other not in json.dumps(scoped) and 'PRIVATE_' not in json.dumps(scoped))
            if previous and scoped:
                human=[str(m.get('content')) for m in scoped[0] if m['role']=='user']
                self.record(label+'_'+alias+'_resumed',code not in human[-1] and any(code in s for s in human[:-1]))
            self.record(label+'_'+alias+'_reply',any(p['author']==key and code in p['body'] and other not in p['body'] for p in posts))
        return rows

    def run(self):
        self.up();self.admin=self.env['DE_BOOTSTRAP_TOKEN'];self.admin=self.api('createTenant',name='Team',adminName='Admin')['token']
        dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
        owner=self.api('me')['member'];self.names={};self.tags={}
        for name,role in [('Lin','Sales'),('Xia','Finance')]:
            key=self.api('onboard',name=name,role=role,owner=owner,plugins=['tool-fs'],limit=12,modelName=sales_model.MODEL,memory='PRIVATE_'+secrets.token_hex(6))['id']
            self.names[key]=name;self.tags[key]=name.upper()+secrets.token_hex(3).upper()
        a,b=self.names;self.compose('stop','server');self.offline()
        rows=self.send('offline','；'.join(self.names[k]+'，请原样重复以下字符串，不要解释或介绍自己：'+self.tags[k] for k in (a,b)),[a,b])
        self.offline();self.compose('down');self.up();self.record('history',rows==self.api('history')['rows'])
        self.send('resume','；'.join('@'+k+' 请只回复上一次给你的代号。' for k in (b,a)),[a,b],True)
        for k in (a,b):
            state=self.api('inspect',id=k);self.record(self.names[k]+'_meter',state['used']==2 and state['tokens']['missing']==0)
        check(self.api('retire',id=a)['status']=='retired','departure')
        final=self.send('remaining','Xia，请只回复上一次给你的代号。',[b],True)
        self.record('no_duplicates',len(final)==8 and len(self.events)==5 and self.api('inspect',id=b)['used']==3)
        check(self.api('retire',id=b)['status']=='retired','final retirement')

    def execute(self):
        pins=json.loads((ROOT/'dist/qa-27b34620c0/manifest.json').read_bytes())['images']
        services={}
        for name in ('worker1','worker2','server','member','im'):
            role='worker' if name.startswith('worker') else 'server' if name=='member' else name
            tag,=[k for k in pins if k.startswith('weyai-de16-'+role+':')]
            check(self.docker('image','inspect','-f','{{.Id}}',tag)==pins[tag],'pin');services[name]=dict(image=pins[tag])
        self.report['images']=pins;self.overlay=json.dumps(dict(services=services))
        with sales_model.local() as local,observer(local,self.events) as url:
            self.env['DE_MODEL_URL']=url
            try:self.run()
            finally:
                self.compose('down','-v');self.record('cleanup',not any(self.docker(*args,'--filter','label=com.docker.compose.project='+self.project) for args in [('ps','-aq'),('volume','ls','-q'),('network','ls','-q')]))
        self.report['passed']=all(self.report['checks'].values())

if __name__=='__main__':
    t=Team(None);path=ROOT/'dist/dsh16'/('team-'+t.project+'.json');print(path,flush=True)
    try:t.execute()
    except Exception as exc:
        t.report['errors'].append([t.stage,type(exc).__name__]);raise
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])
