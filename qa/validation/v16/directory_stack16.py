import os,secrets,subprocess,sys
from pathlib import Path
root=Path(__file__).resolve().parents[3]
project='org16qa'+secrets.token_hex(7)
env=dict(os.environ,DE_INTERNAL_TOKEN=secrets.token_hex(32),DE_BOOTSTRAP_TOKEN=secrets.token_hex(32))
def compose(*args,stdin=None):
    subprocess.run(['docker','compose','-p',project,'-f','deploy/enterprise16/compose.yaml',*args],input=stdin,text=True,env=env,cwd=root,check=True,timeout=145)
probe="""
import json,os,urllib.request,urllib.error
root=os.environ['DE_BOOTSTRAP_TOKEN']
def call(token,op,**kw):
    base='http://im:8080/member/' if op=='me' else 'http://localhost:8080/api/'
    req=urllib.request.Request(base+op,json.dumps(kw).encode(),{'Content-Type':'application/json','Authorization':'Bearer '+token})
    try:
        with urllib.request.urlopen(req,timeout=12) as res:return json.load(res)
    except urllib.error.HTTPError as e:return e.code
teams=[]
for name in ('East','West'):
    t=call(root,'createTenant',name=name,adminName='Admin')
    assert t['sync']=='synced',t['sync']
    a=t['token'];d=call(a,'createDepartment',name='Sales')['id']
    m=call(a,'createMember',department=d,name='Chen');assert m['sync']=='synced'
    me=call(m['token'],'me');assert me['tenant']==t['id'] and me['member']==m['id']
    teams.append((t,m))
for i in range(2):
    t,m=teams[i];other=teams[1-i][1]
    assert call(t['token'],'setMember',id=other['id'],active=False)==404
    assert call(other['token'],'me')['member']==other['id']
    dept=call(t['token'],'createDepartment',name='Finance')['id']
    assert call(t['token'],'moveMember',id=m['id'],department=dept)['sync']=='synced'
    assert call(m['token'],'me')['department']==dept
print('PASS independent login, reciprocal denials and department projection',flush=True)
t,m=teams[0];assert call(root,'setTenant',id=t['id'],active=False)['sync']=='synced'
assert call(m['token'],'me') in (401,403)
assert call(teams[1][1]['token'],'me')['tenant']==teams[1][0]['id']
print('PASS suspension isolated',flush=True)
"""
try:
    compose('up','-d','--wait','--wait-timeout','105')
    compose('exec','-T','server','python3','-B','-',stdin=probe)
finally:
    compose('down','-v')
    for kind,cmd in [('container',['ps','-aq']),('volume',['volume','ls','-q']),('network',['network','ls','-q'])]:
        assert not subprocess.check_output(['docker',*cmd,'--filter','label=com.docker.compose.project='+project]).strip(),kind
    print('cleanup verified',project)
