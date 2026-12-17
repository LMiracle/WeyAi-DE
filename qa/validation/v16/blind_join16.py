"""Cross-file join over two real Cumora DMs separated by worker replacement."""
import argparse, base64, hashlib, json, secrets, sys, time
from types import SimpleNamespace
from resident_e2e import Trial,ROOT,check
from clarify_native16 import Events


def fixture():
    rng=secrets.SystemRandom()
    clients=rng.sample(range(100,999),4)
    owners=dict(zip(clients,rng.sample(['林海','周宁','王悦','赵青','李明','张雨'],4)))
    tickets=list(zip(rng.sample(range(1000,9999),4),rng.sample(clients,4),['待派工','已取消','已完工','待派工']))
    if [t[1] for t in tickets]==clients:tickets.reverse()
    first='客户号,负责人\n'+''.join(f'C{k},{v}\n' for k,v in owners.items())
    second='工单号,客户号,状态\n'+''.join(f'T{n},C{k},{s}\n' for n,k,s in tickets)
    return [first,second],sorted(f'T{n},{owners[k]}' for n,k,s in tickets if s=='待派工')


class MeteredEvents(Events):
    def observe(self,event,packet):
        super().observe(event,packet)
        if packet.get('usage'):event['completion']=packet['usage']['completion_tokens']


class Join(Trial):
    def exchange(self,key,text,filename,source):
        raw=source.encode()
        mid=self.api('send',employee=key,text=text,file=dict(name=filename,mime='text/plain',dataBase64=base64.b64encode(raw).decode()))['id']
        self.record(self.stage+'_source',self.download(key,mid)==raw)
        for _ in range(220):
            posts=[r for r in self.api('history',employee=key)['rows'] if r.get('quote')==mid and r['author']==key]
            if any(p['body'] and not p['files'] for p in posts):break
            time.sleep(1)
        self.offline()
        self.report['turns'].append(dict(origin=mid,posts=posts,text=text))
        return posts

    def download(self,key,mid):
        return base64.b64decode(self.api('download',employee=key,mid=mid,index=0)['data'],validate=True)

    def run(self):
        manifest=json.loads((ROOT/'dist/Enterprise16-DSH-344f42ae33/manifest.json').read_bytes())
        pins=dict(manifest['images'])
        pins['weyai-de16-worker:offline-12d6cdd35405f99c']=self.args.worker
        check(set(self.report['images'].values())==set(pins.values()),'release drift')
        self.stage='boot';self.env['DE_LOCAL_MODELS']=Events.model;self.report.update(model=Events.model,digest=None);self.up();self.admin=self.env['DE_BOOTSTRAP_TOKEN'];self.admin=self.api('createTenant',name='Skills',adminName='Admin')['token']
        dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
        owner=self.api('me')['member']
        key=self.api('onboard',name='Lin',role='销售',owner=owner,plugins=['tool-fs'],limit=10,modelName=Events.model)['id']
        self.key=key
        self.compose('stop','server');self.offline()
        if self.args.replay:
            prior=json.loads(self.args.replay.read_bytes())
            sources,expected=prior['sources'],prior['expected']
            self.report['replay']=self.args.replay.name
        else:sources,expected=fixture()
        self.report.update(sources=sources,expected=expected)
        self.stage='directory'
        ack=self.exchange(key,'这是客户负责人表，请先查阅，下一条我会发工单表。现在只需回复已收到。','owners.txt',sources[0])
        self.record('ack',len(ack)==1 and not ack[0]['files'] and '收到' in ack[0]['body'])
        before=self.ids['worker1'];offset=len(self.events)
        self.compose('up','-d','--no-deps','--no-build','--pull','never','--force-recreate','--wait','worker1')
        self.ids['worker1']=self.compose('ps','-q','worker1')
        self.record('recreated',bool(self.ids['worker1']) and before!=self.ids['worker1'])
        self.offline();self.stage='join'
        name='派工清单.txt'
        posts=self.exchange(key,'这是工单表。仅处理状态为待派工的工单，按客户号从上份客户负责人表查找负责人。请按工单号升序生成派工清单.txt并发给我。每行只写工单号和负责人姓名，英文逗号分隔，不要标题或解释。','tickets.txt',sources[1])
        self.report['calls_by_request']=[[c['function']['name'] for m in e['messages'] for c in m.get('tool_calls',[])] for e in self.events]
        self.report['first_requests']=offset
        self.report['completion_tokens']=[e.get('completion') for e in self.events]
        results=[m['content'] for e in self.events[offset:] for m in e['messages'] if m['role']=='tool']
        for i,source in enumerate(sources):
            self.record('tool_source_'+str(i),any(all(row in str(result) for row in source.splitlines()[1:]) for result in results))
        self.record('native_join',any(seq.count('read')>=2 and 'write' in seq and seq[:seq.index('write')].count('read')>=2 for seq in self.report['calls_by_request'][offset:]))
        files=[p for p in posts if p['files']==[name]]
        self.record('delivery',len(files)==1 and len(posts)==2 and any(name in p['body'] and not p['files'] for p in posts))
        if files:
            data=self.download(key,files[0]['id']);doc=data.decode('utf8')
            self.report.update(document=doc,sha256=hashlib.sha256(data).hexdigest())
            self.record('exact_rows',doc.splitlines()==expected)
        self.up();state=self.api('inspect',id=key)
        self.report.update(tokens=state['tokens'],used=state['used'])
        self.record('meter',len(self.events)==state['used'] and state['tokens']['missing']==0 and state['used']>=3)
        check(self.api('retire',id=key)['status']=='retired','retire')
        if files:self.record('retained',self.download(key,files[0]['id'])==data)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--worker',default='sha256:5a000994e7afce17fce28b5ee011ca640001ce1db2e6aebe75be7d19d001cd7b')
    from pathlib import Path
    parser.add_argument('--replay',type=Path)
    opts=parser.parse_args()
    t=Join(SimpleNamespace(replay=opts.replay,server='weyai-de16-server:offline-d06878bf81710a24',worker=opts.worker,im='weyai-de16-im:offline-fd0ee13ce06c9447'));path=ROOT/'dist/dsh16'/('blind-join-'+t.project+'.json');print(path,flush=True)
    t.events=MeteredEvents()
    try:t.execute()
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])