"""Real loopback sshd, two real HTTP controller processes, frozen archives. Namespace only."""
import hashlib,http.client,importlib.util,json,os,secrets,shutil,socket,sqlite3,subprocess as sp,sys,time
from pathlib import Path
H=Path(__file__).resolve().parent; R=H.parents[2]; P=R/'de-server/release';sys.path.insert(0,str(P))
spec=importlib.util.spec_from_file_location('frozen_inputs',H.parent/'server-release/run.py');f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
from ssh_seat import Peer,SshSeat,ssh_control
from ledger import key,Refused,Principal
from control import local_api
from catalog import Inputs,file_hash
TR=Path('/opt/weyai-de/trusted');CAT=Path('/opt/weyai-de/catalog');C=Path('/tmp/control');S=Path('/var/lib/weyai-de/seat');V=Path('/tmp/qa-verbs');DATABASE=C/'ledger.sqlite'
FILES=Inputs(CAT/'candidate.zip',CAT/'employee.zip',TR/'runtime.der',TR/'employee.der',CAT/'config.sqlite'); BASE=['/usr/bin/python3','-IB',str(Path(__file__).resolve())]
def copy(src,dst):shutil.copyfile(src,dst);dst.chmod(0o644)
def args(port,keyname):
    pub=' '.join((CAT/(keyname+'.pub')).read_text().split()[:2]);pin=sp.check_output(['/usr/bin/ssh-keygen','-lf',str(CAT/(keyname+'.pub'))]).decode().split()[1];return Peer('127.0.0.1',port,'deinstall',pub,pin)
def negatives(port):
    d='1'*64; result={};good=args(port,'host')
    for case,peer,identity in [('wrong_host_key',args(port,'other'),C/'key'),('unassigned_deployment_key',good,C/'other')]:
        try:SshSeat(peer,identity,FILES)._request('probe',d);raise AssertionError('EXPECTED_AUTH_REFUSAL')
        except Refused as e:assert str(e)=='SSH_CONNECTION_OR_AUTH';result[case]=str(e)
    assert not V.read_text();print(json.dumps(result))
def serve(port,drop):
    vals=json.loads(sys.stdin.readline()); roles={v:Principal('A','qa-'+k,k) for k,v in vals.items()}
    peer=args(port,'host');reg=dict(target=f.T,binding=peer.binding,**f.PINS)
    ctrl=ssh_control(DATABASE,FILES,reg,peer,C/'key')
    if drop:
        install=ctrl.target.install
        def interrupt(b,d):install(b,d);os._exit(23)
        ctrl.target.install=interrupt
    server=local_api(ctrl,roles.get);print(server.server_port,flush=True);server.serve_forever()
def snapshot():
    paths=[S/'runtime.zip',S/'employee.zip',*[p for sub in ('active','app') for p in (S/'current'/sub).rglob('*') if p.is_file() and p.name not in ('manifest.sig','manifest.json')]]
    return {str(p.relative_to(S)):{'sha256':file_hash(p),'inode':p.stat().st_ino,'mtime_ns':p.stat().st_mtime_ns,'size':p.stat().st_size} for p in paths}
