"""Disposable local Compose candidate. No external identity exchange or paid API."""
import base64, hashlib, hmac, json, os, secrets, socket, subprocess as sp, time
import ssl,tempfile
import urllib.request as http
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, urlencode

ROOT=Path(__file__).resolve().parents[3]
import zipfile
RC=ROOT/'dist/rc7'
package=ROOT/'dist/WeyAi-DE-2.0.0-rc.7-qa.zip'
with package.open('rb') as f:
    assert hashlib.file_digest(f,'sha256').hexdigest()=='8d4b3f48609f1262e44335b2ee7ed80a2434c758ae21a26fce72300a9b4c18c6'
    with zipfile.ZipFile(f) as z:
        pins=json.loads(z.read('images.json'))
        with z.open('windows/WeyAi-IM-Setup-2.0.0-rc.7.exe') as exe:
            installer_hash=hashlib.sha256()
            for block in iter(lambda:exe.read(1<<20),b''):installer_hash.update(block)
            assert installer_hash.hexdigest()=='1804123e1ae3f6c6e55400fec4d9fe24f8ef11b6b439842f0d99b2fce81edd8c'
        with z.open('store/index.json') as index:assert pins['candidate'] in json.load(index)
# This gate exercises the upgraded worker, not the old upgrade source.
pins['worker']=pins['candidate']
if os.environ.get('DE_QA_SDK_IMAGE'):
    import re
    image=os.environ['DE_QA_SDK_IMAGE']
    if not re.fullmatch('sha256:[0-9a-f]{64}',image):raise ValueError('expected immutable QA image ID')
    pins['worker']=image
    print('QA SDK integration, not release evidence',image)
extra=[]
node_id=None
tag='derc47'+secrets.token_hex(6)
wrap=tag+'_wrap'
env=dict(os.environ,COMPOSE_DISABLE_ENV_FILE='1',DE_WRAP_VOLUME=wrap,DE_LOCAL_MODELS='qwen2.5:1.5b',DE_MODEL_URL='http://host.docker.internal:11434')
for key in ('DE_INTERNAL_TOKEN','DE_BOOTSTRAP_TOKEN','DE_IM_SIGNING_KEY','QA_KEY'):env[key]=secrets.token_hex(32)
with socket.socket() as a,socket.socket() as b:
    for sock,key in [(a,'DE_SERVER_PORT'),(b,'DE_MEMBER_PORT')]:
        sock.bind(('127.0.0.1',0));env[key]=str(sock.getsockname()[1])
admin='http://127.0.0.1:'+env['DE_SERVER_PORT'];member='http://127.0.0.1:'+env['DE_MEMBER_PORT']
opener=http.build_opener(http.ProxyHandler({}))

def prepare(home):
    global opener,admin,extra
    with zipfile.ZipFile(package) as z:
        for name in ('de-node-rc6','runtime-edge'):
            (home/name).write_bytes(z.read('bin/'+name))
        (home/'managed.yaml').write_bytes(z.read('managed.yaml').replace(json.loads(z.read('images.json'))['worker'].encode(),pins['worker'].encode()))
    (home/'store').mkdir()
    (home/'control').mkdir();(home/'control/recipients').mkdir()
    for part,alias in [('control','server'),('edge','edge')]:
        folder=home/part;folder.mkdir(exist_ok=True)
        sp.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN='+alias,'-addext','subjectAltName=IP:127.0.0.1,DNS:'+alias,'-keyout',folder/'key','-out',folder/'ca'],check=True,stderr=sp.DEVNULL)
    (home/'control/task-key').write_bytes(secrets.token_bytes(32))
    assert home.drive.lower()=='d:'
    env.update(DE_NODE_BIN=home.as_posix(),DE_NODE_HOME=home.as_posix(),DE_NODE_WRAP_PATH='/node-keys/de_slot_wrap',DE_NODE_NETWORK=tag+'_managed',DE_NODE_WRAP_VOLUME=tag+'_nodewrap',DE_NODE_WRAP_DIR='/node-keys',DE_SLOTS='',COMPOSE_PROFILES='')
    extra=['-f',str(home/'managed.yaml'),'-f',str(Path(__file__).with_name('rc1-managed-fixture.yaml'))]
    admin=admin.replace('http:','https:')
    opener=http.build_opener(http.ProxyHandler({}),http.HTTPSHandler(context=ssl.create_default_context(cafile=str(home/'control/ca'))))

