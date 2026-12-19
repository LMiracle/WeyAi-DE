"""Isolated two-worker cutover. No host networking, no external model or real identity."""
import json,os,secrets,subprocess as sp,time
from pathlib import Path

scope='deqa23-'+secrets.token_hex(7)
workers='weyai-de16-worker:transfer23';server='weyai-de16-server:beta2qa'
control=secrets.token_hex(32);admin=secrets.token_hex(32)

def docker(*args,data=None,env=None):
    p=sp.run(['docker',*args],input=data,capture_output=True,env=env,timeout=65)
    if p.returncode:raise RuntimeError(args[0]+' failed '+str(p.returncode))
    return p.stdout.decode().strip()

def launch(alias,image,*opts,env=None,cmd=()):
    return docker('run','--pull','never','--network',scope,'--network-alias',alias,'--label','qa.scope='+scope,'-d',*opts,image,*cmd,env=env)

def wait(fn):
    for _ in range(70):
        result=fn()
        if result:return result
        time.sleep(.6)
    raise TimeoutError('state not observed')

def volume(role):
    name=scope+'-'+role;assert not docker('volume','ls','-q','--filter','name=^'+name+'$')
    return docker('volume','create','--label','qa.scope='+scope,name)

def main():
    im=launch('im','weyai-de16-im:transfer23','--tmpfs','/state:rw,size=512m','--tmpfs','/run:rw','-e','DE_TRANSFER_KEY','-e','DE_INTERNAL_TOKEN',env=dict(os.environ,DE_TRANSFER_KEY=control,DE_INTERNAL_TOKEN=admin))
    api=launch('model',server,'--entrypoint','python3','--network-alias','host.docker.internal','-v',str(Path(__file__).resolve().parent)+':/qa:ro',cmd=('-IB','/qa/model_fixture.py'))
    def call(host,op,body,key,expected=200):
        request=json.dumps([host,op,body,key,expected]).encode()
        output=docker('exec','-i',api,'python3','-IB','-c','''import json,sys,urllib.request as h,urllib.error
host,op,body,key,want=json.load(sys.stdin)
request=h.Request('http://'+host+':8080/'+op,json.dumps(body).encode(),{'Content-Type':'application/json','Authorization':'Bearer '+key})
try:r=h.urlopen(request,timeout=30)
except urllib.error.HTTPError as e:r=e
reply=json.load(r);print(json.dumps([r.status,reply]))''',data=request)
        code,result=json.loads(output);assert code==expected,(host,op,code,result.get('error'));return result
    def healthy(cid):return docker('inspect','-f','{{.State.Health.Status}}',cid)=='healthy'
    wait(lambda:healthy(im))
    tenant='a'*32;employee='employee23';owner='alice';account=dict(tenant=tenant,employee=employee,owner=owner)
    call('im','sync',dict(tenant=tenant,name='QA',members=[dict(id=owner,name='Alice',active=True)]),admin)
    binding=call('im','enroll',dict(account,name='QAAgent',role='Assistant',resident=True),admin)
    boot=dict(account,**binding,profile=dict(name='QAAgent',role='Assistant',memory='dm-private'),expires=None,employees=[dict(id=employee,name='QAAgent',role='Assistant')],contact=employee,modelName='qwen2.5:1.5b',plugins=['tool-fs','tool-fs-search','tool-todo'],unitFen=0,budgetFen=0)
    def worker(alias,vol,secret):
        cid=launch(alias,workers,'-v',vol+':/data','--tmpfs','/tmp:rw,noexec,nosuid,nodev,size=256m,mode=1777','-e','DE_NODE_ID='+alias,'-e','DE_INTERNAL_TOKEN','-e','DE_IM_URL=http://im:8080','-e','DE_MODEL_URL=http://host.docker.internal:11434','-e','DE_LOCAL_MODELS=qwen2.5:1.5b',env=dict(os.environ,DE_INTERNAL_TOKEN=secret))
        wait(lambda:healthy(cid));return cid
    va,vb=volume('source'),volume('target');ka,kb=secrets.token_hex(32),secrets.token_hex(32)
    source=worker('source',va,ka)
    def first(op,data=None):return call('source',op,data or {},ka)
    def second(op,data=None):return call('target',op,data or {},kb)
    def chat(op,**args):return call('im',op,dict(tenant=tenant,employee=employee,member=owner,**args),admin)
    def answers(mid):return [r for r in chat('history')['rows'] if r['quote']==mid and r['author']==employee]
    assert first('activate',boot)['status']=='running'
    seed=chat('send',text='NODE-PROBE before')['id'];wait(lambda:answers(seed));assert answers(seed)[0]['body']=='NODE-VERIFIED'
    old=first('pause');assert old['status']=='paused' and old['used']==1
    docker('stop','-t','30',source);assert docker('inspect','-f','{{.State.Status}}',source)=='exited'
    mid=chat('send',text='NODE-PROBE during')['id']
    docker('run','--rm','--network','none','--user','0','-v',va+':/old:ro','-v',vb+':/new','--entrypoint','python3',server,'-IB','-c','''import pathlib,shutil,os,json,hashlib
old=pathlib.Path('/old');new=pathlib.Path('/new');assert not list(new.iterdir()) and json.load(open(old/'control.json'))['status']=='paused'
st=old.stat();os.chown(new,st.st_uid,st.st_gid);new.chmod(st.st_mode&0o777)
for p in sorted(old.rglob('*')):
 assert not p.is_symlink() and (p.is_dir() or p.is_file());q=new/p.relative_to(old)
 if p.is_dir():q.mkdir()
 else:shutil.copyfile(p,q);assert hashlib.sha256(p.read_bytes()).digest()==hashlib.sha256(q.read_bytes()).digest()
 st=p.stat();os.chown(q,st.st_uid,st.st_gid);q.chmod(st.st_mode&0o777)''')
    worker('target',vb,kb);assert second('state')['status']=='paused'
    move=dict(account,computer=binding['computer'],assignment=binding['assignment'],targetNode='target',requestId=secrets.token_hex(16))
    grant=call('im','transfer-runtime',move,control)
    packet=dict(account,**grant,previousAssignment=move['assignment'],requestId=move['requestId'],targetNode='target')
    assert second('takeover',packet)['status']=='running';wait(lambda:answers(mid));assert answers(mid)[0]['body']=='NODE-VERIFIED'
    assert second('takeover',packet)['used']==2
    docker('start',source);wait(lambda:healthy(source));call('source','resume',{},ka,400)
    assert first('state')['status']=='paused'
    last=chat('send',text='NODE-PROBE after')['id'];wait(lambda:answers(last))
    assert all(len(answers(x))==1 and answers(x)[0]['body']=='NODE-VERIFIED' for x in (seed,mid,last))
    assert second('state')['used']==3 and first('state')['used']==1
    print('PASS real two-worker takeover, paused backlog, old resume denied, 3 unique replies, claims 1 -> 3')

if __name__=='__main__':
    assert docker('context','show')=='desktop-linux'
    docker('network','create','--internal',scope)
    try:main()
    finally:
        for cid in docker('ps','-aq','--filter','label=qa.scope='+scope).splitlines():docker('rm','-fv',cid)
        for vol in docker('volume','ls','-q','--filter','label=qa.scope='+scope).splitlines():docker('volume','rm',vol)
        docker('network','rm',scope)
