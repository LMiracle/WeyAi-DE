"""Disposable local Compose candidate. No external identity exchange or paid API."""
import base64, hashlib, hmac, json, os, secrets, socket, subprocess as sp, time
import ssl,tempfile
import urllib.request as http
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, urlencode

ROOT=Path(__file__).resolve().parents[3]
import zipfile
RC=ROOT/'dist/rc7'
package=ROOT/'dist/WeyAi-DE-2.0.0-rc.6-qa.zip'
with package.open('rb') as f:
    assert hashlib.file_digest(f,'sha256').hexdigest()=='1d3befcb61164a69947a49de1c01bce3f28bc6ce24bc673542ae3c5249f69e17'
    with zipfile.ZipFile(f) as z:pins=json.loads(z.read('images.json'))
pins['worker']=pins['candidate']
extra=[]
managed=False
tag='derc7'+secrets.token_hex(6)
wrap=tag+'_wrap'
env=dict(os.environ,COMPOSE_DISABLE_ENV_FILE='1',DE_WRAP_VOLUME=wrap,DE_LOCAL_MODELS='qwen2.5:1.5b',DE_MODEL_URL='http://host.docker.internal:11434')
for key in ('DE_INTERNAL_TOKEN','DE_BOOTSTRAP_TOKEN','DE_IM_SIGNING_KEY','QA_KEY'):env[key]=secrets.token_hex(32)
with socket.socket() as a,socket.socket() as b:
    for sock,key in [(a,'DE_SERVER_PORT'),(b,'DE_MEMBER_PORT')]:
        sock.bind(('127.0.0.1',0));env[key]=str(sock.getsockname()[1])
admin='http://127.0.0.1:'+env['DE_SERVER_PORT'];member='http://127.0.0.1:'+env['DE_MEMBER_PORT']
opener=http.build_opener(http.ProxyHandler({}))

def docker(*args,data=None):
    return sp.check_output(['docker',*args],input=data,cwd=ROOT,env=env,timeout=150).decode().strip()

def compose(*args):return docker('compose','--env-file',os.devnull,'-p',tag,'-f',str(RC/'compose.yaml'),'-f',str(RC/'fixture.yaml'),*extra,*args)

def call(base,path,body=None,token=''):
    req=http.Request(base+path,None if body is None else json.dumps(body).encode(),{'Content-Type':'application/json'})
    if token:req.add_header('Authorization','Bearer '+token)
    try:
        with opener.open(req,timeout=40) as r:return json.load(r)
    except http.HTTPError as e:raise RuntimeError((path,e.code,json.load(e).get('error'))) from None

def check():
    for svc in ['im','member','server','worker1','worker2']:
        cid=compose('ps','-q',svc);assert cid
        actual=docker('inspect','-f','{{.Image}} {{.State.Health.Status}} {{.HostConfig.RestartPolicy.Name}}',cid)
        assert actual==pins['worker' if svc.startswith('worker') else svc]+' healthy unless-stopped',(svc,actual)
    print('PASS five pinned containers healthy, restart policy verified')

