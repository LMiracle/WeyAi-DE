"""Isolated N2 Docker Desktop rehearsal; never use a customer network or credentials."""
import base64,os,sys,secrets,time,json,ssl,subprocess as sp,urllib.request as http,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
PINS={'server': 'sha256:889da1b30b7efb9c6dbb7362f9812e1cfb88911c34b05f0c3b27e68b72f43e1c', 'worker': 'sha256:d3d01196e9120a9b7a0be5625b6d444506178cbea31e8ba1bb0136509fe9cf02', 'im': 'sha256:1d518b770d77a437851c7d04a4f4cb70f6442875c310e4a3d794468bac394b46', 'de-node-claim23': '344fc057042b7412c4bafdee433651cf08ae2a8732fb0c9eec72957f61109269', 'runtime-edge': '3bd73dc6f91a861218e16106eb9048d7f3920090070695afeb348c57e27f99fa'}
recover='--migration-recovery' in sys.argv
resume23='--migration-resume' in sys.argv
reject='--migration-reject' in sys.argv
claimed=reject or '--migration-claimed' in sys.argv
abort23=claimed or '--migration-abort' in sys.argv
cutover=abort23 or resume23 or recover or '--migration-cutover' in sys.argv
copy23=cutover or '--migration-copy' in sys.argv
freeze=copy23 or '--migration-freeze' in sys.argv
migration=freeze or '--migration-pause' in sys.argv
server='weyai-de16-server:govern24' if '--grant' in sys.argv else 'weyai-de16-server:claim23' if cutover else 'weyai-de16-server:copy23' if copy23 else 'weyai-de16-server:freeze23' if freeze else 'weyai-de16-server:pause23' if migration else 'weyai-de16-server:nodegrant20'
tag='denodeqa-'+secrets.token_hex(8)
env=dict(os.environ,DE_INTERNAL_TOKEN=secrets.token_hex(32),DE_BOOTSTRAP_TOKEN=secrets.token_hex(32),DE_IM_SIGNING_KEY='')
password=secrets.token_urlsafe(22)

def docker(*args,stdin=None):
    p=sp.run(['docker',*args],cwd=ROOT,env=env,input=stdin,capture_output=True,timeout=210)
    if p.returncode:raise RuntimeError('docker '+args[0]+' failed: '+p.stderr.decode(errors='replace')[-180:])
    return p.stdout.decode().strip()

def launch(role,*args):
    networks=['--network',tag+'-im' if role=='im' else tag,'--network-alias',role] if role!='server' else ['--network',tag+'-admin']
    cid=docker('run','--pull','never','-d',*networks,'--label','qa.scope='+tag,*args)
    if role=='server':docker('network','connect','--alias','server',tag,cid)
    if role in ('server','edge'):docker('network','connect','--alias',role,tag+'-im',cid)
    return cid

def healthy(cid):
    for _ in range(65):
        status=docker('inspect','-f','{{.State.Health.Status}}',cid)
        if status=='healthy':return
        if status=='unhealthy':break
        time.sleep(1)
    raise RuntimeError('container not healthy')

