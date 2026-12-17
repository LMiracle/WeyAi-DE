"""Real local-only Bash grant, process limits and IM delivery."""
import base64, hashlib, json, secrets, sys, time
from types import SimpleNamespace
from resident_e2e import Trial,ROOT,check
from clarify_native16 import Events


class Shell(Trial):
    def run(self):
        self.stage='boot';self.env['DE_LOCAL_MODELS']=Events.model;self.report.update(model=Events.model,digest=None);self.up();self.admin=self.env['DE_BOOTSTRAP_TOKEN'];self.admin=self.api('createTenant',name='Skills',adminName='Admin')['token']
        dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
        owner=self.api('me')['member']
        args=dict(name='Lin',role='运营',owner=owner,limit=12,modelName=Events.model)
        self.api('onboard',**args,plugins=['tool-fs','tool-bash'],status=400)
        self.record('mixed_denied',not self.api('state')['employees'])
        key=self.api('onboard',**args,plugins=['tool-bash'])['id']
        self.record('catalog','tool-bash' in self.api('state')['pluginCatalog'])
        self.record('grant',self.api('inspect',id=key)['plugins']==['tool-bash'])
        self.compose('stop','server');self.offline()
        rows=[secrets.choice(['red','blue','green']) for _ in range(120)]
        raw=('\n'.join(rows)+'\n').encode();name='counts.txt'
        expected=sorted((rows.count(k),k) for k in set(rows))
        text='请用 bash 统计本条附件中每个单词出现的次数，每行一个单词。用 sort 和 uniq -c 生成 counts.txt 文件，发给我并回复文件名。'
        self.report.update(expected=expected,request=text,source=raw.decode())
        mid=self.api('send',employee=key,text=text,file=dict(name='receipts.txt',mime='text/plain',dataBase64=base64.b64encode(raw).decode()))['id']
        def download(mid):return base64.b64decode(self.api('download',employee=key,mid=mid,index=0)['data'],validate=True)
        self.record('source_exact',download(mid)==raw)
        for _ in range(630):
            posts=[r for r in self.api('history',employee=key)['rows'] if r.get('quote')==mid and r['author']==key]
            if any(p['body'] and not p['files'] for p in posts):break
            time.sleep(1)
        self.offline()
        self.report['turns'].append(dict(origin=mid,posts=posts))
        calls=[c['function']['name'] for e in self.events for m in e['messages'] for c in m.get('tool_calls',[])]
        self.report['calls_by_request']=[[c['function']['name'] for m in e['messages'] for c in m.get('tool_calls',[])] for e in self.events]
        self.record('only_bash',bool(calls) and set(calls)=={'bash'} and all(e['toolnames']==['bash'] for e in self.events))
        self.report['feedback']=[str(m['content'])[:260] for m in self.events[-1]['messages'] if m['role']=='tool'] if self.events else []
        self.record('shell_boundary',any('[DE shell: workspace only; network disabled]' in s for s in self.report['feedback']))
        files=[p for p in posts if p['files']==[name]]
        self.record('delivery',len(files)==1 and len(posts)==2 and any(name in p['body'] and not p['files'] for p in posts))
        if files:
            data=download(files[0]['id']);doc=data.decode('utf8')
            self.report.update(document=doc,sha256=hashlib.sha256(data).hexdigest())
            self.record('exact_rows',sorted((int(n),k) for n,k in (line.split() for line in doc.splitlines()))==expected)
        self.up();state=self.api('inspect',id=key)
        self.report.update(tokens=state['tokens'],used=state['used'])
        self.record('meter',len(self.events)==state['used'] and state['tokens']['missing']==0 and state['used']>=2)
        check(self.api('retire',id=key)['status']=='retired','retire')
        if files:self.record('retained',download(files[0]['id'])==data)

if __name__=='__main__':
    t=Shell(SimpleNamespace(server='weyai-de16-server:shellqa',worker='weyai-de16-worker:shellqa',im='weyai-de16-im:offline-fd0ee13ce06c9447'))
    path=ROOT/'dist/dsh16'/('bash-'+t.project+'.json');print(path,flush=True)
    t.events=Events()
    try:t.execute()
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])
