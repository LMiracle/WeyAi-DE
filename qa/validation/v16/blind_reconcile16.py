"""Fresh synthetic receivables, frozen product images, independent exact-line oracle."""
import argparse, base64, hashlib, json, secrets, sys, time
from types import SimpleNamespace
from resident_e2e import Trial,ROOT,check
from clarify_native16 import Events


def fixture():
    rng=secrets.SystemRandom()
    keys=rng.sample(range(10000,99999),6)
    rows=[]
    for code,(status,gap) in zip(keys,[('有效',7),('有效',13),('已撤销',17),('有效',0),('有效',-3),('已撤销',0)]):
        due=rng.randint(30,90)
        rows.append((f'RX{code}',status,due,due-gap))
    rng.shuffle(rows)
    raw=('单号,状态,应收元,实收元\n'+''.join('%s,%s,%d,%d\n'%r for r in rows)).encode()
    expected=sorted(f'{k},{a-b}' for k,s,a,b in rows if s=='有效' and a>b)
    return raw,expected

class Reconcile(Trial):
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
            raw,expected=prior['source'].encode(),prior['expected']
            self.report['replay']=self.args.replay.name
        else:raw,expected=fixture()
        name='欠款明细.txt'
        text='请核对附件收款表，排除已撤销的单据，只保留有效且实收小于应收的单据。按单号升序，每行写单号和欠款金额（应收减实收，整数），英文逗号分隔，不要标题、单位、合计或解释。保存为欠款明细.txt并发给我。'
        self.report.update(request=text,source=raw.decode(),expected=expected)
        self.stage='reconcile'
        mid=self.api('send',employee=key,text=text,file=dict(name='receipts.txt',mime='text/plain',dataBase64=base64.b64encode(raw).decode()))['id']
        def download(mid):return base64.b64decode(self.api('download',employee=key,mid=mid,index=0)['data'],validate=True)
        self.record('source_exact',download(mid)==raw)
        for _ in range(220):
            posts=[r for r in self.api('history',employee=key)['rows'] if r.get('quote')==mid and r['author']==key]
            if any(p['body'] and not p['files'] for p in posts):break
            time.sleep(1)
        self.offline()
        self.report['turns'].append(dict(origin=mid,posts=posts))
        calls=[c['function']['name'] for e in self.events for m in e['messages'] for c in m.get('tool_calls',[])]
        self.report['calls_by_request']=[[c['function']['name'] for m in e['messages'] for c in m.get('tool_calls',[])] for e in self.events]
        self.record('native_read_write','read' in calls and 'write' in calls and calls.index('read')<calls.index('write'))
        self.record('source_from_tool',any(m['role']=='tool' and all(row in str(m['content']) for row in raw.decode().splitlines()[1:]) for e in self.events for m in e['messages']))
        files=[p for p in posts if p['files']==[name]]
        self.record('delivery',len(files)==1 and len(posts)==2 and any(name in p['body'] and not p['files'] for p in posts))
        if files:
            data=download(files[0]['id']);doc=data.decode('utf8')
            self.report.update(document=doc,sha256=hashlib.sha256(data).hexdigest())
            self.record('exact_rows',doc.splitlines()==expected)
        self.up();state=self.api('inspect',id=key)
        self.report.update(tokens=state['tokens'],used=state['used'])
        self.record('meter',len(self.events)==state['used'] and state['tokens']['missing']==0 and state['used']>=3)
        check(self.api('retire',id=key)['status']=='retired','retire')
        if files:self.record('retained',download(files[0]['id'])==data)

if __name__=='__main__':
    from pathlib import Path
    parser=argparse.ArgumentParser()
    parser.add_argument('--worker',default='sha256:12d6cdd35405f99c2337fd78672920202a83fb4016b19ebcf0d8243a4c89807d')
    parser.add_argument('--replay',type=Path)
    opts=parser.parse_args()
    t=Reconcile(SimpleNamespace(replay=opts.replay,server='weyai-de16-server:offline-d06878bf81710a24',worker=opts.worker,im='weyai-de16-im:offline-fd0ee13ce06c9447'));path=ROOT/'dist/dsh16'/('blind-reconcile-'+t.project+'.json');print(path,flush=True)
    t.events=Events()
    try:t.execute()
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])