def main(home):
    global node_id,dest_id,server
    im_image='weyai-de16-im:transfer23' if cutover else 'weyai-de16-im:large20'
    if cutover:
        import hashlib
        for name in ('de-node-claim23','runtime-edge'):
            assert hashlib.sha256((ROOT/'dist/node20'/name).read_bytes()).hexdigest()==PINS[name], name
        server=PINS['server'];im_image=PINS['im']
        for image in (server,im_image,PINS['worker']):assert docker('image','inspect','-f','{{.Id}}',image)==image
        print('PINNED',json.dumps(PINS,sort_keys=True),flush=True)
    worker=docker('image','inspect','-f','{{.Id}}',PINS['worker'] if cutover else 'weyai-de16-worker:edge20')
    assert (worker=='sha256:d3d01196e9120a9b7a0be5625b6d444506178cbea31e8ba1bb0136509fe9cf02' if cutover else worker.startswith('sha256:efc167992c94'))
    sp.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=server','-addext','subjectAltName=IP:127.0.0.1,DNS:server','-keyout',home/'key','-out',home/'ca'],capture_output=True,check=True)
    (home/'task-key').write_bytes(secrets.token_bytes(32))
    external='--grant' in sys.argv
    assert not(external and '--ui' in sys.argv)
    (home/'server-wrap').write_bytes(secrets.token_bytes(32))
    private=home.parent/(home.name+'-private');private.mkdir(mode=0o700)
    (private/'wrap').write_bytes(secrets.token_bytes(32))
    if cutover:env['DE_TRANSFER_KEY']=secrets.token_hex(32)
    transfer_env=['-e','DE_TRANSFER_KEY'] if cutover else []
    im=launch('im',*transfer_env,'--tmpfs','/state:rw,size=512m','--tmpfs','/run:rw','-e','DE_INTERNAL_TOKEN',im_image)
    launch('host.docker.internal','--entrypoint','python3','-v',str(Path(__file__).with_name('model_fixture.py').resolve())+':/fixture.py:ro',server,'-B','/fixture.py')
    healthy(im)
    sp.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=edge','-addext','subjectAltName=DNS:edge','-keyout',private/'edge.key','-out',private/'edge.crt'],capture_output=True,check=True)
    edge=launch('edge','--entrypoint','/runtime-edge','-v',str(ROOT/'dist/node20/runtime-edge')+':/runtime-edge:ro','-v',str(private/'edge.key')+':/key:ro','-v',str(private/'edge.crt')+':/cert:ro',server,'-listen',':8443','-cert','/cert','-key','/key')
    start=['--entrypoint','python3','-v',str(ROOT/'qa/validation/node20/crash23.py')+':/crash23.py:ro'] if recover else []
    if resume23:start=['--entrypoint','python3','-v',str(ROOT/'qa/validation/node20/drop23.py')+':/crash23.py:ro']
    if claimed:start=['--entrypoint','python3','-v',str(ROOT/'qa/validation/node20/claim23.py')+':/crash23.py:ro']
    cid=launch('server',*start,*transfer_env,'-e','DE_MIGRATION_MODE='+('isolated-cutover-test' if cutover else 'isolated-copy-test' if copy23 else 'isolated-freeze-test' if freeze else 'isolated-pause-test' if migration else 'disabled'),'-v',str(home/'server-wrap')+':/run/secrets/de_slot_wrap:ro','-e','DE_NODE_PUBLIC_KEYS=/qa','-e','DE_WEYTOKEN_URL=https://fixture.invalid/v1','-p','127.0.0.1::8080','-v',str(home)+':/qa:ro','-v','/data','-e','DE_INTERNAL_TOKEN','-e','DE_BOOTSTRAP_TOKEN','-e','DE_IM_URL=http://im:8080','-e','DE_DSH16=1','-e','DE_SERVER_TLS_CERT=/qa/ca','-e','DE_SERVER_TLS_KEY=/qa/key','-e','DE_SERVER_CA=/qa/ca','-e','DE_NODE_TASK_KEY_FILE=/qa/task-key','-e','DE_NODE_IMAGE='+worker,server,*(['-B','/crash23.py'] if recover or resume23 or claimed else []))
    healthy(cid);docker('exec','-i',cid,'python3','-B','login16.py',stdin=(password+'\n').encode())
    url='https://'+docker('port',cid,'8080/tcp')
    opener=http.build_opener(http.ProxyHandler({}),http.HTTPSHandler(context=ssl.create_default_context(cafile=str(home/'ca'))))
    session=''
    def api(op,**data):
        req=http.Request(url+'/api/'+op,json.dumps(data).encode(),{'Content-Type':'application/json','Authorization':'Bearer '+session})
        try:
            with opener.open(req,timeout=25) as r:return json.load(r)
        except http.HTTPError as e:raise RuntimeError((op,e.code,json.load(e).get('error'))) from None
    session=api('login',username='admin',password=password)['session']
    tenant=api('createTenant',name='节点隔离验收')['id']
    def scoped(op,**kw):return api(op,tenantId=tenant,**kw)
    dep=scoped('createDepartment',name='测试')['id'];member=scoped('createMember',name='测试负责人',department=dep)
    inv=scoped('nodeInvite',name='Docker Linux');node_id=inv['nodeId']
    # Docker Desktop exposes a daemon-side path different from the Windows path.
    source=docker('inspect','-f','{{range .Mounts}}{{if eq .Destination "/qa"}}{{.Source}}{{end}}{{end}}',cid)
    if Path(source)==home:source='/run/desktop/mnt/host/d/'+home.as_posix()[3:]
    assert source.startswith('/run/desktop/mnt/host/d/') and source.endswith(home.name),source
    wrap=source+'-private/wrap'
    if external:
        public=docker('run','--rm','-i','--network','none','--entrypoint','node','-v',str(private/'wrap')+':/run/secrets/de_slot_wrap:ro',server,'/enterprise/grant16.mjs','public',stdin=b'{}')
        assert len(public)==64
        (home/(node_id+'.pub')).write_text(public)
    # Only the trusted QA node has access to the local Docker API. Worker receives no socket.
    agent=launch('node','--user','0','--entrypoint','python3','--cap-drop','ALL','--security-opt','no-new-privileges','-v','/var/run/docker.sock:/var/run/docker.sock','-v',str(private/'wrap')+':'+wrap+':ro','-v',str(home/'ca')+':/ca:ro','-v',str(ROOT/'dist/node20'/('de-node-claim23' if cutover else 'de-node-copy23' if copy23 else 'de-node-freeze23' if freeze else 'de-node-n2'))+':/node:ro',server,'-B','-c','import time;time.sleep(600)')
    config=dict(network=tag,imageId=worker,socket='/var/run/docker.sock',slotWrapPath=wrap,env={'DE_INTERNAL_TOKEN':secrets.token_hex(32),'DE_IM_URL':'https://edge:8443','DE_IM_CA_B64':base64.b64encode((private/'edge.crt').read_bytes()).decode(),'DE_MODEL_URL':'http://host.docker.internal:11434','DE_LOCAL_MODELS':'qwen2.5:1.5b'},nanoCPUs=1000000000,memory=1073741824,pidsLimit=256)
    docker('exec',agent,'python3','-B','-c',"""import ssl,urllib.request as u,urllib.error,socket
try: socket.gethostbyname('im');raise AssertionError('IM should not be reachable directly')
except socket.gaierror:pass
try:u.urlopen('https://edge:8443/runtime/cli',context=ssl.create_default_context(cafile='/ca'),timeout=4);raise AssertionError('untrusted certificate')
except u.URLError as e:assert isinstance(e.reason,ssl.SSLCertVerificationError),e.reason
""")
    print('PASS separate networks, wrong CA denied',flush=True)
    packet=dict(invite={k:inv[k] for k in ('tenantId','nodeId','token')},policy=config)
    docker('exec','-i',agent,'python3','-B','-c',"import os,json,sys;os.umask(0o077);os.mkdir('/state');[json.dump(v,open('/state/'+k,'x')) for k,v in json.load(sys.stdin).items()]",stdin=json.dumps(packet).encode())
    def cycle():docker('exec',agent,'/node','-server','https://server:8080','-state','/state','-ca','/ca','-enroll','/state/invite','-policy','/state/policy','-once')
    cycle();row=scoped('nodeList')['nodes'][0];assert row['status']=='online';print('registered',row['report']['dockerStatus'],flush=True)
    args=dict(owner=member['id'],name='动态员工',role='测试',nodeId=node_id,requestId=secrets.token_hex(16),modelName='qwen2.5:1.5b')
    if external:args.update(modelName='openai/gpt-6.2-sol',apiKey=secrets.token_hex(32),dshWorkspace=True)
    def browser(check):
        inp=dict(url=url,ca=(home/'ca').read_text(),tenant=tenant,password=password,args=args,check=check)
        return json.loads(sp.check_output(['node','qa/validation/node20/onboard-ui.cjs'],cwd=ROOT,input=json.dumps(inp).encode(),timeout=50))
    if '--ui' in sys.argv:
        sent=browser(False);result=sent['result'];repeat=api('onboard',**sent['body'])
    else:result=scoped('onboard',**args);repeat=scoped('onboard',**args)
    key=result['id'];assert result['status']=='pending' and repeat['id']==key
    def state(want):
        cycle();rows=scoped('state')['employees'];assert len(rows)==1
        item=rows[0];print('worker',item['status'],item.get('taskStage'),item.get('taskError'),flush=True)
        assert item['status']==want and item['taskStage']==want
    state('running')
    if '--ui' in sys.argv:assert browser(True)['ok'];print('PASS real admin UI onset and receipt readback')
    ids=docker('ps','-q','--filter','label=de.node='+node_id).splitlines();assert len(ids)==1
    assert set(json.loads(docker('inspect','-f','{{json .NetworkSettings.Networks}}',ids[0])))=={tag}
    docker('exec',ids[0],'python3','-B','-c',"""import ssl,urllib.request as u,os,base64
ctx=ssl.create_default_context(cadata=base64.b64decode(os.environ['DE_IM_CA_B64']).decode())
for endpoint,code in [('enroll',404),('sync',404),('api/auth/me',404),('runtime/cli',401)]:
 try:u.urlopen('https://edge:8443/'+endpoint,data=b'{}',context=ctx,timeout=4);raise AssertionError(endpoint)
 except u.HTTPError as ex:assert ex.code==code,(endpoint,ex.code)
""")
    print('PASS worker TLS, management routes hidden, anonymous CLI denied',flush=True)
    # Only the disposable member's locally issued session enters this IM container.
    def chat(op,**kw):
        script="""const b=JSON.parse(require('fs').readFileSync(0,'utf8'));fetch('http://127.0.0.1:8080/member/'+b.op,{method:'POST',body:JSON.stringify(b.data),headers:{authorization:'Bearer '+b.key,'content-type':'application/json'}}).then(async r=>{if(!r.ok)throw Error('IM '+r.status);console.log(JSON.stringify(await r.json()))})"""
        return json.loads(docker('exec','-i',im,'node','-e',script,stdin=json.dumps(dict(op=op,key=member['token'],data=dict(employee=key,**kw))).encode()))
    if external:
        marker=docker('exec',ids[0],'python3','-B','-c',"import json,hashlib; b=json.load(open('/data/control.json'))['boot'];assert b['weyToken'] and b['dshWorkspace'] and len(b['sealedGrant']['ephemeral'])==64;print(hashlib.sha256(open('/run/secrets/de_slot_wrap','rb').read()).hexdigest())")
        assert marker==__import__('hashlib').sha256((private/'wrap').read_bytes()).hexdigest()
        assert args['apiKey'] not in json.dumps(scoped('state'))
        for already_paused in (False,True):
            if already_paused:scoped('pause',id=key);state('paused')
            revoke=scoped('revokeModel',id=key);assert revoke['modelGrant']=='pending'
            assert scoped('revokeModel',id=key)['taskId']==revoke['taskId']
            assert scoped('state')['employees'][0]['modelGrant']=='pending'
            state('paused');assert scoped('state')['employees'][0]['modelGrant']=='revoked'
            try:scoped('resume',id=key)
            except RuntimeError as ex:assert 'FORBIDDEN' in str(ex)
            else:raise AssertionError('revoked employee resumed')
            assert scoped('grantModel',id=key)['status']=='paused'
            assert scoped('state')['employees'][0]['status']=='paused'
            scoped('resume',id=key);state('running')
        assert args['apiKey'] not in json.dumps(scoped('state'))
        print('PASS signed revocation from running and paused, duplicate, resume refused, grant stays paused')
        print('PASS node-specific sealed employee key, activation, pause and resume; no external model traffic');return
    mid=chat('send',text='NODE-PROBE')['id']
    for _ in range(45):
        replies=[m for m in chat('history')['rows'] if m['quote']==mid]
        if replies:break
        time.sleep(1)
    assert len(replies)==1 and replies[0]['author']==key and 'NODE-VERIFIED' in replies[0]['body'],(len(replies),[(r['author']==key,r['body'][:90]) for r in replies])
    print('PASS real IM quoted reply using isolated model fixture',flush=True)
    scoped('pause',id=key);state('paused');scoped('resume',id=key);state('running')
    assert docker('ps','-q','--filter','label=de.node='+node_id).splitlines()==ids
    print('PASS dynamic assignment, duplicate, pause, resume and container identity')
    if migration:
        assert not external
        target=scoped('nodeInvite',name='QA destination')
        dest_id=target['nodeId']
        dest=launch('dest','--user','0','--entrypoint','python3','--cap-drop','ALL','--security-opt','no-new-privileges','-v','/var/run/docker.sock:/var/run/docker.sock','-v',str(private/'wrap')+':'+wrap+':ro','-v',str(home/'ca')+':/ca:ro','-v',str(ROOT/'dist/node20'/('de-node-claim23' if cutover else 'de-node-copy23' if copy23 else 'de-node-freeze23' if freeze else 'de-node-n2'))+':/node:ro',server,'-B','-c','import time;time.sleep(600)') if copy23 else agent
        assert isinstance(config['env'],dict)
        packet=dict(invite={k:target[k] for k in ('tenantId','nodeId','token')},policy=dict(config,env=dict(config['env'],DE_INTERNAL_TOKEN=secrets.token_hex(32))))
        docker('exec','-i',dest,'python3','-IB','-c',"import os,json,sys;os.umask(0o077);os.mkdir('/destination');[json.dump(v,open('/destination/'+k,'x')) for k,v in json.load(sys.stdin).items()]",stdin=json.dumps(packet).encode())
        docker('exec',dest,'/node','-server','https://server:8080','-state','/destination','-ca','/ca','-enroll','/destination/invite','-once')
        request=dict(id=key,targetNode=target['nodeId'],requestId=secrets.token_hex(16))
        if resume23:docker('exec',ids[0],'python3','-IB','-c',"import os;open('/data/qa-transfer','xb').write(os.urandom(280000))")
        move=scoped('nodeMigrate' ,**request);assert move['stage']=='pausing'
        assert scoped('nodeMigrate',**request)==move
        try:scoped('resume',id=key)
        except RuntimeError as ex:assert 'NODE_BUSY' in str(ex)
        else:raise AssertionError('concurrent resume admitted')
        state('paused');item=scoped('state')['employees'][0]
        assert item['nodeId']==node_id and item['migration']==dict(migrationId=move['migrationId'],sourceNode=node_id,targetNode=target['nodeId'],stage='stopping' if freeze else 'paused',errorCode='')
        assert scoped('nodeMigrate',**request)['stage']==item['migration']['stage']
        if freeze:
            cycle()
            finished=scoped('state')['employees'][0]
            assert finished['nodeId']==node_id and finished['migration']==dict(item['migration'],stage='copying' if copy23 else 'stopped'),finished['migration']
            assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',ids[0])=='exited no'
            assert scoped('nodeMigrate',**request)['stage']==finished['migration']['stage']
            if copy23:
                if cutover:backlog=chat('send',text='NODE-PROBE during')['id']
                assert dest!=agent
                def interrupt(fn,node,side):
                    try:fn()
                    except RuntimeError:pass
                    else:raise AssertionError('expected lost response')
                    def indices():return json.loads(docker('exec',cid,'python3','-IB','-c',f"import json;print(json.dumps(list(map(int,open('/data/{side}')))))"))
                    assert indices()==[0,1,2],indices()
                    warning=scoped('state')['employees'][0]['migration']
                    assert warning.get('stalled') and warning['stage']=='copying' and warning['errorCode']==('UPLOAD_TIMEOUT' if side=='up' else 'DOWNLOAD_TIMEOUT'),warning
                    print('PASS simulated idle clock',warning['errorCode'])
                    docker('restart','-t','1',node)
                    fn();parts=indices();assert parts[:4]==[0,1,2,2] and parts[3:]==list(range(2,len(parts)-1)),parts
                    print('PASS lost response and agent restart',side,parts,flush=True)
                if resume23:interrupt(cycle,agent,'up')
                else:cycle()
                assert scoped('state')['employees'][0]['migration']==finished['migration']
                def target_cycle():docker('exec',dest,'/node','-server','https://server:8080','-state','/destination','-ca','/ca','-policy','/destination/policy','-once')
                if abort23:
                    cancel=dict(id=key,migrationId=move['migrationId'])
                    if claimed:
                        try:target_cycle()
                        except RuntimeError:pass
                        else:raise AssertionError('expected lost import receipt')
                        target_id=docker('ps','-aq','--filter','label=de.node='+dest_id)
                        assert target_id and docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',target_id)=='created no'
                    result=scoped('nodeAbortMigration',**cancel);assert result['stage']==('isolating' if claimed else 'restoring')
                    assert scoped('nodeAbortMigration',**cancel)==result
                    if claimed:
                        cycle();assert docker('inspect','-f','{{.State.Status}}',ids[0])=='exited'
                        assert scoped('state')['employees'][0]['migration']['stage']=='isolating'
                        if reject:
                            # QA only: expected CPU does not match the existing unstarted destination.
                            docker('exec',dest,'python3','-IB','-c',"import json;p='/destination/policy';a=json.load(open(p));a['nanoCPUs']=500000000;json.dump(a,open(p,'w'))")
                            target_cycle();failed=scoped('state')['employees'][0]
                            assert failed['migration']['stage']=='unknown' and failed['migration']['errorCode']=='ISOLATION_FAILED',failed['migration']
                            try:scoped('nodeAbortMigration',**cancel)
                            except RuntimeError as ex:assert 'TOO_LATE' in str(ex)
                            else:raise AssertionError('unsafe retry accepted')
                            cycle();assert docker('inspect','-f','{{.State.Status}}',ids[0])=='exited'
                            assert docker('inspect','-f','{{.State.Status}}',target_id)=='created'
                            print('PASS isolation mismatch rejected, retry blocked, source exited and target never started');return
                        target_cycle();assert scoped('state')['employees'][0]['migration']['stage']=='restoring'
                        print('PASS no source start before signed destination fence')
                    else:
                        target_cycle();assert not docker('ps','-aq','--filter','label=de.node='+dest_id)
                    assert scoped('state')['employees'][0]['status']=='paused'
                    cycle();restored=scoped('state')['employees'][0]
                    assert restored['status']=='running' and restored['nodeId']==node_id and restored['migration']['stage']=='cancelled',restored['migration']
                    assert scoped('nodeAbortMigration',**cancel)['stage']=='cancelled'
                    assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',ids[0])=='running unless-stopped'
                    after=chat('send',text='NODE-PROBE after abort')['id']
                    for _ in range(50):
                        rows=chat('history')['rows'];counts=[sum(r['quote']==msg and r['author']==key and 'NODE-VERIFIED' in r['body'] for r in rows) for msg in (mid,backlog,after)]
                        if counts==[1,1,1]:break
                        time.sleep(1)
                    assert counts==[1,1,1],counts
                    scoped('pause',id=key);state('paused');scoped('resume',id=key);state('running')
                    if claimed:assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',target_id)=='created no'
                    print('PASS abort, idempotent, source running unless-stopped, destination inactive, 3 unique replies')
                    return
                def crash_cycle(code):
                    nonlocal url,session
                    try:target_cycle()
                    except RuntimeError:pass
                    for _ in range(20):
                        if docker('inspect','-f','{{.State.Status}}',cid)=='exited':break
                        time.sleep(.5)
                    assert docker('inspect','-f','{{.State.ExitCode}}',cid)==str(code),code
                    assert docker('inspect','-f','{{.State.Status}}',ids[0])=='exited'
                    docker('start',cid);healthy(cid)
                    url='https://'+docker('port',cid,'8080/tcp');session=''
                    session=api('login',username='admin',password=password)['session']
                    print('PASS DE-Server restart after crash',code,flush=True)
                if resume23:interrupt(target_cycle,dest,'down')
                elif recover:crash_cycle(81)
                else:target_cycle()
                verified=scoped('state')['employees'][0]
                assert verified['nodeId']==node_id and verified['migration']==dict(item['migration'],stage='activating' if cutover else 'verified'),verified['migration']
                new=docker('ps','-aq','--filter','label=de.node='+dest_id).splitlines();assert len(new)==1
                assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',new[0])=='created no'
                assert docker('inspect','-f','{{.State.Status}}',ids[0])=='exited'
                if cutover:
                    if recover:
                        crash_cycle(82)
                        pending=scoped('state')['employees'][0]
                        assert pending['nodeId']==node_id and pending['migration']['stage']=='activating'
                        assert docker('inspect','-f','{{.State.Status}}',new[0])=='running'
                        started=docker('inspect','-f','{{.State.StartedAt}}',new[0])
                        crash_cycle(83)
                        assert docker('inspect','-f','{{.State.StartedAt}}',new[0])==started
                    else:target_cycle()
                    done=scoped('state')['employees'][0]
                    assert done['migration']['stage']=='complete' and done['status']=='running' and done['nodeId']==dest_id,done['migration']
                    assert scoped('nodeMigrate',**request)['stage']=='complete'
                    after=chat('send',text='NODE-PROBE after')['id']
                    for _ in range(55):
                        rows=chat('history')['rows']
                        counts=[sum(r['quote']==msg and r['author']==key and 'NODE-VERIFIED' in r['body'] for r in rows) for msg in (mid,backlog,after)]
                        if counts==[1,1,1]:break
                        time.sleep(1)
                    assert counts==[1,1,1],counts
                    for op,status in [('pause','paused'),('resume','running')]:
                        scoped(op,id=key);target_cycle();row=scoped('state')['employees'][0]
                        assert row['status']==status and row['nodeId']==dest_id
                    assert docker('inspect','-f','{{.State.Status}}',ids[0])=='exited'
                    assert docker('inspect','-f','{{.State.Status}}',new[0])=='running'
                    rows=chat('history')['rows']
                    assert all(sum(r['quote']==msg and r['author']==key for r in rows)==1 for msg in (mid,backlog,after))
                    print('PASS signed cutover, destination owns pause/resume, 3 unique quoted replies, source remains stopped')
                    return
                print('PASS separate source and target agents, encrypted relay, target verified and fenced, owner unchanged')
            print('PASS signed freeze, source exited, restart disabled, original placement retained')
        print('PASS signed source pause, two identities, request replay, concurrent resume blocked, no premature cutover')

if __name__=='__main__':
    assert docker('context','show')=='desktop-linux'
    node_id=dest_id=None
    with tempfile.TemporaryDirectory(dir=ROOT/'.de16',prefix=tag) as tmp:
        docker('network','create','--internal',tag)
        try:
            docker('network','create','--internal',tag+'-im')
            docker('network','create',tag+'-admin')
            main(Path(tmp))
        finally:
            for cid in docker('ps','-aq','--filter','label=qa.scope='+tag).splitlines():docker('rm','-fv',cid)
            for node_id in filter(None,(node_id,dest_id)):
                for cid in docker('ps','-aq','--filter','label=de.node='+node_id).splitlines():docker('rm','-fv',cid)
                for vol in docker('volume','ls','-q','--filter','label=de.node='+node_id).splitlines():docker('volume','rm',vol)
            docker('network','rm',tag)
            docker('network','rm',tag+'-admin')
            docker('network','rm',tag+'-im')
            private=Path(tmp+'-private')
            if private.exists():
                for item in ('wrap','edge.key','edge.crt'):(private/item).unlink(missing_ok=True)
                private.rmdir()
