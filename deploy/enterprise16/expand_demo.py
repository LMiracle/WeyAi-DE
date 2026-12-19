"""Add three idle seats to the local two-seat preview, preserving existing pins and volumes."""
import subprocess as sp,os,json,sys
from pathlib import Path
project='weyai17preview';root=Path(__file__).resolve().parents[2]
def docker(*args,env=None,data=None):
    p=sp.run(['docker',*args],cwd=root,capture_output=True,text=True,env=env,input=data,timeout=150)
    if p.returncode:raise RuntimeError(args[0]+' failed; exit '+str(p.returncode))
    return p.stdout.strip()
def inspect(k):return json.loads(docker('inspect',project+'-'+k+'-1'))[0]
def settings(v):return {k:x for k,x in (s.split('=',1) for s in v['Config']['Env']) if k.startswith('DE_')}
assert docker('context','show')=='desktop-linux'
old={k:inspect(k) for k in ['worker1','worker2','server','member','im']}
assert all(v['State']['Health']['Status']=='healthy' for v in old.values())
w=old['worker1'];server=old['server'];config=settings(server);worker=settings(w)
assert w['Image']==old['worker2']['Image'] and worker==settings(old['worker2'])
assert worker['DE_INTERNAL_TOKEN']==config['DE_INTERNAL_TOKEN']
wrap=root/'.de16'/project/'memory-wrap.bin'
assert wrap.stat().st_size==32 and any(m['Destination']=='/run/secrets/de_slot_wrap' and Path(m['Source']).name==wrap.name for m in w['Mounts'])
assert server['HostConfig']['PortBindings']['8080/tcp']==[{'HostIp':'127.0.0.1','HostPort':'18671'}]
seats=['worker'+str(i) for i in range(1,6)];extra=seats[2:];urls=['http://'+k+':8080' for k in seats]
assert config['DE_SLOTS'].split(',') in (urls[:2],urls)
if config['DE_SLOTS'].split(',')==urls[:2]:
    existing=set(docker('volume','ls','-q').splitlines())
    assert not any(project+'_'+k in existing for k in extra),'Unexpected existing demo volumes'
settings_server={k:v for k,v in config.items() if k!='DE_SLOTS'}
env={**os.environ,**config,**worker,'COMPOSE_DISABLE_ENV_FILE':'1','DE_SERVER_PORT':'18671','DE_MEMBER_PORT':'18672','DE_DEMO_WORKER_IMAGE':w['Image']}
services={k:dict(image=v['Image'],environment=settings(v),restart='unless-stopped') for k,v in old.items()}
services['server']['environment']=settings_server
services['member']['ports']=['127.0.0.1:18772:8080']
for k in ('worker1','worker2','server'):services[k]['secrets']=['de_slot_wrap']
overlay=dict(services=services,secrets={'de_slot_wrap':{'file':str(wrap)}},volumes={'im':{'external':True,'name':old['im']['Mounts'][0]['Name']}})
def compose(*args):
    return docker('compose','--env-file',os.devnull,'-p',project,'-f','deploy/enterprise16/compose.yaml','-f','deploy/enterprise16/dsh16.yaml','-f','deploy/enterprise16/demo-five.yaml','-f','-',*args,env=env,data=json.dumps(overlay))
conf=json.loads(compose('config','--format','json'))['services']
assert conf['server']['environment']['DE_SLOTS'].split(',')==urls
for k in extra:
    spec=conf[k];assert spec['image']==w['Image'] and not spec.get('ports') and spec['volumes'][0]['source']==k
    assert all(spec['environment'].get(n)==v for n,v in worker.items())
assert all(conf['server']['environment'].get(n)==v for n,v in settings_server.items())
print('preflight PASS',flush=True)
if '--apply' not in sys.argv:sys.exit()
compose('up','-d','--no-deps','--pull','never','--wait','--wait-timeout','90',*extra)
for k in extra:
    row=inspect(k);assert row['Image']==w['Image'] and row['State']['Health']['Status']=='healthy'
    assert any(m.get('Name')==project+'_'+k and m['Destination']=='/data' for m in row['Mounts'])
    assert not row['HostConfig']['PortBindings']
print('three independent workers healthy',flush=True)
compose('up','-d','--no-deps','--pull','never','--wait','--wait-timeout','90','server')
assert all(inspect(k)['Id']==v['Id'] for k,v in old.items() if k!='server')
print(docker('exec',project+'-server-1','python3','-B','-c',"""from provision16 import Provision,post
from pathlib import Path
import sqlite3
p=Provision(Path('/data'));urls=p.fleet.slots
assert len(urls)==len(set(urls))==5
busy={r[0] for r in sqlite3.connect('file:/data/fleet.sqlite?mode=ro',uri=True).execute('select url from slots where status!=?',('retired',))}
for i,url in enumerate(urls):
 d=post(url,'state',{});print(url,d['status'], 'assigned' if url in busy else 'available');assert (d['status'],url in busy)==(('running',True) if i<2 else ('idle',False))
"""))
