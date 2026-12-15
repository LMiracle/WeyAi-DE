"""Only the archive crosses into the fresh guest. All live changes stay in its namespaces."""
import hashlib, importlib.util, json, os, re, socket, sqlite3, subprocess, sys, traceback
from contextlib import ExitStack
from pathlib import Path

HERE=Path(__file__).resolve().parent; QA=HERE.parent; ROOT=QA.parents[1]
def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path); obj=importlib.util.module_from_spec(spec);spec.loader.exec_module(obj);return obj
act=module('activation',QA/'im-link-systemd/scenario.py');pkg=module('archive_contract',HERE/'test_deb.py')
m=act.m;q=m.q;cross=act.cross;S,L,W=act.S,act.L,act.W;check=act.need; phase='isolation'
ART=ROOT/'de-client/dist/pilot1'/pkg.DEB

def capture_placement():
    return cross.pg("select json_build_object('employee',p.id,'org',p.company_id,'computer',p.computer_id,'generation',p.runtime_assignment_id,'status',c.status,'version',c.daemon_version,'active',c.revoked_at is null) from participants p join computers c on p.computer_id=c.id and c.company_id=p.company_id where p.id='A-sales' and p.company_id='A';")

def prepare_device(stack,release):
    im,port,(owner,_,_)=act.imcase.start_im();stack.callback(cross.close_process,im);api=act.imcase.call_api
    code=api(port,'/api/computers',owner,{},201)['code'];pair=api(port,'/api/computers/pair',payload={'code':code,'hostName':'A-test-linux','engines':['claude']});dev=pair['computerId'];check(pair['companyId']=='A' and re.fullmatch('comp-[0-9a-f-]+',dev),'PAIR');api(port,'/api/agents/A-sales/computer',owner,{'computerId':dev,'engine':'claude'})
    emp,eg=act.make_network(stack);ca,leaves=act.tls.certificates(Path('/tmp/imlink-pkg-pki'));relay=stack.enter_context(act.tls.TlsIngress(leaves['pinned'][0],port))
    cfg=dict(release=release,org='A',employee='A-sales',im='fixture-im-sales',computer=dev,device_sha256=hashlib.sha256(pair['deviceToken'].encode()).hexdigest(),host=act.tls.HOST,ip=act.tls.IP,port=relay.server_address[1],cert_sha256=leaves['pinned'][1]);q.write('/etc/weyai-de/im-link.json',json.dumps(cfg),0o600);q.write('/etc/weyai-de/im-link-ca.pem',Path(ca).read_bytes(),0o600);q.write(q.BOOT,json.dumps(dict(release=release,computer=dev,device_token=pair['deviceToken'],im_base='http://127.0.0.1:18443',model_base='http://127.0.0.1:9/v1'))+'\n',0o600)
    return emp,eg,relay,dev

def private_manager(stack,name):
    for n in ('zero','full','tty'):q.bind('/dev/'+n,q.target('/dev/'+n))
    q.write('/etc/nsswitch.conf','passwd: files systemd\ngroup: files systemd\nshadow: files\nhosts: files\n');q.target('/var/tmp').mkdir(exist_ok=True);q.target('/var/tmp').chmod(0o1777)
    guest=subprocess.Popen(['unshare','--mount','--propagation','private','--pid','--fork','--kill-child','--mount-proc','python3','-IB',str(QA/'im-link-systemd/guest_activation.py'),name,*[os.readlink('/proc/self/ns/'+n) for n in ('mnt','pid','cgroup')]],env=q.ENV,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL);stack.callback(cross.close_process,guest);return m.until(lambda:m.admin_socket(guest),25,'GUEST_MANAGER')

