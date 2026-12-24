"""Disposable local Compose candidate. No external identity exchange or paid API."""
import sys,base64, hashlib, hmac, json, os, secrets, socket, subprocess as sp, time
import ssl,tempfile
import urllib.request as http
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, urlencode

ROOT=Path(__file__).resolve().parents[3]
import zipfile
RC=ROOT/'dist/rc210'
package=ROOT/'dist/WeyAi-DE-2.1.0-rc.1-B-qa.zip'
if not __debug__:raise SystemExit('enable checks')
assert sp.check_output(['docker','context','show']).strip()==b'desktop-linux'
with package.open('rb') as f:
    assert hashlib.file_digest(f,'sha256').hexdigest()=='f218bbcfd62dd83c0a94d02d5dfd001d62b7df1296ee90678ed510e2c07c5e33'
    with zipfile.ZipFile(f) as z:
        pins=json.loads(z.read('images.json'));release=json.loads(z.read('release.json'))
        assert release['images']==pins and release['version']=='2.1.0-rc.1'
        entries={s[66:]:s[:64] for s in z.read('SHA256SUMS').decode().splitlines()}
        assert len(entries)==25 and set(entries)|{'SHA256SUMS'}==set(z.namelist())
        for name,digest in entries.items():
            with z.open(name) as asset:assert hashlib.file_digest(asset,'sha256').hexdigest()==digest,name
        assert all(hashlib.sha256((ROOT/k).read_bytes()).hexdigest()==v for k,v in release['source'].items())
        print('PASS full archive and source hashes',len(release['source']))
        for role in ('im','member','server','worker'):
            assert sp.check_output(['docker','image','inspect','--format','{{.Id}}',pins[role]]).decode().strip()==pins[role]
            print('PASS B4 cached image pin',role,pins[role])
old=json.loads((ROOT/'deploy/enterprise20/v2.0.0/release.json').read_bytes())
oldnode=ROOT/'dist/rc6/de-node-rollback'
assert hashlib.sha256(oldnode.read_bytes()).hexdigest()==old['nodeSHA256']
for k in ['serverConfig','workerConfig']:
    assert sp.check_output(['docker','image','inspect','--format','{{.Id}}',old[k]]).decode().strip()==old[k]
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
        for name in ('de-node','runtime-edge'):
            (home/name).write_bytes(z.read('bin/'+name))
        (home/'managed.yaml').write_bytes(z.read('managed.yaml'))
        for name in z.namelist():
            if name.startswith('store/'):z.extract(name,home)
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
    policy=dict(network=env['DE_NODE_NETWORK'],imageId=old['workerConfig'],socket='/var/run/docker.sock',slotWrapPath=env['DE_NODE_WRAP_PATH'],env=dict(DE_INTERNAL_TOKEN=secrets.token_hex(32),DE_IM_URL='https://edge:8443',DE_IM_CA_B64=base64.b64encode((Path(env['DE_NODE_HOME'])/'edge/ca').read_bytes()).decode(),DE_MODEL_URL=env['DE_MODEL_URL'],DE_LOCAL_MODELS=env['DE_LOCAL_MODELS']),nanoCPUs=1000000000,memory=1073741824,pidsLimit=256)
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

