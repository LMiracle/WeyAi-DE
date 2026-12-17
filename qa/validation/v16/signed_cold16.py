"""QA only: verify a locally built, trusted DSH ZIP against fresh Docker volumes."""
import base64,hashlib,json,os,secrets,subprocess,sys,time,urllib.request,tempfile,zipfile
from pathlib import Path
root=Path(__file__).resolve().parents[3]
class Rejected(Exception):pass

def api(stack,token,op,**params):
    is_im=op in ('me','send','history','download')
    addr=stack.compose('port','member' if is_im else 'server','8080')
    for _ in range(10):
        if addr!='invalid IP:0': break
        time.sleep(.5);addr=stack.compose('port','member' if is_im else 'server','8080')
    assert addr.startswith('127.0.0.1:')
    req=urllib.request.Request('http://'+addr+('/member/' if is_im else '/api/')+op,json.dumps(params).encode(),{'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=35) as res:return json.load(res)


def run(old,new,backup):
    old.start()
    admin=api(old,env['DE_BOOTSTRAP_TOKEN'],'createTenant',name='Upgrade',adminName='Manager')['token']
    dep=api(old,admin,'createDepartment',name='Sales')['id']
    member=api(old,admin,'createMember',department=dep,name='Chen')['token']
    owner=api(old,member,'me')['member']
    key=api(old,admin,'onboard',owner=owner,name='Lin',role='Sales',limit=24,modelName='qwen3:4b',plugins=['skill:sales-handoff@1.0.0'])['id']
    sibling=api(old,admin,'onboard',owner=owner,name='Xia',role='Sales',limit=10,modelName='qwen3:4b')['id']
    api(old,admin,'pause',id=sibling)
    api(old,admin,'pause',id=key)
    tenant=api(old,admin,'state')['actor']['tenant']
    tag='SH-16-'+secrets.token_hex(2).upper()
    body='按客户与需求、已确认事实、风险提示、下一步四段输出，未签约不得计入成交额，不能编造期限。末尾注明交接规范编号 '+tag+'。'
    payload=dict(tenant=tenant,employee=key,revision=1,version='1.2.857',body=body)
    packetfile=tmp/'signed.json'
    subprocess.run(['node',root/'de-server/tenant/skill16.mjs','issue',private,packetfile],input=json.dumps(payload).encode(),check=True)
    private.unlink()
    api(old,admin,'installSkill',id=key,revision=0,packet=json.loads(packetfile.read_bytes()))
    initial=api(old,admin,'inspect',id=key)
    assert initial['skillDigest'] and initial['skillRevision']==1 and initial['used']==0
    report.update(marker=tag,employee=key,digest=initial['skillDigest'],issuer=old.issuer,images=meta['images'])
    data=secrets.token_hex(20).encode()
    doc=api(old,member,'send',employee=sibling,text='迁移前凭据',file=dict(name='before.txt',mime='text/plain',dataBase64=base64.b64encode(data).decode()))['id']
    history=api(old,member,'history',employee=sibling)['rows']
    assert len(history)==1 and history[0]['id']==doc
    report.update(document=doc,documentSha=hashlib.sha256(data).hexdigest())
    old.stop();old.stopped()
    transfer('pack',old.name,backup);transfer('restore',new.name,backup)
    def exercise(stack):
        state=api(stack,admin,'inspect',id=key)
        assert all(state[k]==initial[k] for k in ('skillDigest','skillRevision','plugins','used','tokens','status'))
        assert api(stack,admin,'inspect',id=sibling)['status']=='paused'
        assert not api(stack,member,'history',employee=key)['rows']
        assert api(stack,member,'history',employee=sibling)['rows']==history
        file=api(stack,member,'download',employee=sibling,mid=doc,index=0)
        assert file['name']=='before.txt' and base64.b64decode(file['data'],validate=True)==data
        api(stack,admin,'resume',id=key)
        mid=api(stack,member,'send',employee=key,text='请先调用 skill 工具，参数 name 为 sales-handoff。按此技能整理交接：旭阳有意采购十台，尚未签约。回复须包含规范编号。')['id']
        for _ in range(190):
            posts=[r for r in api(stack,member,'history',employee=key)['rows'] if r.get('quote')==mid and r.get('author')==key]
            if posts:break
            time.sleep(1)
        assert len(posts)==1 and tag in posts[0]['body'] and '旭阳' in posts[0]['body'],posts
        after=api(stack,admin,'inspect',id=key)
        assert after['used']>=2 and after['tokens']['missing']==0 and after['tokens']['output']>0
        report[stack.name]=dict(attachmentVerified=True,mid=mid,reply=posts[0]['body'],tokens=after['tokens'],used=after['used'])
        print('PASS',stack.name,tag,mid,after['tokens'],flush=True)
    def gate():
        old.stopped();exercise(new);raise Rejected('QA_ONLY')
    try:switch(old,new,gate)
    except Rejected:pass
    else:raise AssertionError('rollback missing')
    new.stopped();old.verify(True);exercise(old)
    assert report[new.name]['mid']!=report[old.name]['mid']

if __name__=='__main__':
    if not __debug__:raise RuntimeError('assertions required')
    if len(sys.argv) not in (3,5):raise SystemExit('TARGET.zip SHA256 [SOURCE.zip SHA256]')
    archive=Path(sys.argv[1]).resolve()
    with archive.open('rb') as f:sha=hashlib.file_digest(f,'sha256').hexdigest()
    if sha!=sys.argv[2]:raise ValueError('ZIP_DIGEST')
    uid=secrets.token_hex(8);backup='de16backup-'+uid;projects=[];report:dict=dict(zip=sha)
    with tempfile.TemporaryDirectory(dir=root/'dist') as td:
        tmp=Path(td);prev=tmp/'bundle'
        with zipfile.ZipFile(archive) as z:z.extractall(prev)
        path='deploy/enterprise16/compose.yaml';overlay='deploy/enterprise16/dsh16.yaml';skills='deploy/enterprise16/skills16.yaml'
        sys.path[:0]=[str(prev/'deploy/enterprise16'),str(prev/'de-server/sales')]
        from importlib import import_module
        def bundled(name):
            mod=import_module(name)
            assert mod.__file__ and Path(mod.__file__).resolve().is_relative_to(prev)
            return mod
        assert bundled('offline16').install()
        sw=bundled('switch16');Stack,switch=sw.Stack,sw.switch
        cold=bundled('cold16');docker,transfer=cold.docker,cold.transfer
        sales_model=bundled('sales_model')
        meta=json.loads((prev/'manifest.json').read_bytes())
        source=prev;source_meta=meta
        if len(sys.argv)==5:
            prior=Path(sys.argv[3]).resolve()
            with prior.open('rb') as f:prior_sha=hashlib.file_digest(f,'sha256').hexdigest()
            if prior_sha!=sys.argv[4] or prior_sha==sha:raise ValueError('SOURCE_DIGEST')
            source=tmp/'prior'
            with zipfile.ZipFile(prior) as z:z.extractall(source)
            loader=source/'deploy/enterprise16/offline16.py'
            subprocess.run([sys.executable,'-IB','-c',"import runpy,sys;assert runpy.run_path(sys.argv[1])['install']()",str(loader)],check=True)
            source_meta=json.loads((source/'manifest.json').read_bytes())
            report.update(sourceZip=prior_sha,sourceImages=source_meta['images'])
        private=tmp/'issuer.key';pub=tmp/'issuer.pem'
        subprocess.run(['openssl','genpkey','-algorithm','ED25519','-out',private],check=True)
        subprocess.run(['openssl','pkey','-in',private,'-pubout','-out',pub],check=True)
        with sales_model.local() as model:
            env=dict(os.environ,DE_SERVER_PORT='0',DE_MEMBER_PORT='0',COMPOSE_DISABLE_ENV_FILE='1',DE_INTERNAL_TOKEN=secrets.token_hex(32),DE_BOOTSTRAP_TOKEN=secrets.token_hex(32),DE_MODEL_URL='http://host.docker.internal:'+str(model.port),DE_LOCAL_MODELS='qwen3:4b',DE_SKILL_PUBLIC_KEY=pub.as_posix())
            try:
                stacks=[]
                for name,base in [('old16qa'+uid,source),('new16qa'+uid,prev)]:
                    label='label=com.docker.compose.project='+name
                    for args in (['ps','-aq'],['volume','ls','-q'],['network','ls','-q']):assert not docker(*args,'--filter',label)
                    cmd=['docker','compose','-p',name,'-f',str(base/path),'-f',str(base/overlay),'-f',str(base/skills)];projects.append((cmd,label))
                    subprocess.run(cmd+['create','--pull','never','--no-build'],env=env,check=True)
                    stack=Stack(name,base/path,env,dsh=True);stacks.append(stack)
                    print(name,{k:v[1][7:19] for k,v in stack.pins.items()},flush=True)
                old,new=stacks
                assert all(new.pins[r][1] in meta['images'].values() for r in old.roles)
                assert old.issuer==new.issuer and old.issuer
                assert set(v[1] for v in old.pins.values())==set(source_meta['images'].values())
                changed=sorted(r for r in old.roles if old.pins[r][1]!=new.pins[r][1])
                assert bool(changed)==(source!=prev)
                report['changedServices']=changed
                run(old,new,backup)
            finally:
                for cmd,label in reversed(projects):
                    subprocess.run(cmd+['down','-v'],env=env,check=True)
                    for args in (['ps','-aq'],['volume','ls','-q'],['network','ls','-q']):assert not docker(*args,'--filter',label)
                if backup in docker('volume','ls','-q','--filter','label=de16.source=old16qa'+uid).splitlines():docker('volume','rm',backup)
                assert backup not in docker('volume','ls','-q').splitlines()
                print('cleanup verified',uid)
    report['cleanup']=True
    receipt=root/'dist/dsh16'/('signed-cold-'+uid+'.json')
    receipt.parent.mkdir(exist_ok=True)
    with receipt.open('x',encoding='utf8') as f:json.dump(report,f,ensure_ascii=False,indent=2)
    print(receipt)
