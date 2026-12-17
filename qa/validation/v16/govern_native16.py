import os,secrets,subprocess,sys
from pathlib import Path
root=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parents[3]
project='org16qa'+secrets.token_hex(7)
env=dict(os.environ,DE_SERVER_PORT='0',DE_MEMBER_PORT='0',COMPOSE_DISABLE_ENV_FILE='1',DE_LOCAL_MODELS='qwen2.5:1.5b,qwen3:4b',DE_INTERNAL_TOKEN=secrets.token_hex(32),DE_BOOTSTRAP_TOKEN=secrets.token_hex(32))
def compose(*args,stdin=None):
    subprocess.run(['docker','compose','-p',project,'-f','deploy/enterprise16/compose.yaml','-f','deploy/enterprise16/dsh16.yaml',*args],input=stdin,text=True,env=env,cwd=root,check=True,timeout=145)
sys.path.insert(0,str(root/'de-server/sales'))
import sales_model
probe="""
import json,os,urllib.request,urllib.error,time
root=os.environ['DE_BOOTSTRAP_TOKEN']
def call(token,op,**kw):
    base='http://im:8080/member/' if op in ('me','send','history','download') else 'http://server:8080/api/'
    req=urllib.request.Request(base+op,json.dumps(kw).encode(),{'Content-Type':'application/json','Authorization':'Bearer '+token})
    try:
        with urllib.request.urlopen(req,timeout=45) as res:return json.load(res)
    except urllib.error.HTTPError as e:return e.code
teams=[]
for name in ('East','West'):
    t=call(root,'createTenant',name=name,adminName='Admin')
    a=t['token'];d=call(a,'createDepartment',name='Sales')['id']
    m=call(a,'createMember',department=d,name='Chen')['token']
    owner=call(m,'me')['member']
    wanted='qwen3:4b' if name=='East' else 'qwen2.5:1.5b'
    assert call(a,'onboard',owner=owner,name='Lin',role='Sales',limit=10,modelName='unapproved')==400
    assert call(a,'onboard',owner=owner,name='Lin',role='Sales',limit=10,unitFen=True,budgetFen=100)==400
    assert call(a,'onboard',owner=owner,name='Lin',role='Sales',limit=10,inputRate=-1,outputRate=50)==400
    assert not call(a,'state')['employees']
    e=call(a,'onboard',owner=owner,name='Lin',role='Sales',limit=10,modelName=wanted,plugins=['tool-fs'],memory='My manager is '+('JUNIPER' if name=='East' else 'ORCHID'),unitFen=7,budgetFen=10 if name=='East' else 70,inputRate=100 if name=='East' else 300,outputRate=500)
    assert call(a,'inspect',id=e['id'])['modelName']==wanted
    assert isinstance(e,dict) and e['status']=='running',e
    teams.append([a,m,e['id']]);print('running',e['id'],flush=True)
for i,(a,m,e) in enumerate(teams):
    other=teams[1-i][2]
    assert call(a,'pause',id=other)==404
    assert call(m,'history',employee=other)==404
    assert call(m,'history',employee=e)['rows']==[]
print(json.dumps(teams))
"""
chat=probe.split('teams=[]')[0]+"""
for i,(a,m,e) in enumerate(teams):
    mid=call(m,'send',employee=e,text='What is the name of your manager? Only reply with their name.')['id']
    for n in range(75):
        rows=call(m,'history',employee=e)['rows']
        if len(rows)>1:break
        time.sleep(1)
    text=rows[-1]['body'];assert len(text)<90 and '</think>' not in text and 'Okay, let' not in text,'non-final response'
    print('private',e,len(rows),len(text),flush=True)
    assert ['JUNIPER','ORCHID'][i] in rows[-1]['body'].upper() and ['ORCHID','JUNIPER'][i] not in rows[-1]['body'].upper(),'profile memory'
    assert len(rows)==2 and rows[-1]['author']==e and rows[-1]['quote']==mid
"""
with sales_model.local() as model:
    env['DE_MODEL_URL']='http://host.docker.internal:'+str(model.port)
    try:
        compose('up','-d','--wait','--wait-timeout','105')
        def probe_run(source):
            return subprocess.run(['docker','compose','-p',project,'-f','deploy/enterprise16/compose.yaml','-f','deploy/enterprise16/dsh16.yaml','exec','-T','server','python3','-B','-'],input=source,text=True,env=env,cwd=root,check=True,stdout=subprocess.PIPE,timeout=110).stdout
        output=probe_run(probe).splitlines();print(output[:-1]);teams=output[-1]
        compose('stop','server')
        compose('exec','-T','worker1','python3','-B','-',stdin='teams='+teams+'\n'+chat.replace("os.environ['DE_BOOTSTRAP_TOKEN']","None"))
        compose('start','server')
        compose('up','-d','--wait','--wait-timeout','90')
        print(probe_run('teams='+teams+'\n'+probe.split('teams=[]')[0]+"""
a,m,e=teams[0]
for i,(admin,_,key) in enumerate(teams):
    state=call(admin,'inspect',id=key)
    assert state['lastModel']==state['modelName']==['qwen3:4b','qwen2.5:1.5b'][i],state
    assert state['plugins']==['tool-fs'] and state['pluginStatus']=='active'
    rate=[100,300][i]; price=state['tokenPrice']; tokens=state['tokens']
    assert price['inputRate']==rate and price['complete'] and price['outputRate']==500
    assert int(price['knownYuan'].replace('.',''))==tokens['input']*rate+tokens['output']*500
    assert call(teams[1-i][0],'inspect',id=key)==404
    print('PASS scoped estimate',price)
    print('PASS Ollama response',key,state['lastModel'])
assert call(teams[1][0],'revokeModel',id=e)==404
assert call(m,'revokeModel',id=e)==403
assert call(root,'revokeModel',id=e)==403
assert call(a,'revokeModel',id=e)['modelGrant']=='revoked'
assert call(a,'resume',id=e)==403
print('PASS model scope and revoke')
"""))
        compose('down')  # keep dedicated volumes; recreate all services
        compose('up','-d','--wait','--wait-timeout','90')
        print(probe_run('teams='+teams+'\n'+probe.split('teams=[]')[0]+"""
for i,(a,m,e) in enumerate(teams):
    live=call(a,'inspect',id=e)
    print('recovered',live['used'],live['modelGrant'],flush=True)
    assert live['reservedFen']==7 and live['budgetFen']==[10,70][i]
    assert live['modelName']==['qwen3:4b','qwen2.5:1.5b'][i]
    if i==0:
        assert live['modelGrant']=='revoked' and live['status']=='paused'
        assert call(a,'resume',id=e)==403
        assert call(teams[1][0],'grantModel',id=e)==404
        assert call(a,'grantModel',id=e)['status']=='paused'
        assert call(a,'inspect',id=e)['status']=='paused'
        assert call(a,'resume',id=e)['status']=='running'
        live=call(a,'inspect',id=e)
        print('PASS durable revocation and explicit restart')
    assert live['used']==1 and live['status']=='running'
    assert len(call(m,'history',employee=e)['rows'])==2
    assert call(a,'pause',id=e)['status']=='paused'
    assert call(a,'resume',id=e)['status']=='running'
    payload=['YWJj','ZGVm'][i]
    mid=call(m,'send',employee=e,text='Archive',file=dict(name='same.txt',mime='text/plain',dataBase64=payload))['id']
    if i==0:
        for _ in range(60):
            replies=[r for r in call(m,'history',employee=e)['rows'] if r.get('quote')==mid]
            if replies:break
            time.sleep(1)
        assert len(replies)==1 and 'COST_LIMIT' in replies[0]['body'],'budget rejection'
        assert call(a,'inspect',id=e)['used']==1
        print('PASS post-restart budget refusal')
    assert call(m,'download',employee=e,mid=mid,index=0)['data']==payload
    assert call(teams[1-i][1],'download',employee=e,mid=mid,index=0)==404
    assert call(teams[1-i][0],'retire',id=e)==404
print('PASS attachment isolation')
admin,member,key=teams[0]
tenant=call(admin,'state')['actor']['tenant']
assert call(root,'setTenant',id=tenant,active=False)['sync']=='synced'
assert call(member,'me') in (401,403)
assert call(teams[1][0],'inspect',id=teams[1][2])['status']=='running'
assert call(root,'setTenant',id=tenant,active=True)['sync']=='synced'
assert call(admin,'inspect',id=key)['status']=='paused', 'tenant reactivation must not restart workers'
assert call(admin,'resume',id=key)['status']=='running'
assert call(admin,'setMember',id=call(member,'me')['member'],active=False)['sync']=='synced'
assert call(admin,'inspect',id=key)['status']=='paused'
assert call(admin,'resume',id=key)==404
assert call(admin,'setMember',id=call(admin,'state')['members'][0]['id'],active=True)['sync']=='synced'
assert call(admin,'resume',id=key)['status']=='running'
print('PASS suspension, explicit resume and member revocation')
a,m,e=teams[0]
assert call(a,'retire',id=e)['status']=='retired'
assert len(call(m,'history',employee=e)['rows'])>=3
assert call(m,'send',employee=e,text='check')==409
a,m,e=teams[1]
mid=call(m,'send',employee=e,text='Please say hello again.')['id']
for _ in range(75):
    rows=call(m,'history',employee=e)['rows']
    if any(row.get('quote')==mid and row['author']==e and '未完成' not in row['body'] for row in rows):break
    time.sleep(1)
else:raise AssertionError('sibling failed')
print('PASS retirement and sibling reply',call(a,'inspect',id=e)['used'])
"""))
    finally:
        compose('down','-v')
        for cmd in (['ps','-aq'],['volume','ls','-q'],['network','ls','-q']):
            assert not subprocess.check_output(['docker',*cmd,'--filter','label=com.docker.compose.project='+project]).strip()
        print('cleanup verified',project)