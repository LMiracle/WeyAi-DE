"""Concurrent DM bursts, single-lane local Ollama. Synthetic data only."""
import json,secrets,time,sys,threading,math,os
from concurrent.futures import ThreadPoolExecutor
from resident_e2e import ROOT,sales_model,observer,check
from team_native16 import Team

MODEL=os.environ.get('BURST_MODEL',sales_model.MODEL)
check(MODEL in (sales_model.MODEL,'qwen3:4b'),'model')

class Timings(list):
    model=MODEL
    def append(self,event):
        event['start']=time.monotonic()
        super().append(event)
    def observe(self,event,packet):
        for choice in packet.get('choices',[]):
            event['answer']=event.get('answer','')+(choice.get('delta',{}).get('content') or '')
        if any(c.get('finish_reason') for c in packet.get('choices',[])):
            event['end']=time.monotonic()

class Burst(Team):
    pins: dict[str,str] = {}
    def compose(self,*args):
        if args[0]=='up':args=(*args,'worker3','worker4')
        return super().compose(*args)

    def run(self):
        self.up();self.admin=self.env['DE_BOOTSTRAP_TOKEN']
        self.admin=self.api('createTenant',name='Team',adminName='Admin')['token']
        dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
        owner=self.api('me')['member'];keys=[]
        for name in ['Lin','Xia','Chen','Zhou']:
            keys.append(self.api('onboard',name=name,role='Ops'+name,owner=owner,plugins=['tool-fs'],limit=12,modelName=MODEL)['id'])
        n=len(keys);rounds=3;total=n*rounds
        self.record('bound',len(set(keys))==n and all(self.api('inspect',id=k)['status']=='running' for k in keys))
        self.compose('stop','server');self.offline()
        codes={k:['QA'+secrets.token_hex(4).upper() for _ in range(rounds)] for k in keys}
        if len(sys.argv)>2:
            baseline=json.loads((ROOT/'dist/dsh16'/sys.argv[2]).read_bytes())
            codes={k:[r['code'] for r in t['requests'].values()] for k,t in zip(keys,baseline['turns'],strict=True)}
            check(all(len(v)==rounds for v in codes.values()),'replay count')
        check(len({x for group in codes.values() for x in group})==total,'marker collision')
        barrier=threading.Barrier(n,timeout=10);start=time.monotonic()
        def burst(k):
            barrier.wait();sent={};seen={}
            for tag in codes[k]:
                at=time.monotonic()
                mid=self.api('send',employee=k,text='请只原样重复当前代号，不要解释或介绍自己：'+tag)['id']
                sent[mid]=dict(code=tag,at=at-start)
            while time.monotonic()-start<420:
                rows=self.api('history',employee=k)['rows']
                for r in rows:
                    if r['author']==k and r.get('quote') in sent:seen.setdefault(r['quote'],time.monotonic()-start)
                if len(seen)==rounds:break
                time.sleep(.5)
            return sent,seen,rows
        with ThreadPoolExecutor(max_workers=n) as pool:results=dict(zip(keys,pool.map(burst,keys)))
        self.offline();elapsed=time.monotonic()-start
        lat=[];history={};valid=True;ordered=True;exact=True;isolated=True
        for k,(sent,seen,rows) in results.items():
            history[k]=rows;posts=[r for r in rows if r['author']==k]
            valid &= len(rows)==rounds*2 and len(posts)==len(seen)==rounds and set(seen)==set(sent)
            ordered &= [r['quote'] for r in posts]==list(sent)
            for r in posts:
                exact &= r['quote'] in sent and r['body'].strip()==sent[r['quote']]['code']
            lat.extend(seen[mid]-sent[mid]['at'] for mid in seen)
            self.report['turns'].append(dict(employee=k,requests=sent,replies=posts))
        for e in self.events:
            text=json.dumps(e['messages']);scopes=[k for k in keys if any(c in text for c in codes[k])]
            isolated &= len(scopes)==1 and e.get('http')==200
        self.report['modelAnswers']=[e.get('answer','')[:120] for e in self.events]
        self.report['matches']=sum(r['body'].strip()==t['requests'][r['quote']]['code'] for t in self.report['turns'] for r in t['replies'])
        intervals=[(e['start'],e['end']) for e in self.events if 'end' in e]
        peak=max([sum(s<=t<end for s,end in intervals) for t,_ in intervals] or [0]);lat.sort()
        self.report.update(peakInFlight=peak,completed=len(lat),expected=total,elapsed=round(elapsed,3),calls=len(self.events),latencySeconds=[round(x,3) for x in lat],modelParallelism=1)
        if lat:self.report.update(p50=round(lat[math.ceil(len(lat)*.5)-1],3),p95=round(lat[math.ceil(len(lat)*.95)-1],3))
        print('observed',len(lat),len(self.events),peak,elapsed,flush=True)
        self.record('overlap',peak>=2 and len(intervals)==total)
        self.record('once',valid);self.record('ordered',ordered);self.record('exact',exact and valid)
        self.record('private',isolated and len(self.events)==total)
        self.compose('down');self.up();time.sleep(4)
        states=[self.api('inspect',id=k) for k in keys]
        self.report['meters']=[dict(used=r['used'],tokens=r['tokens'],status=r['status']) for r in states]
        self.record('meters',all(r['status']=='running' and r['used']==rounds and r['tokens']['missing']==0 for r in states))
        self.record('no_replay',all(self.api('history',employee=k)['rows']==history[k] for k in keys) and len(self.events)==total)
        for k in keys:check(self.api('retire',id=k)['status']=='retired','retire')
        self.record('departed',all(r['status']=='retired' for r in self.api('state')['employees']))

    def execute(self):
        self.env['DE_LOCAL_MODELS']=MODEL
        self.report.update(model=MODEL,digest=sales_model.PIN if MODEL==sales_model.MODEL else None)
        tags=list(self.pins) if self.pins else ['weyai-de16-worker:'+sys.argv[1],'weyai-de16-server:syncqa','weyai-de16-im:offline-d1c484d9a1dbd973']
        pins={tag:self.docker('image','inspect','-f','{{.Id}}',tag) for tag in tags}
        services={}
        for name in ('worker1','worker2','server','member','im'):
            role='worker' if name.startswith('worker') else 'server' if name=='member' else name
            tag,=[k for k in pins if k.startswith('weyai-de16-'+role+':')]
            check(self.docker('image','inspect','-f','{{.Id}}',tag)==pins[tag],'pin');services[name]=dict(image=pins[tag])
        services['server']['environment']=dict(DE_SLOTS='http://worker1:8080,http://worker2:8080,http://worker3:8080,http://worker4:8080')
        env3={k:'${'+k+'}' for k in ('DE_INTERNAL_TOKEN','DE_MODEL_URL')}
        env3.update(DE_IM_URL='http://im:8080',DE_LOCAL_MODELS=MODEL)
        services['worker3']=dict(image=services['worker1']['image'],init=True,pull_policy='never',
            environment=env3,
            networks=['default','inference'],volumes=['worker3:/data'],tmpfs=['/tmp:rw,noexec,nosuid,nodev,size=256m,mode=1777'],depends_on={'im':{'condition':'service_healthy'}})
        services['worker4']=dict(services['worker3'],volumes=['worker4:/data'])
        self.report['images']=pins;self.overlay=json.dumps(dict(services=services,volumes={'worker3':{},'worker4':{}}))
        self.events=Timings()
        with sales_model.local() as local,observer(local,self.events) as url:
            self.env['DE_MODEL_URL']=url
            try:self.run()
            finally:
                self.compose('down','-v');self.record('cleanup',not any(self.docker(*args,'--filter','label=com.docker.compose.project='+self.project) for args in [('ps','-aq'),('volume','ls','-q'),('network','ls','-q')]))
        self.report['passed']=all(self.report['checks'].values())

if __name__=='__main__':
    t=Burst(None);path=ROOT/'dist/dsh16'/('concurrent-'+t.project+'.json');print(path,flush=True)
    try:t.execute()
    except Exception as exc:
        t.report['errors'].append([t.stage,type(exc).__name__]);raise
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])