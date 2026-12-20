"""Disposable local Compose candidate. No external identity exchange or paid API."""
import base64, hashlib, hmac, json, os, secrets, socket, subprocess as sp, time
import ssl,tempfile
import urllib.request as http
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, urlencode

ROOT=Path(__file__).resolve().parents[3]
RC=ROOT/'deploy/enterprise20/rc1'
pins=json.loads((RC/'images.json').read_text())
tag='derc1'+secrets.token_hex(6)
wrap=tag+'_wrap'
env=dict(os.environ,COMPOSE_DISABLE_ENV_FILE='1',DE_WRAP_VOLUME=wrap,DE_LOCAL_MODELS='qwen2.5:1.5b',DE_MODEL_URL='http://host.docker.internal:11434')
for key in ('DE_INTERNAL_TOKEN','DE_BOOTSTRAP_TOKEN','DE_IM_SIGNING_KEY','QA_KEY'):env[key]=secrets.token_hex(32)
with socket.socket() as a,socket.socket() as b:
    for sock,key in [(a,'DE_SERVER_PORT'),(b,'DE_MEMBER_PORT')]:
        sock.bind(('127.0.0.1',0));env[key]=str(sock.getsockname()[1])
admin='http://127.0.0.1:'+env['DE_SERVER_PORT'];member='http://127.0.0.1:'+env['DE_MEMBER_PORT']
opener=http.build_opener(http.ProxyHandler({}))

managed=os.getenv('DE_QA_MANAGED')=='1'
node_id=None
extra=[]
def prepare(home):
    global opener,admin,extra
    for name,digest in [('de-node-life25','27dff6093085573bd417018edb5a7be757bf15b55099c2b1a38b9ee9f49d3126'),('runtime-edge','3bd73dc6f91a861218e16106eb9048d7f3920090070695afeb348c57e27f99fa')]:
        assert hashlib.sha256((ROOT/'dist/node20'/name).read_bytes()).hexdigest()==digest
    for part,alias in [('control','server'),('edge','edge')]:
        folder=home/part;folder.mkdir()
        sp.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN='+alias,'-addext','subjectAltName=IP:127.0.0.1,DNS:'+alias,'-keyout',folder/'key','-out',folder/'ca'],check=True,stderr=sp.DEVNULL)
    (home/'control/task-key').write_bytes(secrets.token_bytes(32));(home/'wrap').write_bytes(secrets.token_bytes(32))
    assert home.drive.lower()=='d:'
    env.update(DE_NODE_BIN=(ROOT/'dist/node20').as_posix(),DE_NODE_HOME=home.as_posix(),DE_NODE_WRAP_PATH='/run/desktop/mnt/host/d/'+home.as_posix()[3:]+'/wrap',DE_NODE_NETWORK=tag+'-managed')
    extra=['-f',str(RC/'managed.yaml'),'-f',str(Path(__file__).with_name('rc1-managed-fixture.yaml'))]
    admin=admin.replace('http:','https:')
    opener=http.build_opener(http.ProxyHandler({}),http.HTTPSHandler(context=ssl.create_default_context(cafile=str(home/'control/ca'))))

def until(fn,label):
    for _ in range(75):
        if fn():return
        time.sleep(1)
    raise RuntimeError(label)

def register(op):
    global node_id
    invite=op('nodeInvite',name='RC1 Linux');node_id=invite['nodeId']
    policy=dict(network=env['DE_NODE_NETWORK'],imageId=pins['worker'],socket='/var/run/docker.sock',slotWrapPath=env['DE_NODE_WRAP_PATH'],env=dict(DE_INTERNAL_TOKEN=secrets.token_hex(32),DE_IM_URL='https://edge:8443',DE_IM_CA_B64=base64.b64encode((Path(env['DE_NODE_HOME'])/'edge/ca').read_bytes()).decode(),DE_MODEL_URL=env['DE_MODEL_URL'],DE_LOCAL_MODELS=env['DE_LOCAL_MODELS']),nanoCPUs=1000000000,memory=1073741824,pidsLimit=256)
    packet=dict(invite={k:invite[k] for k in ('tenantId','nodeId','token')},policy=policy)
    compose('--profile','managed','up','--pull','never','--no-deps','--no-start','node')
    node=compose('--profile','managed','ps','-aq','node');assert node
    volume=docker('inspect','-f','{{range .Mounts}}{{if eq .Destination "/node-state"}}{{.Name}}{{end}}{{end}}',node)
    assert volume==tag+'_node-state'
    docker('run','--rm','-i','--network','none','--user','0','-v',volume+':/state','--entrypoint','python3',pins['server'],'-IB','-c',"import os,sys,json;os.umask(0o077);os.chmod('/state',0o700);[json.dump(v,open('/state/'+k,'x')) for k,v in json.load(sys.stdin).items()]",data=json.dumps(packet).encode())
    docker('start',node)
    until(lambda:any(x['nodeId']==node_id and x['status']=='online' for x in op('nodeList')['nodes']),'node not online')
    print('PASS managed node enrolled, TLS heartbeat readback')

