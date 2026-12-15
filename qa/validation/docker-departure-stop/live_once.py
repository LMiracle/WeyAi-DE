"""One isolated Docker Desktop stop using production transport. Never tests native IM or stops an employee."""
from contextlib import closing
from datetime import datetime,timezone
import hashlib,json,re,secrets,sqlite3,sys,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT/'de-server/tenant'))
import docker_departure_stop as stage
from docker_runtime_docker import Desktop,CONTEXT,LABEL
from store import canon,digest

MANIFEST=ROOT/'deploy/docker-employee/pair-candidate.json';LABEL_RUN='qa.weyai.de.exact-stop-stage';FILES=[Path(__file__),ROOT/'de-server/tenant/docker_departure_stop.py',ROOT/'de-server/tenant/docker_runtime_docker.py',ROOT/'de-server/tenant/store.py',MANIFEST];LIM='Real local engine, two inert sleep containers; synthetic seat binding and local fixture grant, not employee/IM or a full departure.'

def ck(ok,code):
    if not ok:raise RuntimeError(code)
def now():return datetime.now(timezone.utc).isoformat(timespec='milliseconds')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def record(p,v):
    import os
    with p.open('x',encoding='utf-8') as fd:json.dump(v,fd,ensure_ascii=False,indent=2);fd.write('\n');fd.flush();os.fsync(fd.fileno())