def main(observer):
    (home/'legacy-node').write_bytes(oldnode.read_bytes())
    (home/'legacy.yaml').write_text('services:\n  server:\n    image: '+old['serverConfig']+'\n    environment:\n      DE_NODE_IMAGE: '+old['workerConfig']+'\n      DE_WORKER_CATALOG: "{}"\n  node:\n    image: '+old['serverConfig']+'\n    volumes: ["./legacy-node:/node:ro"]\n')
    extra.extend(['-f',str(home/'legacy.yaml')])
    compose('up','--pull','never','-d','--wait','--wait-timeout','110')
    assert docker('inspect','-f','{{.Image}}',compose('ps','-q','server'))==old['serverConfig']
    print('PASS v200 control image',old['serverConfig'])
    password=secrets.token_urlsafe(28)
    docker('exec','-i',compose('ps','-q','server'),'python3','-B','/enterprise/login16.py',data=(password+'\n').encode())
    session=call(admin,'/api/login',dict(username='admin',password=password))['session']
    tenant=call(admin,'/api/createTenant',dict(name='RC7 QA'),session)['id']
    def op(operation,**kw):return call(admin,'/api/'+operation,dict(tenantId=tenant,**kw),session)
    dept=op('createDepartment',name='研发部')['id']
    owner=op('createMember',name='Alpha',department=dept)['id']
    assert op('bindWey',id=owner,orgId='7',userId='101')['sync']=='synced'
    register(op)
    assert docker('exec',compose('--profile','managed','ps','-q','node'),'sha256sum','/node').split()[0]==old['nodeSHA256']
    employee=op('onboard',name='Continuity',owner=owner,role='QA',nodeId=node_id,requestId=secrets.token_hex(16),modelName='qwen2.5:1.5b',plugins=[])['id']
    def read():return next(e for e in op('state')['employees'] if e['id']==employee)
    until(lambda:read()['status']!='pending' or read().get('taskError'),'activation')
    assert read()['status']=='running',read().get('taskError')
    def worker():
        cid,=docker('ps','-q','--filter','label=de.node='+node_id,'--filter','label=de.employee='+employee).splitlines();return cid
    def volume(cid):return docker('inspect','-f','{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}',cid)
    container=worker();original=container;previous=volume(container)
    assert previous and docker('inspect','-f','{{.Image}}',container)==old['workerConfig']
    print('PASS old node and worker',node_id,employee,original,previous)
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
    sentinel=secrets.token_hex(16)
    docker('exec',container,'python3','-IB','-c',"import pathlib,sys;pathlib.Path('/data/employee/files/before.txt').write_text(sys.argv[1])",sentinel)
    def continuity():
        assert read()['modelGrant']=='granted' and read()['modelName']=='qwen2.5:1.5b'
        assert docker('exec',container,'python3','-IB','-c',"import pathlib;print(pathlib.Path('/data/employee/files/before.txt').read_text())")==sentinel
        assert any(m['id']==seed for m in api(endpoint)) and sum(m.get('quotedMessageId')==seed for m in api(endpoint))==1
        assert capture()==baseline
    continuity();del extra[-2:]
    compose('up','--pull','never','--no-deps','-d','--wait','server')
    assert call(admin,'/health')['version']=='2.1.0-rc.1'
    session=call(admin,'/api/login',dict(username='admin',password=password))['session']
    compose('--profile','managed','up','--pull','never','--no-deps','-d','node');check()
    assert docker('exec',compose('--profile','managed','ps','-q','node'),'sha256sum','/node').split()[0]==release['node']
    until(lambda:read()['runtimeStatus']=='running','node resume');continuity()
    assert worker()==original and read()['workerImage']==old['workerConfig']
    print('PASS upgraded control and node, original employee still serving')
    request=secrets.token_hex(16);op('autoUpgrade',id=employee,version=release['version'],requestId=request)
    last=''
    for _ in range(300):
        job=read()['rollout'];assert job['request']==request
        if job['stage']!=last:print('rollout',job['stage'],job.get('error'));last=job['stage']
        if last in ('done','failed','rolledBack'):break
        time.sleep(1)
    assert last=='done',job
    container=worker();assert container!=original and volume(container)!=previous and docker('inspect','-f','{{.Image}}',container)==pins['worker']
    assert docker('inspect','-f','{{.State.Status}}',original)=='exited'
    continuity();print('PASS signed upgrade, original DM, workspace, MemOS trace and grant',request,container)
    keyfile=home/'repo-keys'/(tenant+'.token');keyfile.write_text('alice');assert op('repositoryConnect',revision=0)['userId']=='101'
    refs=[]
    for kind,name in [('plugin','office-kit'),('skill','weekly-report'),('skill','daily-review')]:
        item,=[x for x in op('repositoryCatalog',kind=kind,q=name)['items'] if x['name']==name]
        refs.append({k:item[k] for k in ('kind','name','version','sha256')})
    op('pause',id=employee);until(lambda:read()['runtimeStatus']=='paused','pause')
    op('repositoryApply',id=employee,revision=0,repository=refs);until(lambda:read()['repoRevision']==1,'install')
    assert read()['repository']==refs
    op('resume',id=employee);until(lambda:read()['runtimeStatus']=='running','resume');continuity()
    mid=ask(api,endpoint,'REPO-PROBE first','REPO-VERIFIED');label='first'
    if mid:
        proof="""import sqlite3,sys,json,pathlib
mid,label=sys.argv[1:];root=pathlib.Path('/data/employee')
with sqlite3.connect('file:/data/employee/requests.sqlite?mode=ro',uri=True) as db:
 rows=db.execute('select tool,status from events where origin=? order by step',(mid,)).fetchall()
 print(rows);assert rows==[('skill','called'),('skill','called'),('str_replace_editor','called'),('present','called')]
file=root/'files'/('repo-'+label+'.txt');assert file.read_text().strip()=='REPO-SKILL-LOADED'
print('PASS skill call and editor file readback',label)"""
        print(docker('exec',container,'python3','-IB','-c',proof,mid,label))
