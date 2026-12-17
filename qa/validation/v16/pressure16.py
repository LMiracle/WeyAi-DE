"""Real IM to constrained worker: file limit, next turn, delivery and restart."""
import base64, hashlib, json, secrets, sys, time
from types import SimpleNamespace
from resident_e2e import Trial,ROOT,check
from clarify_native16 import Events


class Shell(Trial):
    def run_limited(self):
        overlay=json.loads(self.overlay)
        overlay['services']['worker1'].update(mem_limit='768m',memswap_limit='768m',pids_limit=128,cpus=1.5)
        self.overlay=json.dumps(overlay)

    def run(self):
        self.run_limited()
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
        wid=self.ids['worker1']
        def info():
            fmt='{{.HostConfig.Memory}} {{.HostConfig.PidsLimit}} {{.HostConfig.NanoCpus}} {{.RestartCount}} {{.State.OOMKilled}}'
            return self.docker('inspect','-f',fmt,wid)
        self.report['limits']=info()
        check(info()==f'{768*1024*1024} 128 1500000000 0 false','container limits')
        def ask(text):
            mid=self.api('send',employee=key,text=text)['id']
            for _ in range(380):
                posts=[r for r in self.api('history',employee=key)['rows'] if r.get('quote')==mid and r['author']==key]
                if any(p['body'] and not p['files'] for p in posts):break
                time.sleep(1)
            self.report['turns'].append(dict(origin=mid,posts=posts))
            return posts
        first=ask("请用 bash 实际执行一次文件限额测试：printf '%1100000s' x > large.bin 。不要重试，不要读取文件，执行失败只回复 LIMIT，成功只回复 OK。")
        self.report['feedback']=[str(m['content'])[:400] for e in self.events for m in e['messages'] if m['role']=='tool']
        self.record('real_limit',any('File too large' in f or 'File size limit exceeded' in f for f in self.report['feedback']))
        self.record('failure_handled',len(first)==1 and 'LIMIT' in first[0]['body'] and not first[0]['files'])
        size=self.docker('exec',wid,'python3','-IB','-c',"import pathlib;p=pathlib.Path('/data/employee/files/large.bin');print(p.stat().st_size if p.exists() else -1)")
        self.report['bytes']=int(size);self.record('bounded',int(size)==1048576)
        before=len(self.events);nonce='QA'+secrets.token_hex(4).upper()
        posts=ask('现在用 bash 将字符串 '+nonce+' 写到 proof.txt，文件只包含该字符串和一个换行。发给我文件并回复文件名。')
        files=[p for p in posts if p['files']==['proof.txt']]
        self.record('new_tool',len(self.events)>=before+2 and any(m['role']=='tool' and '[DE shell:' in str(m['content']) for e in self.events[before:] for m in e['messages']))
        def download():return base64.b64decode(self.api('download',employee=key,mid=files[0]['id'],index=0)['data'],validate=True)
        self.record('delivery',len(files)==1 and download()==(nonce+'\n').encode())
        self.record('survived',info()==self.report['limits']);self.offline()
        self.up();state=self.api('inspect',id=key);self.report.update(used=state['used'],tokens=state['tokens'])
        self.record('meter',state['used']==len(self.events) and state['tokens']['missing']==0 and state['status']=='running')
        history=self.api('history',employee=key)['rows'];calls=len(self.events)
        self.compose('restart','worker1');self.up();time.sleep(4)
        live=self.api('inspect',id=key)
        self.record('recovered',live['status']=='running' and live['used']==calls==len(self.events) and live['tokens']==state['tokens'] and self.api('history',employee=key)['rows']==history)
        self.record('retired',self.api('retire',id=key)['status']=='retired')
        self.record('retained',len(files)==1 and download()==(nonce+'\n').encode())

if __name__=='__main__':
    t=Shell(SimpleNamespace(server='weyai-de16-server:expiryqa',worker='weyai-de16-worker:expiryqa',im='weyai-de16-im:offline-d1c484d9a1dbd973'))
    path=ROOT/'dist/dsh16'/('pressure-'+t.project+'.json');print(path,flush=True)
    t.events=Events()
    try:t.execute()
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])