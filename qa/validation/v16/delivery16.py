import json,os,sys,subprocess,secrets,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(root/'de-server/sales'))
import sales_model
project='dshqa'+secrets.token_hex(6)
env=dict(os.environ,DE_LOCAL_MODELS='qwen2.5:1.5b,qwen3:4b',DE_INTERNAL_TOKEN=secrets.token_hex(32),DE_BOOTSTRAP_TOKEN=secrets.token_hex(32),DE_MEMBER_PORT='0',DE_SERVER_PORT='0')
cmd=['docker','compose','-p',project,'-f','deploy/enterprise16/compose.yaml','-f','deploy/enterprise16/dsh16.yaml']
def compose(*args,source=None):
    return subprocess.run(cmd+list(args),cwd=root,env=env,input=source,stdout=subprocess.PIPE,encoding='utf8',check=True,timeout=320).stdout
common="""
import json,os,urllib.request,urllib.error,time
root=os.environ['DE_BOOTSTRAP_TOKEN']
def call(token,op,**kw):
    base='http://im:8080/member/' if op in ('me','send','history','download') else 'http://server:8080/api/'
    req=urllib.request.Request(base+op,json.dumps(kw).encode(),{'Content-Type':'application/json','Authorization':'Bearer '+token})
    try:
        with urllib.request.urlopen(req,timeout=45) as res:return json.load(res)
    except urllib.error.HTTPError as e:return e.code
"""
def probe(code):return json.loads(compose('exec','-T','server','python3','-B','-',source=common+code))
with tempfile.TemporaryDirectory() as temp,sales_model.local() as model:
    env['DE_MODEL_URL']='http://host.docker.internal:'+str(model.port)
    try:
        compose('up','-d','--wait')
        tenant,a,m,owner=probe("""
t=call(root,'createTenant',name='QA',adminName='Admin');a=t['token'];d=call(a,'createDepartment',name='Sales')['id']
m=call(a,'createMember',department=d,name='Chen')['token'];owner=call(m,'me')['member']
print(json.dumps([t['id'],a,m,owner]))
""")
        path=Path(temp);key=secrets.token_hex(28);(path/'key').write_text(key);(path/'wrap').write_bytes(secrets.token_bytes(32))
        env.update(DE_MODEL_REMOTE_TENANT=tenant,DE_MODEL_REMOTE_NAME='qa',DE_MODEL_REMOTE_URL='https://provider.invalid/v1',DE_ALLOW_EXTERNAL_MODEL='https://provider.invalid/v1',DE_REMOTE_SECRET_PATH=(path/'key').as_posix(),DE_SLOT_WRAP_PATH=(path/'wrap').as_posix())
        cmd.extend(['-f','deploy/enterprise16/sealed16.yaml']);compose('up','-d','--wait')
        ctx='a,m,owner='+repr([a,m,owner])+'\n'
        e=probe(ctx+"""
assert call(a,'onboard',owner=owner,name='Bad',role='Ops',limit=9,plugins=['unknown'])==400
x=call(a,'onboard',owner=owner,name='Remote',role='Ops',limit=9,modelName='openai/qa')
assert isinstance(x,dict),x
e=x['id'];s=call(a,'inspect',id=e);assert s['sealed'] and 'sealedGrant' not in s
print(json.dumps(e))
""")
        check="import json,pathlib; p=pathlib.Path('/data/control.json'); assert not pathlib.Path('/run/secrets/de_provider').exists();print(json.dumps(json.loads(p.read_bytes())['boot']['sealedGrant']))"
        packet=compose('exec','-T','worker1','python3','-c',check)
        assert key not in packet
        decoded=compose('exec','-T','worker1','node','/app/grant16.mjs','open',source=json.dumps(dict(scope=[tenant,e,'openai/qa',env['DE_MODEL_REMOTE_URL']],packet=json.loads(packet))))
        assert secrets.compare_digest(key,decoded)
        compose('restart','worker1');compose('up','-d','--wait');assert probe(ctx+"print(json.dumps(call(a,'inspect',id="+repr(e)+").get('sealed')))")
        print('PASS sealed key delivery, exact match, restart, missing plugin denied',flush=True)
        ctx+="remote="+repr(e)+"\n"
        local=probe(ctx+"""
x=call(a,'onboard',owner=owner,name='Local',role='Sales',limit=8,modelName='qwen2.5:1.5b',plugins=['tool-fs'])
assert isinstance(x,dict),x
e=x['id'];s=call(a,'inspect',id=e);assert s['plugins']==['tool-fs'];print(json.dumps(e))
""")
        print('PASS selected plugin delivered',flush=True)
        ctx+='e='+repr(local)+'\n'
        status=probe(ctx+"""
mid=call(m,'send',employee=e,text='Hello, please greet me briefly.')['id']
for _ in range(230):
    rows=call(m,'history',employee=e)['rows']
    if len(rows)>1:break
    time.sleep(1)
assert len(rows)==2 and rows[-1]['author']==e and rows[-1]['quote']==mid
print(json.dumps(rows[-1]['body'][:120]))
""")
        print('IM:',status,flush=True)
        state=probe(ctx+"print(json.dumps(call(a,'inspect',id=e)))")
        print('DSH',state['pluginStatus'],state['used'],state['tokens'],flush=True)
        assert state['pluginStatus']=='active' and state['used'] and not state['tokens']['missing']
        print('PASS DSH private IM',flush=True)
    finally:
        compose('down','-v');assert not subprocess.check_output(['docker','volume','ls','-q','--filter','label=com.docker.compose.project='+project]).strip();print('cleanup',project)