def main():
    compose('up','--pull','never','-d','--wait','--wait-timeout','110');check()
    assert call(admin,'/health')['service']=='DE-Server';call(member,'/health')
    password=secrets.token_urlsafe(28)
    docker('exec','-i',compose('ps','-q','server'),'python3','-B','/enterprise/login16.py',data=(password+'\n').encode())
    session=call(admin,'/api/login',dict(username='admin',password=password))['session']
    tenant=call(admin,'/api/createTenant',dict(name='RC7 QA'),session)['id']
    def op(operation,**kw):return call(admin,'/api/'+operation,dict(tenantId=tenant,**kw),session)
    dept=op('createDepartment',name='研发部')['id']
    owner=op('createMember',name='Alpha',department=dept)['id']
    assert op('bindWey',id=owner,orgId='PeopleQA',userId='Alpha')['sync']=='synced'
    employee=op('onboard',owner=owner,name='QAEmployee',role='Assistant',modelName=env['DE_LOCAL_MODELS'],plugins=[])['id']
    flow=call(member,'/sso/start',dict(client='desktop',delivery='loopback'))
    params=parse_qs(urlsplit(flow['url']).query)
    code=hmac.new(env['QA_KEY'].encode(),('Alpha'+params['code_challenge'][0]).encode(),hashlib.sha256).hexdigest()
    call(member,'/sso/complete',dict(nonce=flow['nonce'],query=urlencode(dict(state=params['state'][0],code=code))))
    token=call(member,'/sso/poll',dict(nonce=flow['nonce']))['session']
    def api(path,body=None):return call(member,'/api/'+path,body,token)
    assert api('auth/me')['activeCompanyId']==tenant
    assert any(p['id']==owner and p['department']=='研发部' for p in api('participants'))
    rooms=[r['id'] for r in api('conversations') if r['kind']=='direct' and employee in r['members']];assert len(rooms)==1
    endpoint='conversations/'+rooms[0]+'/messages'
    actor_marker=secrets.token_hex(8)
    def send(endpoint=endpoint,employee=employee):
        marker=actor_marker+'-'+secrets.token_hex(6);mid=api(endpoint,dict(clientId=marker,body='NODE-PROBE '+marker))['id']
        for _ in range(60):
            replies=[r for r in api(endpoint) if r.get('quotedMessageId')==mid]
            if replies:break
            time.sleep(.6)
        assert len(replies)==1 and replies[0]['authorId']==employee and replies[0]['body']=='NODE-VERIFIED '+marker,'reply mismatch'
        return mid
    first=send();print('PASS admin onboarding, member gateway, IM and Worker exact quoted reply')
    if True:
        group=api('conversations',dict(title='RC7项目组',members=[employee]))['id']
        packet=dict(port=int(env['DE_MEMBER_PORT']),tenant=tenant,group=group,direct=rooms[0],challengeKey=env['QA_KEY'],actorMarker=actor_marker)
        sp.run(['node','qa/validation/im-client/rc7-desktop.cjs'],cwd=ROOT,input=json.dumps(packet).encode(),timeout=270 if os.getenv('DE_RC7_RESTART')=='1' else 130,check=True)
        history=api(endpoint)
        origins=[r['id'] for r in history if r['body']=='NODE-PROBE '+actor_marker+'-desktop']
        assert len(origins)==1 and sum(r.get('quotedMessageId')==origins[0] and r['authorId']==employee and r['body']=='NODE-VERIFIED '+actor_marker+'-desktop' for r in history)==1
        if os.getenv('DE_RC7_RESTART')=='1':
            restart,=[r['id'] for r in history if r['body']=='NODE-PROBE '+actor_marker+'-restart']
            assert sum(r.get('quotedMessageId')==restart and r['authorId']==employee and r['body']=='NODE-VERIFIED '+actor_marker+'-restart' for r in history)==1
            print('PASS independent restart reply',restart)
        route='conversations/'+group+'/messages';msgs=api(route)
        question,=[r['id'] for r in msgs if r['body']=='@QAEmployee NODE-PROBE '+actor_marker+'-group']
        assert sum(r.get('quotedMessageId')==question and r['authorId']==employee and r['body']=='NODE-VERIFIED '+actor_marker+'-group' for r in msgs)==1
        fid,=[r['id'] for r in msgs if r['body']=='文件核对 '+actor_marker]
        assert api(route+'/'+fid+'/files/0')==dict(name='rc7.txt',data=base64.b64encode(('RC7-'+actor_marker).encode()).decode())
        print('PASS independent DM/group quote and attachment byte readback',origins[0],question,fid)
    compose('restart','worker1','worker2');compose('up','--pull','never','-d','--wait','--wait-timeout','100');check()
    second=send();rows=api(endpoint)
    assert all(sum(r.get('quotedMessageId')==mid for r in rows)==1 for mid in [first,second])
    assert next(e for e in op('state')['employees'] if e['id']==employee)['status']=='running'
    print('PASS worker restart, original room, two unique replies and admin readback')

if __name__=='__main__':
    assert docker('context','show')=='desktop-linux' and not docker('volume','ls','-q','--filter','name=^'+wrap+'$')
    assert not docker('ps','-aq','--filter','label=com.docker.compose.project='+tag)
    env.update(DE_SLOTS='http://worker1:8080,http://worker2:8080',COMPOSE_PROFILES='fixed')
    with zipfile.ZipFile(package) as z:
        original=json.loads(z.read('images.json'))
        (RC/'compose.yaml').write_bytes(z.read('compose.yaml').replace(original['worker'].encode(),pins['worker'].encode()))
    fixture=Path(__file__).with_name('rc1-fixture.yaml').read_text().replace('../../../qa/','../../qa/')
    (RC/'fixture.yaml').write_text(fixture.replace('sha256:8648a6eab10b0342e21e8381b9e134d80b96e8d0e4189aea65c82ced6765eef4',pins['server']))
    print('QA project',tag)
    assert docker('volume','create','--label','qa.scope='+tag,wrap)==wrap
    try:
        docker('run','--rm','--pull','never','--network','none','--user','0','-v',wrap+':/secrets','--entrypoint','python3',pins['server'],'-IB','-c',"import os,secrets;os.umask(0o077);f=open('/secrets/de_slot_wrap','xb');f.write(secrets.token_bytes(32));f.flush();os.fchown(f.fileno(),10001,10001);f.close()")
        main()
    finally:
        compose('down','-v','--timeout','20')
        if docker('volume','inspect','-f','{{index .Labels "qa.scope"}}',wrap)==tag:docker('volume','rm',wrap)