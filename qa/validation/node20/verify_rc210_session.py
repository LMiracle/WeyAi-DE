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
            with tempfile.TemporaryFile(dir=RC) as stream,z.open('images/'+role+'.tar') as src:
                for block in iter(lambda:src.read(1<<20),b''):stream.write(block)
                stream.seek(0);sp.run(['docker','load'],stdin=stream,check=True,timeout=300,stdout=sp.DEVNULL)
            assert sp.check_output(['docker','image','inspect','--format','{{.Id}}',pins[role]]).decode().strip()==pins[role]
            print('PASS image load',role,pins[role])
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

def main(observer):
    compose('up','--pull','never','-d','--wait','--wait-timeout','110');check()
    assert call(admin,'/health')['version']=='2.1.0-rc.1';call(member,'/health')
    password=secrets.token_urlsafe(28)
    docker('exec','-i',compose('ps','-q','server'),'python3','-B','/enterprise/login16.py',data=(password+'\n').encode())
    session=call(admin,'/api/login',dict(username='admin',password=password))['session']
    tenant=call(admin,'/api/createTenant',dict(name='RC7 QA'),session)['id']
    def op(operation,**kw):return call(admin,'/api/'+operation,dict(tenantId=tenant,**kw),session)
    dept=op('createDepartment',name='研发部')['id']
    owner=op('createMember',name='Alpha',department=dept)['id']
    assert op('bindWey',id=owner,orgId='7',userId='101')['sync']=='synced'
    register(op)
    secrets_dir=home/'repo-keys'
    def deny(expected):
        try:op('repositoryConnect',revision=0)
        except RuntimeError as e:assert expected in str(e),e
        else:raise AssertionError('wrong tenant')
    deny('REPO_AUTH')
    keyfile=secrets_dir/(tenant+'.token');keyfile.write_text('bob');deny('REPO_ORG');keyfile.write_text('dave');deny('REPO_USER');keyfile.write_text('alice')
    print('PASS missing credential and foreign enterprise denied')
    other=call(admin,'/api/createTenant',dict(name='Other QA'),session)['id']
    def second(operation,**kw):return call(admin,'/api/'+operation,dict(tenantId=other,**kw),session)
    dep2=second('createDepartment',name='Office')['id'];person=second('createMember',name='Beta',department=dep2)['id']
    assert second('bindWey',id=person,orgId='8',userId='102')['sync']=='synced'
    (secrets_dir/(other+'.token')).write_text('bob')
    assert second('repositoryConnect',revision=0)['orgId']=='8'
    assert second('repositoryCatalog',kind='skill')['total']==0
    bound=op('repositoryConnect',revision=0)
    assert (bound['orgId'],bound['userId'])==('7','101')
    keyfile.write_text('dave')
    try:op('repositoryCatalog',kind='skill')
    except RuntimeError as err:assert 'REPO_USER' in str(err),err
    else:raise AssertionError('unmapped user accepted')
    keyfile.write_text('alice');assert op('repositoryStatus')['userId']=='101'
    print('PASS existing user 101 / organization 7, same org unbound user denied before and after binding')
    selection=op('repositoryCatalog',kind='skill')['items'][0]
    assert not op('repositoryDisconnect',revision=1)['enabled']
    try:op('repositoryConnect',revision=0)
    except RuntimeError as err:assert 'STALE' in str(err)
    else:raise AssertionError('stale connect')
    ref={k:selection[k] for k in ('kind','name','version','sha256')}
    try:second('onboard',owner=person,name='Invalid',role='QA',repository=[ref])
    except RuntimeError as err:assert 'REPO_UNAVAILABLE' in str(err),err
    else:raise AssertionError('foreign item accepted')
    assert not second('state')['employees'];print('PASS cross-enterprise onboarding blocked before reservation')
    packet=dict(composite=True,url=admin,tenant=tenant,other=other,owner=owner,password=password,ca=(home/'control/ca').read_text())
    result=json.loads(sp.check_output(['node','qa/validation/node20/repository21.cjs'],cwd=ROOT,input=json.dumps(packet).encode(),timeout=90));employee=result['id']
    def read():return next(e for e in op('state')['employees'] if e['id']==employee)
    print('PASS Chrome selected plugin and skill',employee)
    until(lambda:read()['status']!='pending' or read().get('taskError'),'activation')
    row=read();assert row['status']=='running' and len(row['repository'])==3,(row['status'],row.get('taskError'))
    assert 'document' not in json.dumps(row['repository']) and 'alice' not in json.dumps(row['repository'])
    assert node_id
    container,=docker('ps','-q','--filter','label=de.node='+node_id,'--filter','label=de.employee='+employee).splitlines()
    assert docker('inspect','-f','{{.Image}}',container)==pins['worker']
    assert docker('exec',compose('--profile','managed','ps','-q','node'),'sha256sum','/node').split()[0]==release['node']
    print('PASS signed node activation',container)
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
    def ask(label):
        mid=api(endpoint,dict(clientId=secrets.token_hex(12),body='REPO-PROBE '+label))['id']
        def replies():return [r for r in api(endpoint) if r.get('quotedMessageId')==mid]
        until(replies,'no response');reply,=replies();print('reply',reply['body'][:95]);assert 'REPO-VERIFIED' in reply['body']
        proof="""import sqlite3,sys,json,pathlib
mid,label=sys.argv[1:];root=pathlib.Path('/data/employee')
with sqlite3.connect('file:/data/employee/requests.sqlite?mode=ro',uri=True) as db:
 rows=db.execute('select tool,status from events where origin=? order by step',(mid,)).fetchall()
 print(rows);assert rows==[('skill','called'),('skill','called'),('str_replace_editor','called'),('present','called')]
file=root/'files'/('repo-'+label+'.txt');assert file.read_text().strip()=='REPO-SKILL-LOADED'
print('PASS skill call and editor file readback',label)"""
        print(docker('exec',container,'python3','-IB','-c',proof,mid,label))
    initial=read()['repository']
    assert read()['repositoryTools']=={'office-kit':['tool-str-replace-editor','tool-present']}
    print('PASS composite manifest, duplicate tool, shell and script rejection')
    def execute(cid,code,*args):return docker('exec',cid,'python3','-IB','-c',code,*args)
    def control():
        return json.loads(execute(container,"import json,os;p='/data/control.json';m=json.load(open(p));print(json.dumps([m.get('repoRevision',0),[r['sha256'] for r in m['boot'].get('repository',[])],os.stat(p).st_mtime_ns]))"))
    server=compose('ps','-q','server');node=compose('--profile','managed','ps','-q','node')
    for cid in [server,node]:assert docker('inspect','-f','{{index .Config.Labels "com.docker.compose.project"}}',cid)==tag
    def sql(statement):
        return json.loads(execute(server,"import sqlite3,sys,json;db=sqlite3.connect('/data/org.sqlite');print(json.dumps(db.execute(sys.argv[1]).fetchall()));db.commit()",statement))
    import queue,threading
    messages=queue.Queue()
    def observe():
        for line in observer.stdout:messages.put(line.strip())
        messages.put('closed')
    threading.Thread(target=observe,daemon=True).start()
    print(json.dumps(dict(packet,employee=employee)),file=observer.stdin,flush=True)
    def probe(expected):
        before=control();print(expected,file=observer.stdin,flush=True)
        result=messages.get(timeout=100);assert result.startswith(expected+' '),result
        assert control()==before
        print('PASS Chrome signed read-only probe',result)
    probe('loaded')
    op('pause',id=employee);until(lambda:read()['runtimeStatus']=='paused','pause')
    wanted=[x for x in initial if x['name']!='office-kit'];assert len(wanted)==2
    def apply(rev,items):
        result=op('repositoryApply',id=employee,revision=rev,repository=items);assert result['revision']==rev+1
    assert control()[:2]==[0,[x['sha256'] for x in initial]]
    execute(container,"import os;os.mkdir('/data/control.tmp')")
    try:
        apply(0,wanted);until(lambda:read().get('repoFailure')=='REPO_ROLLED_BACK','rollback not confirmed')
        row=read();assert row['repoRevision']==0 and not row['lifecycleOp'] and row['repository']==initial and row['status']=='paused'
        assert control()[:2]==[0,[x['sha256'] for x in initial]]
        assert sql("SELECT status,error FROM nodetasks20 WHERE op='repoApply'")==[['failed','REPO_ROLLED_BACK']]
        print('PASS control write denied, old manifest reloaded, verified rejection released lifecycle lock')
    finally:execute(container,"import os;os.rmdir('/data/control.tmp')")
    op('resume',id=employee);until(lambda:read()['runtimeStatus']=='running','resume rollback');ask('first');probe('active')
    op('pause',id=employee);until(lambda:read()['runtimeStatus']=='paused','pause again')
    sql("CREATE TRIGGER qa_drop_receipt BEFORE UPDATE OF status ON nodetasks20 WHEN OLD.op='repoApply' AND NEW.status='paused' BEGIN SELECT RAISE(ABORT,'QA_RECEIPT_LOST'); END")
    apply(0,wanted)
    until(lambda:control()[0]==1,'worker did not commit');committed=control();assert committed[1]==[x['sha256'] for x in wanted]
    task,=sql("SELECT id FROM nodetasks20 WHERE op='repoApply' AND status='pending' AND delivered=1")[0]
    def last():
        return json.loads(docker('run','--rm','--pull','never','--network','none','--user','0','-v',tag+'_node-state:/state:ro','--entrypoint','python3',pins['server'],'-IB','-c',"import json;m=json.load(open('/state/identity.json'));print(json.dumps([m['Seq'],m.get('Last',{}).get('taskId'),m.get('Last',{}).get('status')]))"))
    until(lambda:last()[1:]==[task,'paused'],'not durable');seq=last()[0]
    row=read();assert row['repoRevision']==0 and row['lifecycleOp']=='repoApply' and row['repository']==initial
    try:op('resume',id=employee)
    except RuntimeError as err:assert 'NODE_BUSY' in str(err),err
    else:raise AssertionError('unknown state allowed resume')
    docker('restart',node);until(lambda:last()[0]>seq,'node sequence did not advance')
    assert last()[1:]==[task,'paused'] and sql("SELECT id FROM nodetasks20 WHERE op='repoApply' AND status='pending'")==[[task]]
    sql('DROP TRIGGER qa_drop_receipt')
    until(lambda:read()['repoRevision']==1,'receipt replay');assert read()['repository']==wanted and control()==committed
    assert sql("SELECT id FROM nodetasks20 WHERE op='repoApply' AND status='paused'")==[[task]]
    print('PASS receipt storage outage, resume fenced, node restart, same task replayed, no worker rewrite',task)
    apply(1,initial);until(lambda:read()['repoRevision']==2,'restore capabilities')
    assert read()['repository']==initial and not read()['repoFailure'] and len(read()['repoHistory'])==2
    op('resume',id=employee);until(lambda:read()['runtimeStatus']=='running','resume after replay')
    assert any(room['id']==rooms[0] and employee in room['members'] for room in api('conversations'))
    assert docker('exec',container,'python3','-IB','-c',"from pathlib import Path;print(Path('/data/employee/files/repo-first.txt').read_text().strip())").strip()=='REPO-SKILL-LOADED'
    print('PASS original employee, container, DM, workspace, paused change and rollback')
    keyfile.unlink()
    try:op('retry',id=employee)
    except RuntimeError as exc:assert 'REPO_AUTH' in str(exc),exc
    else:raise AssertionError('retry skipped repository authorization')
    print('PASS retry after credential removal refused')
    docker('restart',container);until(lambda:docker('inspect','-f','{{.State.Health.Status}}',container)=='healthy','restart');probe('loaded');ask('again');probe('active')
    assert op('repositoryDisconnect',revision=3)['revision']==4
    assert not op('repositoryStatus')['enabled'] and second('repositoryStatus')['enabled']
    print('PASS restart and second invocation; tenant disconnect isolated')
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
            with sp.Popen(['node','qa/validation/node20/rc210-session.cjs'],cwd=ROOT,stdin=sp.PIPE,stdout=sp.PIPE,text=True,encoding='utf8') as observer:
                assert observer.stdin is not None and observer.stdout is not None
                try:
                    main(observer)
                    observer.stdin.close()
                    assert observer.wait(timeout=30)==0
                finally:
                    observer.stdin.close()
                    if observer.poll() is None:
                        try:observer.wait(timeout=15)
                        except sp.TimeoutExpired:observer.terminate()
        finally:
            if sys.exc_info()[0]:
                print(compose('logs','--tail','8','repository','node','server')[-1200:]);print(compose('logs','--tail','5','model')[-500:])
            cleanup_managed()
            compose('--profile','managed','down','-v','--timeout','20')
            for volume in volumes:
                if docker('volume','ls','-q','--filter','label=de.owner='+tag,'--filter','name=^'+volume+'$')==volume:docker('volume','rm',volume)