def main(after_install=None):
    assert __debug__ and os.getpid()==1 and socket.gethostname()=='A-test-linux' and len(socket.if_nameindex())==1 and socket.if_nameindex()[0][1]=='lo'
    for x in (TR,S,Path('/run'),Path('/tmp')):
        active=sp.check_output(['/usr/bin/stat','-f','-c','%T',str(x)]).strip();listed=sp.check_output(['/usr/bin/findmnt','-n','-o','FSTYPE','-T',str(x)]).splitlines()
        assert active==b'tmpfs' and set(listed)=={b'tmpfs'},(x,active,listed)  # /run may have stacked tmpfs mounts
    CAT.mkdir(mode=0o755);CAT.chmod(0o755);C.mkdir(mode=0o700);os.chown(C,61122,65534)
    for src,dst in [(P/'ssh_gateway.py',TR/'ssh_gateway.py'),(P/'receiver.py',TR/'receiver.py'),(H/'observe.py',TR/'observe.py'),(R/'de-client/distribution/install.py',TR/'install.py'),(R/'de-client/distribution/employee_release.py',TR/'employee_release.py'),(f.F.runtime,FILES.runtime),(f.F.employee,FILES.employee),(f.F.runtime_key,FILES.runtime_key),(f.F.employee_key,FILES.employee_key),(f.F.configuration_db,FILES.configuration_db),(f.BASE/'registration/seat.json',TR/'registration.json')]:copy(src,dst)
    assert file_hash(FILES.configuration_db)=='d5ad3e64663c032a26111264f9ccbb69fd3ab945339b8ca30276423f97224f44'
    for n in ('host','other','client'):
        p=Path('/tmp')/n;sp.run(['/usr/bin/ssh-keygen','-q','-t','ed25519','-N','','-f',str(p)],check=True);copy(p.with_suffix('.pub'),CAT/(n+'.pub'))
        if n!='host':dest=C/('key' if n=='client' else 'other');shutil.copyfile(p,dest);os.chown(dest,61122,65534);dest.chmod(0o600)
    auth=TR/'authorized';auth.write_text('restrict '+(CAT/'client.pub').read_text());auth.chmod(0o644)
    V.touch();V.chmod(0o666);port=22229
    cfg=Path('/tmp/sshd_config');cfg.write_text(f'''ListenAddress 127.0.0.1
Port {port}
PidFile /run/de-qa.pid
HostKey /tmp/host
PermitRootLogin no
AllowUsers deinstall
PasswordAuthentication no
KbdInteractiveAuthentication no
UsePAM no
AuthenticationMethods publickey
AuthorizedKeysFile {auth}
DisableForwarding yes
PermitTTY no
PermitUserRC no
PermitUserEnvironment no
ForceCommand /usr/bin/python3 -IB /opt/weyai-de/trusted/observe.py
LogLevel VERBOSE
''')
    sshlog=Path('/tmp/sshd-diagnostics');sshd=sp.Popen(['/usr/sbin/sshd','-D','-E',str(sshlog),'-f',str(cfg)]);ctrl=None;tokens={k:secrets.token_urlsafe(28) for k in ('publisher','deployer')}
    child=dict(user=61122,group=65534,extra_groups=[],umask=0o077,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','HOME':str(C)})
    def server(drop):
        nonlocal ctrl
        ctrl=sp.Popen(BASE+['serve',str(port),str(int(drop))],stdin=sp.PIPE,stdout=sp.PIPE,**child);ctrl.stdin.write(json.dumps(tokens).encode()+b'\n');ctrl.stdin.close();s=ctrl.stdout.readline();assert s.strip().isdigit(),'CONTROLLER_START';return int(s)
    def api(role,op,expected):
        conn=http.client.HTTPConnection('127.0.0.1',admin,timeout=180)
        try:
            body=None if op=='review' else json.dumps({'digest':digest});conn.request('GET' if body is None else 'POST','/v1/employees/A-sales/release'+('' if body is None else '/'+op),body,{'Authorization':'Bearer '+tokens[role],'Content-Type':'application/json'});res=conn.getresponse();v=json.loads(res.read());assert res.status==expected,(op,res.status,v.get('error'));return v
        finally:conn.close()
    try:
        for _ in range(100):
            if Path('/run/de-qa.pid').exists():break
            assert sshd.poll() is None,'SSHD_START';time.sleep(.04)
        assert Path('/run/de-qa.pid').exists();neg=json.loads(sp.check_output(BASE+['neg',str(port)],**child));assert not any(S.iterdir()) and V.read_bytes()==b''
        # Exercise server-side ForceCommand rejection with the valid test key (no shell action requested).
        (CAT/'kh').write_text('de-pinned '+args(port,'host').public_key+'\n');(CAT/'kh').chmod(0o644)
        bad=sp.run(['/usr/bin/ssh','-F','/dev/null','-o','HostKeyAlias=de-pinned','-o','GlobalKnownHostsFile=/dev/null','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(CAT/'kh'),'-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','IdentityAgent=none','-i',str(C/'key'),'-p',str(port),'deinstall@127.0.0.1','noop'],**child,capture_output=True,timeout=10)
        if bad.returncode==255:
            diag=(sshlog.read_text()+bad.stderr.decode(errors='replace')).lower();tags=['bad ownership or modes','account is locked','invalid user','not allowed','could not open','permission denied','host key verification failed','unsafe permissions','failed publickey','no such file','connection refused'];raise AssertionError(('SSH_FIXTURE_AUTH',[tag for tag in tags if tag in diag],{str(p):oct(p.stat().st_mode&0o7777) for p in (Path('/opt'),TR,auth,Path('/var/lib'))}))
        assert bad.returncode==2 and json.loads(bad.stdout)=={'error':'ACTION'} and not any(S.iterdir()),('FORCED_ENTRY',bad.returncode);neg['non_protocol_request']='ACTION'
        admin=server(True);review=api('publisher','review',200);digest=review['digest'];assert key(review['release'])==digest and review['release']['binding']==args(port,'host').binding
        assert api('deployer','deploy',409)['error']=='NOT_APPROVED';api('publisher','approve',200);assert not any(S.iterdir()) and len(V.read_text().splitlines())==1
        try:api('deployer','deploy',200);raise AssertionError('EXPECTED_LOST_ACK')
        except (http.client.RemoteDisconnected,ConnectionResetError):pass
        assert ctrl.wait(timeout=10)==23;ctrl.stdout.close();ctrl=None
        with sqlite3.connect(DATABASE.as_uri()+'?mode=ro',uri=True) as db:mid=db.execute('select phase,facts from heads').fetchone()
        assert mid==('pending_reconcile',None);before=snapshot();arr=[l.split()[1] for l in V.read_text().splitlines()];assert arr==['rejected','probe','upload-runtime','upload-employee','apply'];admin=server(False)
        state=api('deployer','deploy',200);assert api('deployer','deploy',200)==state and api('publisher','review',200)==state;after=snapshot();assert before==after and len(after)==7
        facts=state['last_receipt'];b=review['release'];assert facts['target']==f.T and facts['release']==digest and facts['cli_version']==f.PINS['cli_version'] and facts['im_online'] is None and state['deployment']=='installed_verified'
        expected={'runtime.zip':b['runtime_sha256'],'employee.zip':b['employee_sha256'],**{'current/active/'+n:v for n,v in b['runtime_files'].items()},**{'current/app/'+n:v for n,v in b['employee_files'].items()}};assert {p:x['sha256'] for p,x in after.items()}==expected
        assert json.loads((S/'current/release.json').read_bytes())==b
        seen=V.read_text().splitlines();expected_verbs=arr+['inspect','inspect'];assert seen==['61121 '+v for v in expected_verbs]
        with sqlite3.connect(DATABASE.as_uri()+'?mode=ro',uri=True) as db:
            row=db.execute('select phase,facts from heads').fetchone();journal=[x[0] for x in db.execute('select event from journal order by id')];assert row[0]==state['deployment'] and json.loads(row[1])==facts and journal==['staged','approved','dispatch_reserved','installed_verified']
        extra=after_install(port,digest,b) if after_install else {}
        return dict(status='PASS_LOOPBACK_SSH_INSTALL',scope='WSL private namespaces, loopback only',binding=b['binding'],release=digest,denied=neg,controller_uid=61122,receiver_uid=61121,crash_exit=23,midpoint=mid,journal=journal,remote_verbs=expected_verbs,version=facts['cli_version'],im_online=None,host_snapshot_before=before,host_snapshot_after=after,facts=facts,independent_machine=False,**extra)
    finally:
        for p in (ctrl,sshd):
            if p and p.poll() is None:p.terminate();p.wait(timeout=8)
if __name__=='__main__':
    if len(sys.argv)==1:print(json.dumps(main(),sort_keys=True))
    elif sys.argv[1]=='neg':negatives(int(sys.argv[2]))
    elif sys.argv[1]=='serve':serve(int(sys.argv[2]),int(sys.argv[3]))
