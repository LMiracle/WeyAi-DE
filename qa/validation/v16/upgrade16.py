"""Offline candidate to current build; intentionally fail a release gate before opening traffic."""
import hashlib,json,os,secrets,subprocess,sys,time,urllib.request
from pathlib import Path
root=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(root/'deploy/enterprise16'),str(root/'de-server/sales')]
from switch16 import Stack,switch
from cold16 import docker,transfer
import sales_model

class Rejected(Exception):pass

def api(stack,token,op,**params):
    is_im=op in ('me','send','history','download')
    addr=stack.compose('port','member' if is_im else 'server','8080')
    assert addr.startswith('127.0.0.1:')
    req=urllib.request.Request('http://'+addr+('/member/' if is_im else '/api/')+op,json.dumps(params).encode(),{'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=35) as res:return json.load(res)


def reply(stack,member,key,text):
    mid=api(stack,member,'send',employee=key,text=text)['id']
    for _ in range(75):
        rows=api(stack,member,'history',employee=key)['rows']
        if any(r.get('quote')==mid and r.get('author')==key for r in rows):return mid
        time.sleep(1)
    raise RuntimeError('NO_REPLY')


def run(old,new,backup):
    old.start()
    admin=api(old,env['DE_BOOTSTRAP_TOKEN'],'createTenant',name='Upgrade',adminName='Manager')['token']
    dep=api(old,admin,'createDepartment',name='Sales')['id']
    member=api(old,admin,'createMember',department=dep,name='Chen')['token']
    owner=api(old,member,'me')['member']
    ids=[api(old,admin,'onboard',owner=owner,name=name,role='Sales',limit=10)['id'] for name in ('Lin','Xia')]
    key=ids[0];mid=reply(old,member,key,'Please say hello in one sentence.')
    assert api(old,admin,'inspect',id=key)['used']==1
    api(old,admin,'pause',id=ids[1]);old.stop();old.stopped()
    transfer('pack',old.name,backup);transfer('restore',new.name,backup)
    print('baseline',ids,mid,flush=True)
    def gate():
        old.stopped()
        staff=api(new,admin,'state')['employees']
        assert [s['id'] for s in staff]==ids and all(s['modelGrant']=='granted' for s in staff)
        assert api(new,admin,'inspect',id=ids[1])['status']=='paused'
        prior=api(new,admin,'inspect',id=key)
        assert prior['used']==1 and prior['tokens']==dict(input=0,output=0,missing=1)
        assert api(new,member,'history',employee=key)['rows'][-1]['quote']==mid
        marker=reply(new,member,key,'Please introduce your role briefly.')
        state=api(new,admin,'inspect',id=key)
        assert state['used']==2 and state['lastModel']=='qwen2.5:1.5b'
        counts=state['tokens']
        assert counts['input']>0 and counts['output']>0 and counts['missing']==1,counts
        print('PASS legacy uncovered, new metered',counts)
        print('PASS migration, previous history, new inference',marker,flush=True)
        # Intentional QA-only sentinel: reload the original snapshot, never open traffic.
        raise Rejected('QA_GATE')
    try:switch(old,new,gate)
    except Rejected:pass
    else:raise AssertionError('not rolled back')
    new.stopped();old.verify(True)
    assert api(old,admin,'inspect',id=key)['used']==1
    assert api(old,admin,'inspect',id=ids[1])['status']=='paused'
    rows=api(old,member,'history',employee=key)['rows']
    assert len(rows)==2 and rows[-1]['quote']==mid
    after=reply(old,member,key,'Please greet the team briefly.')
    assert api(old,admin,'inspect',id=key)['used']==2
    print('PASS rollback original IDs, volumes, pause, history, 1->2, reply',after,flush=True)

if __name__=='__main__':
    prev=Path(sys.argv[1]).resolve();path='deploy/enterprise16/compose.yaml'
    meta=json.loads((prev/'manifest.json').read_bytes())
    assert hashlib.sha256((prev/path).read_bytes()).hexdigest()==meta['files'][path]
    assert docker('context','show')=='desktop-linux'
    assert all(docker('image','inspect','-f','{{.Id}}',tag)==pin for tag,pin in meta['images'].items())
    uid=secrets.token_hex(8);backup='de16backup-'+uid;projects=[]
    with sales_model.local() as model:
        env=dict(os.environ,DE_SERVER_PORT='0',DE_MEMBER_PORT='0',DE_INTERNAL_TOKEN=secrets.token_hex(32),DE_BOOTSTRAP_TOKEN=secrets.token_hex(32),DE_MODEL_URL='http://host.docker.internal:'+str(model.port),DE_LOCAL_MODELS='qwen2.5:1.5b')
        try:
            stacks=[]
            for name,base in [('old16qa'+uid,prev),('new16qa'+uid,root)]:
                label='label=com.docker.compose.project='+name
                for args in (['ps','-aq'],['volume','ls','-q'],['network','ls','-q']):assert not docker(*args,'--filter',label)
                cmd=['docker','compose','-p',name,'-f',str(base/path)];projects.append((cmd,label))
                subprocess.run(cmd+['create'],env=env,check=True)
                stack=Stack(name,base/path,env);stacks.append(stack)
                print(name,{k:v[1][7:19] for k,v in stack.pins.items()},flush=True)
            old,new=stacks
            assert all(old.pins[r][1] in meta['images'].values() for r in old.roles)
            assert all(old.pins[r][1]!=new.pins[r][1] for r in ('server','worker1','worker2'))
            run(old,new,backup)
        finally:
            for cmd,label in reversed(projects):
                subprocess.run(cmd+['down','-v'],env=env,check=True)
                for args in (['ps','-aq'],['volume','ls','-q'],['network','ls','-q']):assert not docker(*args,'--filter',label)
            if backup in docker('volume','ls','-q','--filter','label=de16.source=old16qa'+uid).splitlines():docker('volume','rm',backup)
            assert backup not in docker('volume','ls','-q').splitlines()
            print('cleanup verified',uid)
