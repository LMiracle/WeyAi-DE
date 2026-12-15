"""One isolated system manager, the product units and one registered employee.
No process in the fixture opens a client socket at :18443 before the worker.
"""
import hashlib, importlib.util, json, os, re, socket, sqlite3, stat, subprocess as sp, sys
from contextlib import ExitStack
from pathlib import Path

H=Path(__file__).resolve().parent; Q=H.parent; R=Q.parents[1]

def load(name, path):
    spec=importlib.util.spec_from_file_location(name,path); mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod

m=load('system_manager',Q/'systemd-worker/isolated_manager.py');q=m.q
cross=load('cross',Q/'im-link/scenario.py');tls=cross.tls
imcase=m.load('fixture',Q/'resident/scenario.py')
S='weyai-de-im-link.socket'; L='weyai-de-im-link.service'; W=m.UNIT
PROD=R/'de-client/transport/im-link'; SYSTEM='/usr/lib/systemd/system/'
SOURCE={S:SYSTEM+S,L:SYSTEM+L,'im_link.py':'/opt/weyai-de/service/im_link.py'}
PHASE='guard'

def phase(value):
    global PHASE
    PHASE=value

def need(ok, reason):
    if not ok:raise RuntimeError(reason)

def props(pid,unit,*keys):
    rc,msg,_=m.ctl(pid,'show',unit,*['--property='+k for k in keys]);need(rc==0,'GUEST_SHOW');return dict(x.split('=',1) for x in msg.splitlines())

def listen_inode(pid):
    # Read-only kernel observation: checking the port with connect() would activate the service.
    data=(Path('/proc')/str(pid)/'net/tcp').read_text().splitlines()[1:]
    found=[int(x[9]) for l in data if (x:=l.split())[1]=='0100007F:'+format(18443,'04X') and x[3]=='0A'];need(len(found)<=1,'AMBIGUOUS_LISTENER');return found[0] if found else 0

def fd_target(dirpath):
    found=set()
    for item in dirpath.iterdir():
        try:found.add(os.readlink(item))
        except FileNotFoundError:pass
    return found

def net(pid):return os.readlink('/proc/'+str(pid)+'/ns/net')

def pin_ns(keeper,name):
    p=q.target('/run/netns/'+name)
    if p.exists():
        need(name=='weyai-de' and p.stat().st_ino==Path('/proc/self/ns/net').stat().st_ino,'UNEXPECTED_NET_MOUNT');q.cmd('umount',p)
    else:p.touch()
    q.cmd('mount','--bind','/proc/'+str(keeper.pid)+'/ns/net',p)
    need(p.stat().st_ino==Path('/proc',str(keeper.pid),'ns/net').stat().st_ino,'WRONG_NET_BIND')

def make_network(stack):
    emp,egress=cross.keeper(stack),cross.keeper(stack)
    for keeper,name in ((emp,'weyai-de'),(egress,'weyai-de-im-egress')):
        q.cmd(*cross.enter(keeper),'ip','link','set','lo','up');pin_ns(keeper,name)
    q.cmd('ip','link','add','im-transit','type','veth','peer','name','im-out');q.cmd('ip','link','set','im-out','netns',egress.pid)
    q.cmd('ip','addr','add','192.0.2.2/30','dev','im-transit');q.cmd('ip','addr','add',tls.IP+'/32','dev','im-transit');q.cmd('ip','link','set','im-transit','up');e=cross.enter(egress)
    q.cmd(*e,'ip','addr','add','192.0.2.1/30','dev','im-out');q.cmd(*e,'ip','link','set','im-out','up');q.cmd(*e,'ip','route','add',tls.IP+'/32','via','192.0.2.2','dev','im-out')
    for prefix in ([],cross.enter(emp),e):
        for family in ('-4','-6'):need(not q.cmd(*prefix,'ip',family,'route','show','default'),'UNEXPECTED_DEFAULT_ROUTE')
    return emp,egress

