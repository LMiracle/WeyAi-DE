"""Candidate-pinned, four workers, paced parallel DMs, single Ollama lane."""
import os,hashlib,json,math,secrets,sys,threading,time,zipfile
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from contextlib import closing
from concurrent16 import Burst,MODEL,ROOT,check

class Sustained(Burst):
    def run(self):
        check(self.report['images']==self.pins,'release images')
        self.up();self.admin=self.env['DE_BOOTSTRAP_TOKEN']
        self.admin=self.api('createTenant',name='QA',adminName='Admin')['token']
        dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
        owner=self.api('me')['member'];rounds=30
        soak=os.environ.get('DE_QA_SOAK')=='1h'
        interval=125 if soak else 4
        deadline=(rounds-1)*interval+400 if soak else 400
        self.report.update(intervalSeconds=interval,soak=soak)
        def employee(name):return dict(name=name,role='Ops'+name,owner=owner,plugins=['tool-fs'],limit=rounds+5,modelName=MODEL)
        keys=[self.api('onboard',**employee(name))['id'] for name in ['Lin','Xia','Chen','Zhou']]
        n=len(keys);total=n*rounds
        with closing(HTTPConnection('127.0.0.1',self.ports['server'],timeout=30)) as conn:
            conn.request('POST','/api/onboard',json.dumps(employee('Peng')).encode(),{'Content-Type':'application/json','Authorization':'Bearer '+self.admin})
            res=conn.getresponse();reason=json.load(res).get('error')
            self.record('fifth_denied',res.status==400 and reason=='NO_CAPACITY')
            self.report['denial']=reason
        self.record('no_partial',sorted(e['id'] for e in self.api('state')['employees'])==sorted(keys))
        ids=[self.compose('ps','-q','worker'+str(i+1)) for i in range(n)]
        check(len(set(ids))==n and all(ids),'containers')
        codes={k:['QA'+secrets.token_hex(4).upper() for _ in range(rounds)] for k in keys}
        if len(sys.argv)==4:
            import re
            prior=json.loads((ROOT/'dist/dsh16'/sys.argv[3]).read_bytes())
            codes={k:[v[1] for v in t['requests'].values()] for k,t in zip(keys,prior['turns'],strict=True)}
            check(all(len(cs)==rounds and all(re.fullmatch('QA[A-F0-9]{8}',v) for v in cs) for cs in codes.values()),'markers')
            self.report['replay']=sys.argv[3]
        check(len({c for cs in codes.values() for c in cs})==total,'unique')
        sent={k:{} for k in keys};seen={k:{} for k in keys};history={};samples: list[dict]=[]
        start=time.monotonic();barrier=threading.Barrier(n,timeout=20)
        def client(k):
            barrier.wait()
            for i,code in enumerate(codes[k]):
                time.sleep(max(0,start+i*interval-time.monotonic()))
                at=time.monotonic()-start
                mid=self.api('send',employee=k,text='请只原样重复当前代号，不要解释或介绍自己：'+code)['id']
                sent[k][mid]=(at,code)
                while time.monotonic()-start<deadline:
                    rows=self.api('history',employee=k)['rows'];history[k]=rows
                    for r in rows:
                        if r['author']==k and r['quote'] in sent[k]:seen[k].setdefault(r['quote'],time.monotonic()-start)
                    if len(seen[k])==rounds:return
                    if i<rounds-1 and time.monotonic()>=start+(i+1)*interval:break
                    if soak and i<rounds-1 and mid in seen[k]:break
                    time.sleep(.35)
        with ThreadPoolExecutor(max_workers=n) as pool:
            futures=[pool.submit(client,k) for k in keys]
            while not all(f.done() for f in futures):
                begin=time.monotonic();employees=self.api('state')['employees'];latency=time.monotonic()-begin
                stats=self.docker('stats','--no-stream','--format','{{.ID}} {{.MemUsage}} {{.PIDs}}',*ids).splitlines()
                samples.append(dict(at=round(time.monotonic()-start,2),seconds=round(latency,3),running=sum(e['status']=='running' for e in employees),stats=stats))
                if soak:
                    print('progress',samples[-1]['at'],[len(seen[k]) for k in keys],flush=True)
                    time.sleep(28)
                else:time.sleep(2)
            for f in futures:f.result()
        self.report['samples']=samples
        self.record('console',bool(samples) and all(s['running']==n and len(s['stats'])==n for s in samples))
        inspect=self.docker('inspect','-f','{{.RestartCount}} {{.State.OOMKilled}} {{.State.Status}}',*ids).splitlines()
        self.record('survival',inspect==['0 false running']*n)
        latency=[];wrong=[];valid=True;isolated=True
        for k in keys:
            rows=history[k];posts=[r for r in rows if r['author']==k]
            valid &= len(rows)==rounds*2 and [r['quote'] for r in posts]==list(sent[k]) and len(seen[k])==rounds
            for r in posts:
                if r['quote'] not in sent[k] or r['body'].strip()!=sent[k][r['quote']][1]:wrong.append(r['id'])
            latency.extend(v-sent[k][mid][0] for mid,v in seen[k].items())
            self.report['turns'].append(dict(employee=k,requests=sent[k],replies=posts))
        intervals=[]
        for e in self.events:
            text=json.dumps(e['messages']);scopes=[k for k in keys if any(c in text for c in codes[k])]
            isolated &= len(scopes)==1 and e.get('http')==200
            if 'end' in e:intervals.append((e['start'],e['end']))
        peak=max([sum(s<=t<end for s,end in intervals) for t,_ in intervals] or [0]);latency.sort()
        self.report.update(expected=total,completed=len(latency),calls=len(self.events),wrong=wrong,peak=peak,elapsed=round(max(v for m in seen.values() for v in m.values()),3),p50=round(latency[math.ceil(.5*len(latency))-1],3),p95=round(latency[math.ceil(.95*len(latency))-1],3),maximum=round(max(latency),3))
        if soak:
            self.record('hour',self.report['elapsed']>=3600 and len(samples)>=100 and
                        all(115<=b[0]-a[0]<=135 for requests in sent.values()
                            for a,b in zip(requests.values(),list(requests.values())[1:])))
        self.record('ordered_once',valid);self.record('exact',valid and not wrong)
        self.record('isolated',isolated and len(intervals)==len(self.events)==total and peak>=2)
        print('completed',len(latency),'wrong',len(wrong),'peak',peak,flush=True)
        self.compose('down');self.up();time.sleep(4)
        states=[self.api('inspect',id=k) for k in keys]
        self.report['meters']=[dict(used=r['used'],tokens=r['tokens'],status=r['status']) for r in states]
        self.record('meter',all(r['status']=='running' and r['used']==rounds and r['tokens']['missing']==0 for r in states))
        self.record('no_replay',all(self.api('history',employee=k)['rows']==history[k] for k in keys) and len(self.events)==total)
        self.api('retire',id=keys[0]);new=self.api('onboard',**employee('Peng'))['id']
        self.record('reused',new not in keys and self.api('inspect',id=new)['used']==0 and not self.api('history',employee=new)['rows'])
        for k in keys[1:]+[new]:check(self.api('retire',id=k)['status']=='retired','retirement')
        self.record('retired',all(e['status']=='retired' for e in self.api('state')['employees']))

if __name__=='__main__':
    archive=ROOT/'dist'/sys.argv[1];t=Sustained(None)
    with archive.open('rb') as f:sha=hashlib.file_digest(f,'sha256').hexdigest()
    check(sha==sys.argv[2],'zip digest')
    with zipfile.ZipFile(archive) as z:t.pins=json.loads(z.read('manifest.json'))['images']
    t.report['zip']=sha;path=ROOT/'dist/dsh16'/('sustained-'+t.project+'.json');print(path,flush=True)
    try:t.execute()
    finally:path.write_text(json.dumps(t.report,indent=2,ensure_ascii=False),encoding='utf8')
    sys.exit(not t.report['passed'])