def until(fn,label):
    for _ in range(75):
        if fn():return
        time.sleep(1)
    raise RuntimeError(label)

def register(op):
    global node_id
    invite=op('nodeInvite',name='RC7 Linux');node_id=invite['nodeId']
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

def compose(*args):return docker('compose','--env-file',os.devnull,'-p',tag,'-f',str(home/'compose.yaml'),'-f',str(home/'fixture.yaml'),*extra,*args)

def call(base,path,body=None,token=''):
    req=http.Request(base+path,None if body is None else json.dumps(body).encode(),{'Content-Type':'application/json'})
    if token:req.add_header('Authorization','Bearer '+token)
    try:
        with opener.open(req,timeout=40) as r:return json.load(r)
    except http.HTTPError as e:raise RuntimeError((path,e.code,json.load(e).get('error'))) from None

def check():
    for svc in ['im','member','server']:
        cid=compose('ps','-q',svc);assert cid
        actual=docker('inspect','-f','{{.Image}} {{.State.Health.Status}} {{.HostConfig.RestartPolicy.Name}}',cid)
        assert actual==pins['worker' if svc.startswith('worker') else svc]+' healthy unless-stopped',(svc,actual)
    print('PASS three pinned containers healthy, restart policy verified')

files=os.getenv('DE_RC7_FILES')=='1'
team=os.getenv('DE_RC7_TEAM')=='1'

def setup_scope(op,tenant,owner,employee):
    beta=op('createMember',name='Beta',department=op('createDepartment',name='复核部')['id'])['id']
    assert op('bindWey',id=beta,orgId='PeopleQA',userId='Beta')['sync']=='synced'
    other=op('onboard',owner=owner,name='小刘',role='复核',nodeId=node_id,requestId=secrets.token_hex(16),modelName=env['DE_LOCAL_MODELS'])['id']
    until(lambda:any(r['id']==other and r['status']=='running' and r['nodeId']==node_id for r in op('state')['employees']),'second worker')
    workers=docker('ps','-q','--filter','label=de.node='+node_id).splitlines()
    assert len(workers)==2 and all(docker('inspect','-f','{{.Image}}',x)==pins['worker'] for x in workers)
    assert len({docker('inspect','-f','{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}',x) for x in workers})==2
    gateway='http://'+compose('port','beta','8080');assert gateway.startswith('http://127.0.0.1:')
    flow=call(gateway,'/sso/start',dict(client='desktop',delivery='loopback'))
    params=parse_qs(urlsplit(flow['url']).query)
    code=hmac.new(env['QA_KEY'].encode(),('Beta'+params['code_challenge'][0]).encode(),hashlib.sha256).hexdigest()
    call(gateway,'/sso/complete',dict(nonce=flow['nonce'],query=urlencode(dict(state=params['state'][0],code=code))))
    token=call(gateway,'/sso/poll',dict(nonce=flow['nonce']))['session']
    def bapi(path,body=None):return call(gateway,'/api/'+path,body,token)
    assert bapi('auth/me')['activeCompanyId']==tenant
    def set_scope(rev,people,groups):
        rules=dict(all=False,departments=[],groups=groups,members=people)
        saved=op('serviceScope',id=employee,revision=rev,rules=rules)
        assert saved['revision']==rev+1 and saved['rules']==rules and op('serviceScope',id=employee)==saved
    set_scope(0,[owner,beta],[])
    return beta,other,bapi,set_scope


