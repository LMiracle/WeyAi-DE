"""Two fresh DE-Server processes, one isolated target, one irreversible apply. No external host/IM/model; arguments are internal to this QA harness."""
import hashlib,http.client,json,os,re,secrets,sqlite3,subprocess as sp,sys,threading
from pathlib import Path
H=Path(__file__).resolve().parent;R=H.parents[2];P=R/'de-server/release';E=R/'qa/evidence';sys.path.insert(0,str(P))
from catalog import Inputs,candidate,file_hash
from ledger import Ledger,Principal,key,canon
from control import local_api,Control
from local_seat import LocalSeat,DC,PIPE,docker
BASE=E/'verify13-bundle-20261208T145408Z-2b6a14';APP=E/'verify13-installed-211004c2b9c85815/layer';DB=E/'t05-web-20261208-004831/attempt1/web.sqlite';F=Inputs(BASE/'artifact/candidate.zip',APP/'employee.zip',BASE/'registration/local-test-root.der',APP/'root.der',DB)
IMAGE='sha256:6c55ddbef96911f9f36d1330ffe3f7557c019d49434e738cafabd1a3dd6b4bac';T=dict(tenant='A',employee='A-sales',host='A-test-linux',instance='inst-sales-01',im='fixture-im-sales');PINS=dict(runtime_root='4a93c6b5fd0a7a56ff25e16e18600c0aa1510835539f62e64e0cd985d1b30e7b',employee_root='c86f3831d1059d12fe1f2ac235b9bc11d442e6a22a46dee690fe97b8d659aa7a',runtime_sha256='46667ef70cb0380ed8fa4354629bfc822de5bb2773ea21a40959909bfbe9fa3b',employee_sha256='7b9a9d39a907e8924ddca82deb090b2c297abd2bfa4804e27eb10496572071bf',route='A-sales/chat',cli_version='0.2.3-alpha.3')
TOKENS={'publisher':Principal('A','qa-publisher-A','publisher'),'deployer':Principal('A','qa-deployer-A','deployer'),'viewer':Principal('A','qa-viewer-A','viewer'),'other':Principal('B','qa-publisher-B','publisher')}
def save(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf8')
def reg(cid):return dict(target=T,binding='docker-local:'+cid,**PINS)
def sql(out):
    db=sqlite3.connect((out/'control.sqlite').as_uri()+'?mode=ro',uri=True)
    try:return {'head':db.execute('select digest,approver,phase,facts from heads').fetchone(),'journal':db.execute('select event,actor,digest from journal order by id').fetchall()}
    finally:db.close()
def serve(out,cid,label,drop):
    secrets_map=json.loads(sys.stdin.buffer.readline(8192));principals={v:TOKENS[k] for k,v in secrets_map.items()};l=Ledger(out/'control.sqlite');source=lambda:candidate(F,reg(cid));l.enroll(T,reg(cid)['binding']);l.stage(source());trace=out/'transport.jsonl'
    class Seat(LocalSeat):
        def _exec(self,verb,digest,**kw):
            with trace.open('a',encoding='ascii') as f:f.write(json.dumps({'pid':os.getpid(),'verb':verb,'digest':digest})+'\n');f.flush();os.fsync(f.fileno())
            return super()._exec(verb,digest,**kw)
        def install(self,b,d):
            super().install(b,d)
            if drop:os._exit(23) # after target's atomic rename, before server receives a verifiable readback
    server=local_api(Control(l,source,Seat(cid,IMAGE,label,F)),principals.get);th=threading.Thread(target=server.serve_forever);th.start();print(server.server_port,flush=True)
    try:sys.stdin.buffer.readline(16)
    finally:server.shutdown();server.server_close();th.join()
def independent(cid,body):
    # Fresh processes that do not use the release controller or receiver.
    files=[(k,'/seat/'+n,body[k]) for k,n in [('runtime_sha256','runtime.zip'),('employee_sha256','employee.zip')]]
    for keyname,dirname in [('runtime_files','active'),('employee_files','app')]:
        files += [(keyname+'/'+n,'/seat/current/'+dirname+'/'+n,v) for n,v in body[keyname].items()]
    paths=[x[1] for x in files];raw=docker(['exec',cid,'/usr/bin/sha256sum',*paths]).decode().splitlines();pairs={s.split('  ',1)[1]:s.split('  ',1)[0] for s in raw};assert pairs=={p:v for _,p,v in files};st=docker(['exec',cid,'/usr/bin/stat','-c','%n|%i|%y',*paths]).decode().splitlines();ver=docker(['exec',cid,'/seat/current/active/deepseek-harness-sdk-runtime-linux-x64','--version']).decode().strip();release=json.loads(docker(['exec',cid,'/usr/bin/python3','-I','-B','-c',"import json;print(json.dumps(json.load(open('/seat/current/release.json'))))"]));assert release==body and ver==body['cli_version'];return dict(hashes=pairs,identity_and_mtime=st,cli=ver,release_digest=key(release))
def run():
    assert __debug__ and sys.platform=='win32';assert docker(['context','inspect','desktop-linux','--format','{{.Endpoints.docker.Host}}']).decode().strip()==PIPE;assert json.loads((BASE/'registration/seat.json').read_bytes())==T;assert file_hash(DB)=='d5ad3e64663c032a26111264f9ccbb69fd3ab945339b8ca30276423f97224f44'
    nonce=secrets.token_hex(8);label='de-pilot-'+nonce;out=E/('verify13-server-release-'+nonce);out.mkdir();print(out.relative_to(R),flush=True);result={'status':'FAIL','http':[],'source_sha256':{str(p.relative_to(R)):file_hash(p) for p in [*P.glob('*.py'),H/'run.py',H/'test_gate.py']},'external_model_calls':0,'remote_ssh':False};keys={k:secrets.token_urlsafe(32) for k in TOKENS};cid=None;proc=None
    # The archived DER has issuer-only UNIX permissions. Provision an independently pinned PUBLIC copy;
    # do not chmod the source, change the target UID, or mount any private signing material.
    trusted_public=out/'enrolled-employee-public.der';public=F.employee_key.read_bytes();assert hashlib.sha256(public).hexdigest()==PINS['employee_root'] and len(public)==44;trusted_public.write_bytes(public)
    mounts=[(P/'receiver.py','/trusted/receiver.py'),(R/'de-client/distribution/install.py','/trusted/install.py'),(R/'de-client/distribution/employee_release.py','/trusted/employee_release.py'),(F.runtime_key,'/trusted/runtime.der'),(trusted_public,'/trusted/employee.der'),(BASE/'registration/seat.json','/trusted/registration.json')];env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','APPDATA','LOCALAPPDATA','USERPROFILE','PROGRAMDATA','COMSPEC','TEMP','TMP'}}
    def start(drop):
        nonlocal proc
        proc=sp.Popen([sys.executable,'-I','-B','-X','utf8',str(H/'run.py'),'serve',out.name,cid,label,'drop' if drop else 'normal'],cwd=R,env=env,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE);proc.stdin.write((json.dumps(keys)+'\n').encode());proc.stdin.flush();line=proc.stdout.readline();assert line.strip().isdigit(),('SERVER_START',proc.poll());return int(line)
    def api(who,op,body=None,expected=200):
        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=200);headers={'Content-Type':'application/json'}
        if who in keys:headers['Authorization']='Bearer '+keys[who]
        try:
            conn.request('GET' if op=='review' else 'POST','/v1/employees/A-sales/release'+('' if op=='review' else '/'+op),None if body is None else json.dumps(body),headers);res=conn.getresponse();obj=json.loads(res.read());result['http'].append([who,op,res.status,obj.get('error')]);assert res.status==expected,(who,op,res.status,obj.get('error'));return obj
        finally:conn.close()
    try:
        cmd=['create','--pull=never','--name',label,'--label','de.release.test='+label,'--hostname',T['host'],'--user','65534:65534','--read-only','--network','none','--cap-drop','ALL','--security-opt','no-new-privileges','--memory','1200m','--cpus','2','--pids-limit','64','--tmpfs','/tmp:rw,noexec,nosuid,nodev,mode=1777,size=96m','--tmpfs','/seat:rw,exec,nosuid,nodev,uid=65534,gid=65534,mode=700,size=800m','--tmpfs','/var/lib/mysql:rw,noexec,nosuid,nodev,size=1m']
        for p,dest in mounts:cmd+=['--mount','type=bind,src='+p.resolve().as_posix()+',dst='+dest+',readonly']
        cid=docker(cmd+['--entrypoint','/usr/bin/sleep',IMAGE,'600']).decode().strip();assert re.fullmatch('[a-f0-9]{64}',cid);docker(['start',cid]);info=json.loads(docker(['inspect',cid]))[0];mapped={(x['Destination'],x['RW']) for x in info['Mounts'] if x['Type']=='bind'};assert mapped=={(d,False) for _,d in mounts} and all(x['Type'] in ('bind','tmpfs') for x in info['Mounts']);result['target']={'id':cid,'image':info['Image'],'network':info['HostConfig']['NetworkMode'],'mounts':sorted(mapped),'uid':info['Config']['User'],'read_only':info['HostConfig']['ReadonlyRootfs']};assert not json.loads(docker(['exec',cid,'/usr/bin/python3','-c',"import json,os;print(json.dumps(os.listdir('/seat')))"]));result['before_target_entries']=0
        port=start(True);api('unknown','review',expected=401);api('other','review',expected=404);v=api('publisher','review');body=v['release'];seen=v['digest'];arg={'digest':seen};assert key(body)==seen and v['approved_by'] is None and v['deployment'] is None;save(out/'review.json',v)
        for who,op,payload,status,code in [('other','approve',arg,404,'NOT_FOUND'),('viewer','approve',arg,403,'FORBIDDEN'),('publisher','approve',dict(arg,host='other'),400,'INVALID_BODY'),('publisher','approve',{'digest':'0'*64},409,'STALE'),('deployer','deploy',arg,409,'NOT_APPROVED')]:assert api(who,op,payload,status)['error']==code
        assert not (out/'transport.jsonl').exists();assert [e[0] for e in sql(out)['journal']]==['staged'];v=api('publisher','approve',arg);assert v['approved_by']=='qa-publisher-A' and v['deployment'] is None;api('publisher','approve',arg);api('publisher','deploy',arg,403)
        try:api('deployer','deploy',arg);raise AssertionError('EXPECTED_CONNECTION_LOSS')
        except (http.client.RemoteDisconnected,ConnectionResetError):result['lost_ack']=True
        assert proc.wait(timeout=15)==23;result['server_crash_exit']=proc.returncode;proc.stdin.close();proc.stdout.close();proc.stderr.close();proc=None
        mid=sql(out);assert mid['head'][2:] == ('pending_reconcile',None);save(out/'midpoint.json',mid);before=independent(cid,body);save(out/'target-before-recovery.json',before)
        port=start(False);assert api('deployer','review')['deployment']=='pending_reconcile';v=api('deployer','deploy',arg);assert v['deployment']=='installed_verified' and v['last_receipt']['im_online'] is None;assert api('deployer','deploy',arg)==v;assert api('publisher','review')==v;save(out/'admin-readback.json',v);proc.stdin.close();assert proc.wait(timeout=12)==0;proc.stdout.close();proc.stderr.close();proc=None
        after=independent(cid,body);assert after==before;save(out/'target-after-recovery.json',after);end=sql(out);assert [e[0] for e in end['journal']]==['staged','approved','dispatch_reserved','installed_verified'];assert json.loads(end['head'][3])==v['last_receipt'];trace=[json.loads(s) for s in (out/'transport.jsonl').read_text().splitlines()];assert [x['verb'] for x in trace]==['upload-runtime','upload-employee','apply','inspect','inspect'];assert len({x['pid'] for x in trace})==2;result.update(status='PASS_LOCAL_CONTROL_TO_INSTALL',version=after['cli'],release_digest=seen,journal=[r[0] for r in end['journal']],transport=[r['verb'] for r in trace],im_online=None)
    finally:
        if proc:
            if proc.poll() is None:
                proc.stdin.close()
                try:proc.wait(timeout=10)
                except sp.TimeoutExpired:proc.kill();proc.wait(timeout=10)
            if not proc.stdin.closed:proc.stdin.close()
            proc.stdout.close();proc.stderr.close()
        if cid:
            assert docker(['inspect','--format','{{index .Config.Labels "de.release.test"}}',cid]).decode().strip()==label;docker(['rm','-f','-v',cid]);result['target_removed']=not docker(['ps','-a','--no-trunc','--filter','id='+cid,'--format','{{.ID}}']).strip();assert result['target_removed']
        save(out/'receipt.json',result);print(result['status'],result.get('transport'),flush=True)
if __name__=='__main__':
    if len(sys.argv)==1:run()
    else:
        _,mode,out,cid,label,how=sys.argv;assert mode=='serve' and re.fullmatch('verify13-server-release-[0-9a-f]{16}',out) and how in ('drop','normal');serve(E/out,cid,label,how=='drop')