def run():
    global phase
    name,digest,*old=sys.argv[1:];check(__debug__ and len(old)==4 and os.geteuid()==0 and os.getpid()==1 and re.fullmatch('weyai-qa-[a-f0-9]{16}',name) and all(os.readlink('/proc/self/ns/'+n)!=v for n,v in zip(('mnt','uts','net','pid'),old)) and socket.if_nameindex()==[(1,'lo')] and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/'+name+'.scope','NOT_ISOLATED')
    q.cmd('mount','-t','tmpfs','-o','mode=1777,size=1800M,nosuid,nodev','imlinkpkg-qa','/tmp');check(q.cmd('stat','-f','-c','%T','/tmp')=='tmpfs','NOT_TMPFS');socket.sethostname(b'A-test-linux');q.cmd('ip','link','set','lo','up')
    phase='archive';check(q.filehash(ART)==digest,'ARCHIVE_SHA256');manifest=pkg.inspect_deb(ART);release,account=m.prepare(name);q.bind(ART,q.target('/qa/im-link.deb'));check(q.filehash(q.target('/qa/im-link.deb'))==digest,'TRANSFER'); q.inside('dpkg-query','-s',pkg.NAME,rc=1)
    check(all(not q.target(p).exists() and not q.target(p).is_symlink() for p in manifest),'ALREADY_PRESENT')
    with ExitStack() as stack:
        phase='enroll';emp,eg,relay,dev=prepare_device(stack,release);manager=private_manager(stack,name);actions=[]
        def ctl(*args):
            rc,out,_=m.ctl(manager,*args);check(rc==0,'GUEST_'+args[0].upper());actions.append(list(args));return out
        def file_state(p):
            f=q.target(p);s=f.stat();return (s.st_uid,s.st_mode,s.st_ino,s.st_mtime_ns,q.filehash(f))
        config_paths=(q.BOOT,'/etc/weyai-de/im-link.json','/etc/weyai-de/im-link-ca.pem','/etc/weyai-de/approval.json',q.STORE+'/release.json');marks={p:file_state(p) for p in config_paths}
        check(not q.target(q.STATE).exists() and act.listen_inode(emp.pid)==0 and capture_placement()['computer']==dev,'NOT_CLEAN');ctl('start','qa.target')
        phase='dpkg';q.inside('dpkg','-i','/qa/im-link.deb');ctl('daemon-reload');status=q.inside('dpkg-query','-W','-f=${Status}|${Version}|${Architecture}',pkg.NAME);check(status=='install ok installed|'+pkg.VERSION+'|amd64','DPKG_STATUS');check(q.inside('dpkg','--verify',pkg.NAME)=='','VERIFY');installed={};owners={}
        for p,sha in manifest.items():
            f=q.target(p);s=f.lstat();check(s.st_mode==0o100644 and s.st_uid==s.st_gid==0 and q.filehash(f)==sha,'PAYLOAD');owner=q.inside('dpkg-query','-S','/'+p);check(owner==pkg.NAME+': /'+p,'OWNERSHIP');owners[p]=owner.split(':',1)[0];installed[p]=sha
        check(all(file_state(k)==v for k,v in marks.items()) and not q.target(q.STATE).exists(),'INSTALL_CHANGED_STATE')
        disabled=q.inside('systemctl','--root=/','is-enabled',S,rc=1);cold=act.props(manager,S,'ActiveState','UnitFileState');service=act.props(manager,L,'ActiveState','MainPID','UnitFileState');check(disabled==cold['UnitFileState']=='disabled' and cold['ActiveState']=='inactive' and service=={'ActiveState':'inactive','MainPID':'0','UnitFileState':'static'},'NOT_OPT_IN');check(act.listen_inode(emp.pid)==0 and relay.stats()['http_requests']==0,'AUTO_STARTED');q.event('package_installed',dict(sha256=digest,db=status,installed=installed,owner=owners,socket=cold,service=service,listener_inode=0,origin_requests=0,seat_unchanged=True,device=dev,architecture='amd64'))
        phase='opt_in';# Install symlink in the private guest root only, then notify its authenticated private PID 1.
        q.inside('systemctl','--root=/','enable',S);ctl('daemon-reload');ctl('start',S);s=act.props(manager,S,'ActiveState','SubState','UnitFileState','FragmentPath');ino=act.listen_inode(emp.pid);check(s['UnitFileState']=='enabled' and s['SubState']=='listening' and s['FragmentPath']=='/'+('usr/lib/systemd/system/'+S) and ino>0 and f'socket:[{ino}]' in act.fd_target(Path('/proc',str(manager),'fd')),'SOCKET');check(act.props(manager,L,'MainPID')['MainPID']=='0' and not act.listen_inode(eg.pid) and relay.stats()['http_requests']==0,'EARLY_CONNECT');q.event('explicit_enable',dict(socket=s,listener_inode=ino,link_pid=0,device=dev))
        phase='resident';ctl('start',W);ready=m.until(m.presence,40,'NOT_ONLINE');worker=m.audit_worker(manager,ready,account,dev,release);lp=act.props(manager,L,'MainPID','ActiveState','FragmentPath','NRestarts');check(lp['ActiveState']=='active' and lp['NRestarts']=='0' and lp['FragmentPath']==act.SOURCE[L],'WRONG_SERVICE');proc=Path('/proc',str(manager),'root/proc',lp['MainPID']);cmd=(proc/'cmdline').read_bytes().split(b'\0')[:-1];check(cmd==[b'/usr/bin/python3',b'-I',b'-B',act.SOURCE['im_link.py'].encode()],'WRONG_PROGRAM');runtime={p:q.filehash(proc/'root'/p) for p in manifest};check(runtime==manifest and os.readlink(proc/'fd/3')==f'socket:[{ino}]' and os.readlink(proc/'ns/net')==act.net(eg.pid),'RUNTIME_DRIFT');wp=proc.parent/worker['properties']['MainPID'];check(os.readlink(wp/'ns/net')==act.net(emp.pid),'WORKER_NET');m.until(lambda:any(r['path']=='/api/computers/heartbeat' and r['origin_status']==200 for r in relay.origin.copy()),40,'HEARTBEAT');reads=relay.origin.copy();db=capture_placement();check(db['computer']==dev and db['active'] and db['status']=='online' and db['version']=='weyai-de-resident/1' and db['org']=='A' and db['employee']=='A-sales' and all(r['origin_status']==200 for r in reads),'IM_READBACK');
        with sqlite3.connect(q.target(q.STATE).as_uri()+'?mode=ro',uri=True) as local:
            scopes=[json.loads(r[0]) for r in local.execute('select value from scope')];check(scopes==[[ready['target'],dev,db['generation']]] and local.execute('select count(*) from origin').fetchone()==(0,),'SCOPE')
        q.event('package_online',dict(ready=ready,placement=db,worker_uid=worker['uid'],link_pid=int(lp['MainPID']),fd3_inode=ino,script=cmd[-1].decode(),runtime=runtime,manager_actions=actions,heartbeats=sum(r['path']=='/api/computers/heartbeat' for r in reads),scopes=len(scopes)))
        phase='reinstall';ctl('stop',W);ctl('stop',S,L);state_mark=file_state(q.STATE);q.inside('dpkg','-i','/qa/im-link.deb');check(file_state(q.STATE)==state_mark and all(file_state(k)==v for k,v in marks.items()) and q.inside('systemctl','--root=/','is-enabled',S)=='enabled' and not act.listen_inode(emp.pid),'REINSTALL_CHANGED_STATE');check(q.inside('dpkg','--verify',pkg.NAME)=='' and all(act.props(manager,x,'ActiveState')['ActiveState']=='inactive' for x in (W,S,L)),'TEARDOWN');q.event('reinstalled',dict(state_preserved=True,enabled_preserved=True,remained_stopped=True,archive_sha256=q.filehash(q.target('/qa/im-link.deb')),device=dev))

if __name__=='__main__':
    try:run()
    except Exception as ex:
        tag=ex.args[0] if isinstance(ex,RuntimeError) and ex.args and isinstance(ex.args[0],str) else ''
        q.event('failure',dict(phase=phase,type=type(ex).__name__,tag=tag if re.fullmatch('[A-Z_]+',tag) else None,lines=[Path(x.filename).name+':'+str(x.lineno) for x in traceback.extract_tb(ex.__traceback__)[-5:]]));sys.exit(2)