def verify_scope(api,bapi,employee,owner,beta,group,endpoint,set_scope,alpha_marker):
    def access():return next(p for p in bapi('participants') if p['id']==employee)['serviceAccess']
    def mine():return [r['id'] for r in bapi('conversations') if r['kind']=='direct' and employee in r['members']]
    def deny(fn,status):
        try:fn()
        except RuntimeError as err:assert err.args[0][1]==status,err
        else:raise AssertionError('unexpected member access')
    assert access()=='direct';room,=mine();route='conversations/'+room+'/messages';assert route!=endpoint
    for fn,denied in [(api,route),(bapi,endpoint)]:
        deny(lambda:fn(denied),404);deny(lambda:fn(denied,dict(clientId=secrets.token_hex(8),body='forbidden')),404)
    def probe(fn,path,marker,prefix=''):
        mid=fn(path,dict(clientId=marker,body=prefix+'NODE-PROBE '+marker))['id']
        def answers():return [x for x in fn(path) if x.get('quotedMessageId')==mid]
        until(answers,'reply '+marker);reply,=answers()
        assert reply['authorId']==employee and reply['body']=='NODE-VERIFIED '+marker,reply['body'][:80]
        return mid
    # The fixture detects mixed actor prefixes; Alpha keeps one across API and PC.
    a,b=alpha_marker,secrets.token_hex(8)
    first=probe(api,endpoint,a+'-first');second=probe(bapi,route,b+'-second');third=probe(api,endpoint,a+'-third')
    assert a not in json.dumps(bapi(route)) and b not in json.dumps(api(endpoint))
    print('PASS reciprocal 404 and isolated member replies A/B/A',first,second,third)
    set_scope(1,[owner],[group]);assert access()=='group' and not mine()
    deny(lambda:bapi(route),404);deny(lambda:bapi(route,dict(clientId=b+'-blocked',body='forbidden')),404)
    deny(lambda:bapi('conversations/direct',dict(otherId=employee)),403)
    groupmid=probe(bapi,'conversations/'+group+'/messages',b+'-shared','@QAEmployee ')
    set_scope(2,[owner],[]);assert access()=='none' and not mine();deny(lambda:bapi(route),404)
    set_scope(3,[owner,beta],[]);assert mine()==[room] and access()=='direct'
    assert sum(x.get('quotedMessageId')==second for x in bapi(route))==1
    print('PASS live direct/group/none/direct and original room restored',groupmid)

def memory_gate(api,bapi,endpoint,employee,container):
    secret='HT'+secrets.token_hex(6).upper()
    def ask(client,path,text,want):
        mid=client(path,dict(clientId=secrets.token_hex(16),body=text))['id']
        def replies():return [r for r in client(path) if r.get('quotedMessageId')==mid and r['authorId']==employee]
        until(replies,'memory response');reply,=replies()
        assert reply['body']==want,('memory mismatch',mid,len(reply['body']))
        return mid
    seed=ask(api,endpoint,'请记住：海棠项目的验收代号是'+secret+'。请回复已记录。','已记录')
    probe="""import json,pathlib,sqlite3,sys
root=pathlib.Path('/data/employee/dsh-state/memos')
def rows(f,sql,*args):
 with sqlite3.connect(f.as_uri()+'?mode=ro',uri=True) as db:return db.execute(sql,args).fetchall()
q,=root.glob('*.sqlite');db,=root.rglob('memory.db')
job=rows(q,'select stamp,question is null,answer is null from jobs where mid=?',sys.argv[1])
trace=rows(db,'select session_id,length(vec_summary) from traces where ts=?',job[0][0]) if job else []
print(json.dumps([job,trace]))"""
    def capture():return json.loads(docker('exec',container,'python3','-IB','-c',probe,seed))
    until(lambda:bool(capture()[1]) and capture()[0][0][1:]==[1,1],'durable memory capture')
    baseline=capture();sid,size=baseline[1][0];assert size>0
    print('PASS durable MemOS trace, queue cleared',seed,size)
    volume=docker('inspect','-f','{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}',container)
    assert volume and docker('volume','inspect','-f','{{index .Labels "de.node"}}',volume)==node_id
    assert docker('inspect','-f','{{index .Config.Labels "de.employee"}}',container)==employee
    started=docker('inspect','-f','{{.State.StartedAt}}',container)
    docker('stop','-t','30',container);assert docker('inspect','-f','{{.State.Status}}',container)=='exited'
    isolate="""import pathlib,re,sys
root=pathlib.Path('/data/employee/dsh-state');sid=sys.argv[1];assert re.fullmatch('de-[a-f0-9]{24}',sid)
old=root/sid;archive=root/('qa-prior-'+sid);assert old.resolve()==old and (old/'initialized').is_file() and not archive.exists()
old.rename(archive);assert not old.exists() and (archive/'initialized').is_file()"""
    docker('run','--rm','--pull','never','--network','none','--user','10001:10001','--cap-drop','ALL','-v',volume+':/data','--entrypoint','python3',pins['worker'],'-IB','-c',isolate,sid)
    docker('start',container);until(lambda:docker('inspect','-f','{{.State.Health.Status}}',container)=='healthy','worker restart')
    assert started!=docker('inspect','-f','{{.State.StartedAt}}',container) and capture()==baseline
    print('PASS original volume, old DSH journal isolated and MemOS trace unchanged')
    prompt='海棠项目的验收代号是什么？请只回复代号。'
    owner_mid=ask(api,endpoint,prompt,secret)
    room,=[r['id'] for r in bapi('conversations') if r['kind']=='direct' and employee in r['members']]
    route='conversations/'+room+'/messages';assert route!=endpoint
    guest_mid=ask(bapi,route,prompt,'未读取到记忆')
    assert secret not in json.dumps(bapi(route))
    events=docker('exec',compose('ps','-q','model'),'python3','-IB','-c',"print(open('/tmp/rc7-memory').read())").splitlines()
    assert events==['seed','memory-only','absent'],events
    print('PASS owner memory-only recall and second member no private token in prompt',owner_mid,guest_mid)