if __name__=='__main__':
    assert docker('context','show')=='desktop-linux' and not docker('volume','ls','-q','--filter','name=^'+wrap+'$')
    assert not docker('ps','-aq','--filter','label=com.docker.compose.project='+tag)
    with tempfile.TemporaryDirectory(dir=RC,prefix='managed-') as tmp:
        home=Path(tmp);prepare(home)
        with zipfile.ZipFile(package) as z:
            (home/'compose.yaml').write_bytes(z.read('compose.yaml'))
        fixture=Path(__file__).with_name('rc1-fixture.yaml').read_text()
        env['QA_WORKER']=pins['worker'];(home/'repo-keys').mkdir();cert=home/'repo-cert';cert.mkdir()
        sp.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=kb.weytoken.com','-addext','subjectAltName=DNS:kb.weytoken.com','-keyout',cert/'key','-out',cert/'ca'],check=True,stderr=sp.DEVNULL)
        overlay=Path(__file__).with_name('repository21.yaml').read_text()
        overlay='\n'.join(l for l in overlay.splitlines() if 'DE_REPOSITORY_WORKER_IMAGE' not in l and '/run/de-repository' not in l)
        fixture=fixture.replace('  model:',overlay+'\n  model:')
        (home/'exchange.py').write_text((ROOT/'qa/validation/im-client/isolated-exchange.py').read_text().replace("'PeopleQA'","'7'").replace('user_id=tenant if',"user_id='101' if"))
        fixture=fixture.replace('../../../qa/validation/im-client/isolated-exchange.py','./exchange.py')
        (home/'composite.yaml').write_text('services:\n  repository:\n    environment: {COMPOSITE_QA: "1"}\n    volumes: ["../../../qa/validation/node20/repository21.mjs:/repo/fixture21.mjs:ro"]\n')
        extra+=['-f',str(home/'composite.yaml')]
        (home/'fixture.yaml').write_text(fixture.replace('sha256:8648a6eab10b0342e21e8381b9e134d80b96e8d0e4189aea65c82ced6765eef4',pins['server']))
        print('QA project',tag)
        volumes=[wrap,env['DE_NODE_WRAP_VOLUME']]
        try:
            for volume in volumes:
                assert not docker('volume','ls','-q','--filter','name=^'+volume+'$')
                assert docker('volume','create','--label','de.owner='+tag,volume)==volume
                docker('run','--rm','--pull','never','--network','none','--user','0','-v',volume+':/secrets','--entrypoint','python3',pins['server'],'-IB','-c',"import os,secrets;os.umask(0o077);f=open('/secrets/de_slot_wrap','xb');f.write(secrets.token_bytes(32));f.flush();os.fchown(f.fileno(),10001,10001);f.close()")
            main(None)
        finally:
            if sys.exc_info()[0]:
                print(compose('logs','--tail','8','repository','node','server')[-1200:]);print(compose('logs','--tail','5','model')[-500:])
            cleanup_managed()
            compose('--profile','managed','down','-v','--timeout','20')
            for volume in volumes:
                if docker('volume','ls','-q','--filter','label=de.owner='+tag,'--filter','name=^'+volume+'$')==volume:docker('volume','rm',volume)