def diagnostic(pid):
    if not pid:return
    try:
        keys=('ActiveState','SubState','Result','MainPID','ExecMainStatus','ExecMainCode','StatusErrno','NRestarts','LoadState','AssertResult')
        q.event('diagnostic',{k:props(pid,k,*keys) for k in (S,L,W)})
    except Exception:pass

def run():
    name,*old=sys.argv[1:];need(__debug__ and os.geteuid()==0 and os.getpid()==1 and re.fullmatch('weyai-qa-[a-f0-9]{16}',name),'NOT_TEST_SCOPE');need(len(old)==4 and all(os.readlink('/proc/self/ns/'+n)!=u for n,u in zip(('mnt','uts','net','pid'),old)) and socket.if_nameindex()==[(1,'lo')] and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/'+name+'.scope','NOT_PRIVATE')
    q.cmd('mount','-t','tmpfs','-o','mode=1777,size=1800M,nosuid,nodev','activation-qa','/tmp');need(q.cmd('stat','-f','-c','%T','/tmp')=='tmpfs','NO_TMPFS');socket.sethostname(b'A-test-linux');q.cmd('ip','link','set','lo','up')
    phase('install');release,account=m.prepare(name);hashes={}
    for filename,dest in SOURCE.items():
        p=q.write(dest,(PROD/filename).read_bytes(),0o644);hashes[filename]=q.filehash(p);need(hashes[filename]==q.filehash(PROD/filename) and p.stat().st_uid==0,'CHANGED_INSTALL')
    # Base OS devices and NSS for PrivateDevices / DynamicUser. Never change the units.
    for n in ('zero','full','tty'):q.bind('/dev/'+n,q.target('/dev/'+n))
    q.write('/etc/nsswitch.conf','passwd: files systemd\ngroup: files systemd\nshadow: files\nhosts: files\n');q.target('/var/tmp').mkdir(exist_ok=True);q.target('/var/tmp').chmod(0o1777)
    manager=None
    with ExitStack() as stack:
        diag=None
        if os.getenv('ACTIVATION_DIAG_ONLY')=='1':
            q.write('/opt/weyai-de/service/qa-diagnose.py',(H/'diagnose.py').read_bytes())
            q.write('/etc/systemd/system/'+L+'.d/diagnose.conf','[Service]\nExecStart=\nExecStart=/usr/bin/python3 -I -B /opt/weyai-de/service/qa-diagnose.py\n')
            diag=stack.enter_context(socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM));ep=q.target('/run/qa-im-link-diagnostic.sock');diag.bind(str(ep));ep.chmod(0o222);diag.settimeout(2)
        phase('start_fixture');im,port,(owner,_,_)=imcase.start_im();stack.callback(cross.close_process,im);api=imcase.call_api
        code=api(port,'/api/computers',owner,{},201)['code'];pair=api(port,'/api/computers/pair',payload={'code':code,'hostName':'A-test-linux','engines':['claude']});comp=pair['computerId'];need(pair['companyId']=='A' and re.fullmatch('comp-[0-9a-f-]+',comp),'PAIR_SCOPE');api(port,'/api/agents/A-sales/computer',owner,{'computerId':comp,'engine':'claude'})
        phase('network');emp,egress=make_network(stack);nets=dict(worker=net(emp.pid),egress=net(egress.pid),im=net('self'));need(len(set(nets.values()))==3,'NET_ALIAS')
        ca,leaves=tls.certificates(Path('/tmp/activation-pki'));relay=stack.enter_context(tls.TlsIngress(leaves['pinned'][0],port));cert=q.write('/etc/weyai-de/im-link-ca.pem',Path(ca).read_bytes(),0o600)
        cfg=dict(release=release,org='A',employee='A-sales',im='fixture-im-sales',computer=comp,device_sha256=hashlib.sha256(pair['deviceToken'].encode()).hexdigest(),host=tls.HOST,ip=tls.IP,port=relay.server_address[1],cert_sha256=leaves['pinned'][1]);binding=q.write('/etc/weyai-de/im-link.json',json.dumps(cfg),0o600);boot=q.write(q.BOOT,json.dumps(dict(release=release,computer=comp,device_token=pair['deviceToken'],im_base='http://127.0.0.1:18443',model_base='http://127.0.0.1:9/v1'))+'\n',0o600);bootmark=(boot.stat().st_ino,boot.stat().st_mtime_ns,q.filehash(boot));cred={'binding':binding,'ca':cert,'release':q.target(q.STORE+'/release.json')}
        phase('manager');guest=sp.Popen(['unshare','--mount','--propagation','private','--pid','--fork','--kill-child','--mount-proc','python3','-IB',str(H/'guest_activation.py'),name,*[os.readlink('/proc/self/ns/'+n) for n in ('mnt','pid','cgroup')]],env=q.ENV,stdin=sp.DEVNULL,stdout=sp.DEVNULL);stack.callback(cross.close_process,guest);manager=m.until(lambda:m.admin_socket(guest),25,'NO_PRIVATE_MANAGER');act=[]
        def control(*args):
            act.append(list(args));rc,_,_=m.ctl(manager,*args);need(rc==0,'UNIT_'+args[0].upper()+'_'+args[-1])
        try:
            control('start','qa.target');q.event('configured',dict(computer=comp,release=release,net=nets,manager_authenticated=True,auth_modes=[format(stat.S_IMODE(p.stat().st_mode),'04o') for p in (boot,binding)],hashes=hashes))
            phase('socket_only');control('start',S);inode=listen_inode(emp.pid);state=props(manager,S,'ActiveState','SubState','FragmentPath');link=props(manager,L,'ActiveState','SubState','MainPID');need(state['FragmentPath']==SYSTEM+S,'SOCKET_FRAGMENT');ev=dict(listener='127.0.0.1:18443',socket_inode=inode,pid1_owns_listener=f'socket:[{inode}]' in fd_target(Path('/proc',str(manager),'fd')),worker_net_listens=bool(inode),egress_listens=bool(listen_inode(egress.pid)),im_net_listens=bool(listen_inode('self')),unit_state=[state[k] for k in ('ActiveState','SubState')],service_state=[link[k] for k in ('ActiveState','SubState','MainPID')],worker_pid=m.props(manager)['MainPID'],origin_requests=relay.stats()['http_requests']);q.event('socket_only',ev);need(inode and ev['pid1_owns_listener'] and not ev['egress_listens'] and not ev['im_net_listens'] and ev['service_state']==['inactive','dead','0'] and ev['worker_pid']=='0' and ev['origin_requests']==0,'SOCKET_NOT_COLD')
            phase('worker_trigger');control('start',W)
            def first_ready():
                lp=props(manager,L,'ActiveState','ExecMainStatus','SubState');need(lp['ActiveState']!='failed','LINK_FAILED_'+lp['ExecMainStatus']);return m.presence()
            ready=m.until(first_ready,36,'EMPLOYEE_NOT_READY');worker=m.audit_worker(manager,ready,account,comp,release);lp=props(manager,L,'MainPID','DynamicUser','FragmentPath','ActiveState','SubState','NRestarts');need(lp['DynamicUser']=='yes' and lp['FragmentPath']==SYSTEM+L and lp['ActiveState']=='active' and lp['NRestarts']=='0','NOT_PRODUCT_SERVICE')
            phase('process_identity');proc=Path('/proc',str(manager),'root/proc',lp['MainPID']);wp=proc.parent/worker['properties']['MainPID'];status=dict(l.split(':',1) for l in (proc/'status').read_text().splitlines() if ':' in l);uids=status['Uid'].split();need(len(set(uids))==1 and (proc/'cmdline').read_bytes().split(b'\0')[:-1]==[b'/usr/bin/python3',b'-I',b'-B',SOURCE['im_link.py'].encode()],'WRONG_EXEC');fd=re.fullmatch(r'socket:\[(\d+)\]',os.readlink(proc/'fd/3'));need(fd,'LISTENER_FD3');sr=props(manager,S,'ActiveState','SubState');cp='/run/credentials/'+L;cd=proc/'root'/cp.lstrip('/');members=sorted(p.name for p in cd.iterdir());actual={n:q.filehash(proc/'root'/p.lstrip('/')) for n,p in SOURCE.items()};wifs=sorted(r['ifname'] for r in json.loads(q.cmd(*cross.enter(emp),'ip','-j','link','show')))
            live=dict(actions=list(act),listener=ev['listener'],fd3_inode=int(fd[1]),main_pid=int(lp['MainPID']),parent_pid=int(status['PPid']),dynamic_uid=int(uids[0]),caps_zero=int(status['CapEff'],16)==0,no_new_privs=int(status['NoNewPrivs'])==1,socket_state=[sr['ActiveState'],sr['SubState']],worker=worker,worker_interfaces=wifs,link_net=os.readlink(proc/'ns/net'),worker_net=os.readlink(wp/'ns/net'),credentials=members,credential_bytes_match=(set(members)==set(cred) and all(q.filehash(cd/k)==q.filehash(p) for k,p in cred.items())),credential_read_only=any(x.split()[4]==cp and 'ro' in x.split()[5].split(',') for x in (proc/'mountinfo').read_text().splitlines()),hashes=actual);q.event('auto_activated',live)
            phase('im_heartbeat');m.until(lambda:any(r['path']=='/api/computers/heartbeat' and r['origin_status']==200 for r in relay.origin.copy()),40,'NO_DEVICE_HEARTBEAT')
            records=relay.origin.copy();need(all(r['origin_status']==200 for r in records) and all(not r['path'].endswith('/pair') for r in records),'UNEXPECTED_ORIGIN');count=lambda path:sum(r['path']==path for r in records)
            # No business message sent. The resident's only CLI action during startup/status/heartbeat is whoami.
            ss=cross.pg("select json_build_object('org',p.company_id,'computer',p.computer_id,'employee',p.id,'generation',p.runtime_assignment_id,'status',c.status,'version',c.daemon_version,'active',c.revoked_at is null) from participants p join computers c on c.id=p.computer_id and c.company_id=p.company_id where p.company_id='A' and p.id='A-sales';")
            with sqlite3.connect(q.target(q.STATE).as_uri()+'?mode=ro',uri=True) as db:sc=[json.loads(x[0]) for x in db.execute('select value from scope')];orig=db.execute('select count(*) from origin').fetchone()[0]
            need(len(sc)==1 and orig==0 and ss['computer']==comp and not relay.stream_origin_eof.is_set(),'IM_NOT_LIVE');q.event('im_readback',dict(placement=ss,local_scope_rows=len(sc),exact_placement=(sc[0]==[ready['target'],comp,ss['generation']]),origin=dict(mint=count('/api/agents/A-sales/runtime-token'),whoami_cli=count('/runtime/cli'),wake=count('/runtime/wake-stream'),heartbeat=count('/api/computers/heartbeat')),upstream_eof_before_stop=relay.stream_origin_eof.is_set(),business_origins=orig))
            phase('stop');control('stop',W);control('stop',S,L);inactive=all(props(manager,unit,'ActiveState')['ActiveState']=='inactive' for unit in [S,L,W]);q.event('stopped',dict(all_inactive=inactive,port_closed=not listen_inode(emp.pid),boot_unchanged=bootmark==(boot.stat().st_ino,boot.stat().st_mtime_ns,q.filehash(boot))))
        except Exception:
            if diag:
                try:q.event('diagnostic_only',json.loads(diag.recv(4096)))
                except TimeoutError:pass
            diagnostic(manager);raise

if __name__=='__main__':
    try:run()
    except Exception as e:
        import traceback
        tag=e.args[0] if type(e) is RuntimeError and e.args and type(e.args[0]) is str else ''
        q.event('failure',dict(phase=PHASE,kind=type(e).__name__,tag=tag if re.fullmatch(r'[A-Za-z0-9_.-]{1,90}',tag) else None,errno=getattr(e,'errno',None),lines=[Path(t.filename).name+':'+str(t.lineno) for t in traceback.extract_tb(e.__traceback__)[-5:]]));sys.exit(2)