def pause_gate(op,api,bapi,employee,endpoint,group,container):
    def row():return next(e for e in op('state')['employees'] if e['id']==employee)
    room,=[r['id'] for r in bapi('conversations') if r['kind']=='direct' and employee in r['members']]
    routes=[(api,endpoint,''),(bapi,'conversations/'+room+'/messages',''),(bapi,'conversations/'+group+'/messages','@QAEmployee ')]
    markers=[secrets.token_hex(8) for _ in routes];blocked=[]
    def send(i,phase):
        fn,path,prefix=routes[i];label=markers[i]+'-'+phase
        return fn(path,dict(clientId=label,body=prefix+'NODE-PROBE '+label))['id']
    def replies(i,mid):
        fn,path,_=routes[i];return [r for r in fn(path) if r.get('quotedMessageId')==mid and r['authorId']==employee]
    for phase in ('pause','revokeModel'):
        op(phase,id=employee);until(lambda:row()['status']=='paused','pause')
        if phase=='revokeModel':assert row()['modelGrant']=='revoked'
        blocked.extend((i,send(i,phase.lower())) for i in range(3))
        assert not any(replies(i,mid) for i,mid in blocked)
        if phase=='revokeModel':
            op('grantModel',id=employee);assert row()['status']=='paused'
        op('resume',id=employee);until(lambda:row()['status']=='running','resume')
        time.sleep(5)
        leaked=[(i,mid) for i,mid in blocked if replies(i,mid)]
        print('paused replay check',phase,leaked);assert not leaked,'paused command replayed'
        for i in range(3):
            mid=send(i,'live'+phase.lower());until(lambda:replies(i,mid),'fresh reply')
            assert len(replies(i,mid))==1 and 'NODE-VERIFIED' in replies(i,mid)[0]['body']
        assert not any(replies(i,mid) for i,mid in blocked)
        print('PASS no replay and fresh replies',phase)
    probe="""import sqlite3,json,sys
with sqlite3.connect('file:/data/employee/requests.sqlite?mode=ro',uri=True) as db:
 for mid in json.load(sys.stdin):
  assert not db.execute('select 1 from claims where mid=? or mid like ?',(mid,mid+':%')).fetchone()
 print('PASS no paused task claims')"""
    print(docker('exec','-i',container,'python3','-IB','-c',probe,data=json.dumps([mid for _,mid in blocked]).encode()))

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
    register(op)
    employee=op('onboard',owner=owner,name='QAEmployee',role='Assistant',nodeId=node_id,requestId=secrets.token_hex(16),modelName=env['DE_LOCAL_MODELS'])['id']
    def read():return next(e for e in op('state')['employees'] if e['id']==employee)
    until(lambda:read()['status']=='running','dynamic activation')
    assert read()['nodeId']==node_id
    container,=docker('ps','-q','--filter','label=de.node='+node_id,'--filter','label=de.employee='+employee).splitlines()
    assert docker('inspect','-f','{{.Image}}',container)==pins['worker']
    assert not any(x['Destination']=='/var/run/docker.sock' for x in json.loads(docker('inspect','-f','{{json .Mounts}}',container)))
    print('PASS dynamic employee',node_id,container)
    if team:beta,other,bapi,set_scope=setup_scope(op,tenant,owner,employee)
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
    if os.getenv('DE_RC7_STABILITY'):
        assert team
        import runpy
        def relogin():
            nonlocal session
            session=call(admin,'/api/login',dict(username='admin',password=password))['session']
        exercise=runpy.run_path(str(Path(__file__).with_name('stability7.py')))['exercise']
        return exercise(api,op,[employee,other],compose,docker,tag,node_id,pins,relogin,RC/(tag+'.jsonl'),int(os.environ['DE_RC7_STABILITY']))
    actor_marker=secrets.token_hex(8)
    if team:
        shared=api('conversations',dict(title='服务范围验证',members=[employee,beta]))['id']
        if os.getenv('DE_RC7_PAUSE')=='1':return pause_gate(op,api,bapi,employee,endpoint,shared,container)
        verify_scope(api,bapi,employee,owner,beta,shared,endpoint,set_scope,actor_marker)
    if os.getenv('DE_RC7_MEMORY')=='1':
        assert team;memory_gate(api,bapi,endpoint,employee,container)
    group=api('conversations',dict(title='RC7项目组',members=[employee,other,beta] if team else [employee]))['id']
    packet=dict(team=team,imRestart=os.getenv('DE_RC7_IM_RESTART')=='1',port=int(env['DE_MEMBER_PORT']),tenant=tenant,group=group,direct=rooms[0],challengeKey=env['QA_KEY'],actorMarker=actor_marker)
    if files:packet['fileProbe']='RC7-'+secrets.token_hex(12)
    with tempfile.TemporaryDirectory(dir=RC,prefix='sync-') as tmp:
        signal=Path(tmp);packet['signal']=tmp
        with sp.Popen(['node','qa/validation/im-client/rc7-desktop.cjs'],cwd=ROOT,stdin=sp.PIPE,env=dict(os.environ,DE_RC7_RESTART='1')) as client:
            client.stdin.write(json.dumps(packet).encode());client.stdin.close()
            def wait_pc(phase):
                for _ in range(300):
                    if (signal/phase).exists():return
                    if client.poll() is not None:
                        for path in [endpoint,'conversations/'+group+'/messages']:
                            print('QA last rows',[(r['authorId'],r.get('quotedMessageId'),r.get('body','')[:85]) for r in api(path)[-6:]])
                        if files:print('QA tool trace',docker('logs','--tail','12',compose('ps','-q','model'))[:650])
                        raise RuntimeError('desktop exited before '+phase)
                    time.sleep(1)
                raise TimeoutError(phase)
            if packet['imRestart']:
                wait_pc('imrestart')
                def owned(role):
                    cid=compose('--profile','managed','ps','-q',role)
                    assert cid and docker('inspect','-f','{{index .Config.Labels "com.docker.compose.project"}}',cid)==tag
                    return cid
                im=owned('im');others=[owned(x) for x in ('server','member','node','edge')]+[container]
                def started(cid):return docker('inspect','-f','{{.State.StartedAt}}',cid)
                def roster():return sorted(next(x for x in api('conversations') if x['id']==group)['members'])
                original=roster();group_path='conversations/'+group+'/messages'
                def history_ids(path):return [(r['id'],r.get('quotedMessageId')) for r in api(path)]
                prior=history_ids(group_path);assert prior and employee in original
                def cursor():return int(docker('exec',container,'python3','-IB','-c',"import sqlite3;print(sqlite3.connect('file:/data/employee/requests.sqlite?mode=ro',uri=True).execute('select seq from direct_cursor').fetchone()[0])"))
                assert read()['status']=='running' and docker('inspect','-f','{{index .Config.Labels "de.node"}}',container)==node_id
                progress=cursor();docker('pause',container)
                try:
                    assert docker('inspect','-f','{{.State.Paused}}',container)=='true'
                    queued=api(endpoint,dict(clientId=actor_marker+'-queued',body='NODE-PROBE '+actor_marker+'-queued'))['id']
                    original_dm=history_ids(endpoint);assert (queued,None) in original_dm and not any(q==queued for _,q in original_dm)
                    before=list(map(started,others));stamp=started(im)
                    assert docker('inspect','-f','{{.Image}}',im)==pins['im']
                    docker('stop','-t','30',im);assert docker('inspect','-f','{{.State.Status}}',im)=='exited'
                    docker('start',im);until(lambda:docker('inspect','-f','{{.State.Health.Status}}',im)=='healthy','IM health')
                    assert stamp!=started(im) and list(map(started,others))==before
                    assert api('auth/me')['activeCompanyId']==tenant and roster()==original
                    assert history_ids(group_path)==prior and history_ids(endpoint)==original_dm
                    print('PASS IM-only restart, original session, roster, DM/group IDs and frozen cursor',im,queued,progress)
                    (signal/'imrestart.ok').touch();wait_pc('connected')
                    assert docker('inspect','-f','{{.State.Paused}}',container)=='true'
                finally:docker('unpause',container)
                (signal/'connected.ok').touch()
            wait_pc('revoke')
            if packet['imRestart']:
                assert cursor()>progress and list(map(started,others))==before
                print('PASS consumer cursor advanced',progress,cursor())
            op('revokeModel',id=employee);until(lambda:read()['modelGrant']=='revoked','revoke');assert read()['status']=='paused'
            try:op('resume',id=employee)
            except RuntimeError as error:assert error.args[0][1]==403,error
            else:raise AssertionError('revoked employee resumed')
            assert op('grantModel',id=employee)['status']=='paused';assert read()['status']=='paused'
            op('resume',id=employee);until(lambda:read()['status']=='running','resume')
            assert docker('inspect','-f','{{.State.Status}}',container)=='running'
            print('PASS revoked resume denied, regrant paused until explicit resume',container)
            (signal/'revoke.ok').touch();wait_pc('archive')
            history=api(endpoint)
            if files:
                source,=[r for r in history if r['authorId']!=employee and any(x['name']=='order.txt' for x in r.get('attachments') or [])]
                mid=source['id'];assert packet['fileProbe'] not in source['body']
                replies=[r for r in history if r.get('quotedMessageId')==mid and r['authorId']==employee]
                delivered,=[r for r in replies if r.get('attachments')];assert delivered['attachments'][0]['name']=='result.txt'
                expected=packet['fileProbe'].encode()
                for msg,content in [(mid,'订单号：'.encode()+expected),(delivered['id'],expected)]:
                    file_path=endpoint+'/'+msg+'/files/0'
                    assert base64.b64decode(api(file_path)['data'],validate=True)==content
                    if team:
                        try:bapi(file_path)
                        except RuntimeError as exc:assert exc.args[0][1]==404,exc
                        else:raise AssertionError('other member accessed private file')
                if team:print('PASS second authorized member denied both private files')
                audit=json.loads(docker('exec',container,'python3','-IB','-c',"""import sqlite3,sys,hashlib,pathlib,json
mid=sys.argv[1]
db=sqlite3.connect('file:/data/employee/requests.sqlite?mode=ro',uri=True)
p=pathlib.Path('/data/employee/files/result.txt')
print(json.dumps(dict(source=db.execute('select sha from received16 where stored=?',(mid+'.txt',)).fetchone()[0],file=hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None,tools=db.execute('SELECT tool,status FROM events WHERE origin=? ORDER BY step',(mid,)).fetchall(),usage=db.execute('SELECT count(*),count(r.mid),sum(incoming),sum(outgoing) FROM claims c LEFT JOIN receipts16 r USING(mid) WHERE c.mid=? OR c.mid LIKE ?', (mid,mid+':%')).fetchone(),inbox=db.execute('select count(*) from direct_inbox').fetchone()[0])))""",mid))
                assert audit['source']==hashlib.sha256('订单号：'.encode()+expected).hexdigest()
                assert audit['file']==hashlib.sha256(expected).hexdigest() and audit['tools']==[['read','called'],['write','called']],audit
                calls,receipts,inc,out=audit['usage'];assert calls==receipts and calls>=3 and inc>0 and out>0,audit
                print('PASS original upload / workspace / quoted attachment / PC download',mid,delivered['id'],audit)
            for phase in ('desktop','restart','regrant')+(('queued','imback') if packet['imRestart'] else ()):
                mid,=[r['id'] for r in history if r['body']=='NODE-PROBE '+actor_marker+'-'+phase]
                assert sum(r.get('quotedMessageId')==mid and r['authorId']==employee and r['body']=='NODE-VERIFIED '+actor_marker+'-'+phase for r in history)==1
                print('PASS independent DM',phase,mid)
            route='conversations/'+group+'/messages';msgs=api(route)
            question,=[r['id'] for r in msgs if r['body']=='@QAEmployee NODE-PROBE '+actor_marker+'-group']
            assert sum(r.get('quotedMessageId')==question and r['authorId']==employee and r['body']=='NODE-VERIFIED '+actor_marker+'-group' for r in msgs)==1
            fid,=[r['id'] for r in msgs if r['body']=='文件核对 '+actor_marker]
            assert api(route+'/'+fid+'/files/0')==dict(name='rc7.txt',data=base64.b64encode(('RC7-'+actor_marker).encode()).decode())
            if team:
                root,=[r['id'] for r in msgs if 'ASK-LIU' in r['body']]
                posts=[r for r in msgs if r.get('quotedMessageId')==root]
                assert [r['authorId'] for r in posts]==[employee,other]
                assert '小刘，帮我核对' in posts[0]['body'] and '37 件' in posts[1]['body']
                assert not any(x.get('quotedMessageId') in {r['id'] for r in posts} for x in msgs)
                assert [r['id'] for r in bapi(route) if r.get('quotedMessageId')==root]==[r['id'] for r in posts]
                print('PASS two independent group readers, single handoff and no nested loop',root)
            print('PASS group and attachment bytes',question,fid)
            op('revokeModel',id=employee);until(lambda:read()['modelGrant']=='revoked','revoke again')
            op('archiveEmployee',id=employee);until(lambda:read()['status']=='retired','retire')
            assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',container)=='exited no'
            assert next(r for r in api('conversations') if r['id']==rooms[0])['readonly']
            try:api(endpoint,dict(clientId=secrets.token_hex(10),body='must not send'))
            except RuntimeError as err:assert err.args[0][1]==403,err
            else:raise AssertionError('retired DM writable')
            (signal/'archive.ok').touch();assert client.wait(timeout=110)==0
            assert not docker('ps','-q','--filter','label=de.node='+node_id,'--filter','label=de.employee='+employee)
            if team:assert len(docker('ps','-q','--filter','label=de.node='+node_id).splitlines())==1
            print('PASS archived off and member write denied')