def cleanup_managed():
    if node_id:
        for c in docker('ps','-aq','--filter','label=de.node='+node_id).splitlines():
            assert env['DE_NODE_NETWORK'] in json.loads(docker('inspect','-f','{{json .NetworkSettings.Networks}}',c))
            docker('rm','-fv',c)
        for v in docker('volume','ls','-q','--filter','label=de.node='+node_id).splitlines():docker('volume','rm',v)

def docker(*args,data=None):
    return sp.check_output(['docker',*args],input=data,cwd=ROOT,env=env,timeout=150).decode().strip()

def compose(*args):return docker('compose','--env-file',os.devnull,'-p',tag,'-f',str(RC/'compose.yaml'),'-f',str(Path(__file__).with_name('rc1-fixture.yaml')),*extra,*args)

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
    tenant=call(admin,'/api/createTenant',dict(name='RC1 QA'),session)['id']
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
    if managed:
        register(op)
        dynamic=op('onboard',owner=owner,name='DynamicQA',role='Support',nodeId=node_id,requestId=secrets.token_hex(16),modelName=env['DE_LOCAL_MODELS'])['id']
        def read():return next(e for e in op('state')['employees'] if e['id']==dynamic)
        until(lambda:read()['status']=='running','activation')
        container=docker('ps','-q','--filter','label=de.node='+node_id,'--filter','label=de.employee='+dynamic);assert container
        assert docker('inspect','-f','{{.Image}}',container)==pins['worker']
        assert not any(m['Destination']=='/var/run/docker.sock' for m in json.loads(docker('inspect','-f','{{json .Mounts}}',container)))
        room=next(r['id'] for r in api('conversations') if r['kind']=='direct' and dynamic in r['members']);assert room!=rooms[0]
        route='conversations/'+room+'/messages';send(route,dynamic)
        op('revokeModel',id=dynamic);until(lambda:read()['modelGrant']=='revoked','revoke');assert read()['status']=='paused'
        send();assert op('grantModel',id=dynamic)['status']=='paused';op('resume',id=dynamic);until(lambda:read()['status']=='running','resume');send(route,dynamic)
        op('revokeModel',id=dynamic);until(lambda:read()['modelGrant']=='revoked','second revoke')
        op('archiveEmployee',id=dynamic);until(lambda:read()['status']=='retired','retire')
        assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',container)=='exited no'
        assert next(r for r in api('conversations') if r['id']==room)['readonly'];send()
        print('PASS dynamic delivery, revoke, regrant, resume, archive and fixed employee continuity')
    if os.getenv('DE_QA_DESKTOP')=='1':
        packet=dict(port=int(env['DE_MEMBER_PORT']),tenant=tenant,direct=rooms[0],challengeKey=env['QA_KEY'],actorMarker=actor_marker)
        sp.run(['node','qa/validation/im-client/rc1-desktop.cjs'],cwd=ROOT,input=json.dumps(packet).encode(),timeout=130,check=True)
        history=api(endpoint)
        origins=[r['id'] for r in history if r['body']=='NODE-PROBE '+actor_marker+'-desktop']
        assert len(origins)==1 and sum(r.get('quotedMessageId')==origins[0] and r['authorId']==employee and r['body']=='NODE-VERIFIED '+actor_marker+'-desktop' for r in history)==1
        print('PASS desktop origin, author and quoted reply independently verified')
    compose('restart','worker1','worker2');compose('up','--pull','never','-d','--wait','--wait-timeout','100');check()
    second=send();rows=api(endpoint)
    assert all(sum(r.get('quotedMessageId')==mid for r in rows)==1 for mid in [first,second])
    assert next(e for e in op('state')['employees'] if e['id']==employee)['status']=='running'
    print('PASS worker restart, original room, two unique replies and admin readback')

if __name__=='__main__':
    assert docker('context','show')=='desktop-linux' and not docker('volume','ls','-q','--filter','name=^'+wrap+'$')
    assert not docker('ps','-aq','--filter','label=com.docker.compose.project='+tag)
    if managed:
        temp=tempfile.TemporaryDirectory(dir=ROOT/'.de16',prefix=tag);prepare(Path(temp.name))
    assert docker('volume','create','--label','qa.scope='+tag,wrap)==wrap
    try:
        docker('run','--rm','--pull','never','--network','none','--user','0','-v',wrap+':/secrets','--entrypoint','python3',pins['server'],'-IB','-c',"import os,secrets;os.umask(0o077);f=open('/secrets/de_slot_wrap','xb');f.write(secrets.token_bytes(32));f.flush();os.fchown(f.fileno(),10001,10001);f.close()")
        main()
    finally:
        if managed:cleanup_managed()
        compose('--profile','managed','down','-v','--timeout','20')
        if docker('volume','inspect','-f','{{index .Labels "qa.scope"}}',wrap)==tag:docker('volume','rm',wrap)