def run():
    c=json.loads(MANIFEST.read_bytes());image=c['image_id'];ck(c['context']==CONTEXT and c['state']=='smoke_passed' and re.fullmatch('sha256:[a-f0-9]{64}',image),'CANDIDATE');engine=c['engine_id'];inputs={p.relative_to(ROOT).as_posix():sha(p) for p in FILES};finger=digest(canon(dict(scope=LIM,inputs=inputs,engine=engine,image=image,python=sys.version)).encode());folder=HERE/'evidence'/finger;folder.parent.mkdir(exist_ok=True)
    try:folder.mkdir()
    except FileExistsError:
        print(json.dumps({'action':'NO_REPLAY','existing':str(folder.relative_to(ROOT))}));return 3
    nonce=secrets.token_hex(12);rid=secrets.token_hex(16);gid=secrets.token_hex(16);prefix='weyde-qa-stop-'+nonce
    record(folder/'start.json',dict(at=now(),reason='First real process boundary: exact stop and fresh readback with running sibling, not another onboarding test.',command='py -3 -IB -X utf8 qa/validation/docker-departure-stop/live_once.py',inputs=inputs,fingerprint=finger,scope=LIM,engine=engine,image=image,nonce=nonce));stage_name='preflight';res=dict(scope=LIM,engine=engine,image=image,fingerprint=finger,run=nonce,events=[]);d=None;armed=False;cleaned=False;success=False
    def event(op,**kw):
        o=dict(op=op,at=now(),**kw);record(folder/('event-%02d.json'%len(res['events'])),o);res['events'].append(o)
    def ids():
        rows=d.exec('container','ls','-aq','--no-trunc','--filter','label='+LABEL_RUN+'='+nonce).decode('ascii').split();ck(all(re.fullmatch('[a-f0-9]{64}',x) for x in rows),'BAD_ID');return set(rows)
    def facts(cid):
        ck(bool(re.fullmatch('[a-f0-9]{64}',cid)),'SHORT_ID');fmt='['+','.join('{{json '+x+'}}' for x in ('.Id','.Name','.Image',f'(index .Config.Labels "{LABEL_RUN}")',f'(index .Config.Labels "{LABEL}role")','.State.StartedAt','.State.Running','.State.Status','.HostConfig.NetworkMode','.HostConfig.ReadonlyRootfs','.Mounts','.RestartCount'))+']';vals=json.loads(d.exec('container','inspect','--format',fmt,cid));a=dict(zip(('cid','name','image','nonce','role','started','running','status','net','ro','mounts','restarts'),vals,strict=True));ck(a['cid']==cid and a['image']==image and a['nonce']==nonce and a['role'] in ('target','sibling') and a['name']=='/'+prefix+'-'+a['role'] and a['net']=='none' and a['ro'] is True and not a['mounts'] and a['restarts']==0,'NOT_OWNED_EXACT_PROCESS');return a
    try:
        d=Desktop(engine);ck(not ids(),'LABEL_COLLISION');im=json.loads(d.exec('image','inspect','--format','[{{json .Id}},{{json .Os}},{{json .Architecture}},{{json (index .Config "Volumes")}}]',image));ck(im==[image,'linux','amd64',None] or im==[image,'linux','amd64',{}],'IMAGE_DRIFT');armed=True;owned={}
        for role in ('target','sibling'):
            stage_name='create_'+role
            out=d.exec('container','create','--pull=never','--network=none','--read-only','--init','--cap-drop=ALL','--security-opt=no-new-privileges:true','--no-healthcheck','--log-driver=none','--restart=no','--ulimit=core=0:0','--user=65534:65534','--label',LABEL_RUN+'='+nonce,'--label',LABEL+'role='+role,'--name',prefix+'-'+role,'--entrypoint=/usr/bin/sleep',image,'180');cid=out.decode('ascii').strip();ck(facts(cid)['status']=='created','CREATE_READBACK');d.exec('container','start',cid);owned[role]=facts(cid);ck(owned[role]['running'] is True,'START_READBACK');event('started_'+role,id=cid,started_at=owned[role]['started'])
        stage_name='real_stop';target=owned['target'];sib=owned['sibling'];s=dict(deployment=dict(tenant=prefix,workspace='isolated',employee='target',host='local',instance=nonce,revision=1,digest=digest(prefix.encode()),computer='fixture',room='fixture'),container_id=target['cid'],image_id=image,generation=nonce+'0'*8,resources_sha256=digest(canon(target).encode()));pin=digest(canon(s).encode());approval_calls=[]
        def allow(snap,request,grant):
            # Scoped fixture, not the eventual native retirement grant/signature verifier.
            approval_calls.append(1);return (request,grant)==(rid,gid) and digest(canon(snap).encode())==pin
        def observe():
            a=facts(target['cid']);ck(a==target and facts(sib['cid'])==sib,'PRE_STOP_DRIFT');return dict(s,resources_sha256=digest(canon(a).encode()))
        peer=stage.ExactProcess(d,observe);actual=peer.stop;writes=[]
        with tempfile.TemporaryDirectory(dir=HERE,prefix='stop-journal-') as tmp:
            db=Path(tmp)/'stop.sqlite';stage.provision_journal(db)
            def counted(full_id):
                ck(stage.status(db,s,rid,gid)=={'state':'unknown'} and not writes,'MULTIPLE_OR_UNCLAIMED_STOP');writes.append(full_id);event('stop_armed',id=full_id);return actual(full_id)
            peer.stop=counted;saved=stage.stop_once(db,s,rid,gid,allow,peer);ck(saved['state']=='stopped' and writes==[target['cid']],'STOP_UNVERIFIED');event('stop_receipt',**saved);ck(stage.status(db,s,rid,gid)==saved,'READ_ONLY_DISAGREES');after=facts(target['cid']);alive=facts(sib['cid']);ck(after['status']=='exited' and after['running'] is False and after['started']==target['started'] and alive==sib and ids()=={target['cid'],sib['cid']},'POST_STOP_OR_SIBLING_DRIFT');res.update(stop_writes=len(writes),sibling_running=True,sibling_unchanged=True,container_preserved_after_stop=True,authority='synthetic, exact run only',operator_checks=len(approval_calls));event('independent_readback',target=after['status'],sibling=alive['status'])
        ck(not Path(tmp).exists(),'SCRATCH_RETAINED');success=True
    except Exception as exc:
        res['failure']=str(exc) if re.fullmatch('[A-Z_]{1,80}',str(exc)) else type(exc).__name__;res['first_unpassed']=stage_name
    finally:
        errors=[]
        if armed:
            try:
                for cid in ids():
                    a=facts(cid) # before touching anything, exact nonce+role+image+name+full ID; no volumes
                    if a['running']:d.exec('container','stop','--timeout=3',cid,timeout=15);ck(facts(cid)['status']=='exited','TEARDOWN_STOP')
                    d.exec('container','rm',cid);ck(cid not in ids(),'TEARDOWN_RM')
                cleaned=not ids()
            except Exception as exc:errors.append(type(exc).__name__)
        res.update(cleanup_verified=cleaned,cleanup_errors=errors,finished_at=now(),source_unchanged=all(sha(ROOT/k)==v for k,v in inputs.items()));ok=success and cleaned and not errors and res['source_unchanged'];res.update(exit=0 if ok else 2,outcome='PASS' if ok else 'FAIL',receipt_dir=folder.relative_to(ROOT).as_posix());record(folder/'result.json',res);print(json.dumps({k:res.get(k) for k in ('outcome','exit','first_unpassed','failure','cleanup_verified','receipt_dir')}))
    return res['exit']
if __name__=='__main__':raise SystemExit(run())