if __name__=='__main__':
    assert docker('context','show')=='desktop-linux' and not docker('volume','ls','-q','--filter','name=^'+wrap+'$')
    assert not docker('ps','-aq','--filter','label=com.docker.compose.project='+tag)
    for name,pin in [('WeyAi IM.exe','b23837b7bf628aa17b4c1534337b2f2953f046fdeee2ad105426a198c5b41acc'),('resources/app.asar','8f1c943b2a373b420df96ea0effc367251dfcd39c2ef0cbecb673f0406a9381d')]:
        with (RC/'nsis-readback/app'/name).open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==pin
    with tempfile.TemporaryDirectory(dir=RC,prefix='managed-') as tmp:
        home=Path(tmp);prepare(home)
        with zipfile.ZipFile(package) as z:
            (home/'compose.yaml').write_bytes(z.read('compose.yaml').replace(json.loads(z.read('images.json'))['worker'].encode(),pins['worker'].encode()))
        fixture=Path(__file__).with_name('rc1-fixture.yaml').read_text()
        if team:
            env['RC7_MEMBER_IMAGE']=pins['member']
            fixture=fixture.replace('  model:',Path(__file__).with_name('rc7-beta.yaml').read_text()+'\n  model:')
        (home/'fixture.yaml').write_text(fixture.replace('sha256:8648a6eab10b0342e21e8381b9e134d80b96e8d0e4189aea65c82ced6765eef4',pins['server']))
        print('QA project',tag)
        volumes=[wrap,env['DE_NODE_WRAP_VOLUME']]
        try:
            for volume in volumes:
                assert not docker('volume','ls','-q','--filter','name=^'+volume+'$')
                assert docker('volume','create','--label','de.owner='+tag,volume)==volume
                docker('run','--rm','--pull','never','--network','none','--user','0','-v',volume+':/secrets','--entrypoint','python3',pins['server'],'-IB','-c',"import os,secrets;os.umask(0o077);f=open('/secrets/de_slot_wrap','xb');f.write(secrets.token_bytes(32));f.flush();os.fchown(f.fileno(),10001,10001);f.close()")
            main()
        finally:
            cleanup_managed()
            compose('--profile','managed','down','-v','--timeout','20')
            for volume in volumes:
                if docker('volume','ls','-q','--filter','label=de.owner='+tag,'--filter','name=^'+volume+'$')==volume:docker('volume','rm',volume)
