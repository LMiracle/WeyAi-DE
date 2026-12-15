"""Run four real PID 1 boot transactions against one frozen seat and one local Cumora."""
import hashlib
import json
import os
import re
import resource
import secrets
import select
import signal
import socket
import sqlite3
import stat
import struct
import subprocess as sp
import sys
import time
import traceback
from contextlib import ExitStack, contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify as v

H, R, Q = v.HERE, v.ROOT, v.HERE.parent
E = R/'qa/evidence'
from importlib.util import module_from_spec, spec_from_file_location


def load(name, path):
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


act = load('activation', Q/'im-link-systemd/scenario.py')
m, q, cross, tls = act.m, act.q, act.cross, act.tls
pkg = load('archive_contract', Q/'im-link-package/test_deb.py')
need = v.need
P, W, S, L = v.PREP, v.WORKER, v.SOCKET, v.LINK
UNITs = (P, W, S, L)
PIN_EP, PIN_EMP = '/run/netns/weyai-de-im-egress', '/run/netns/weyai-de'
REG = '/etc/weyai-de/seat-network.json'
CA = '/etc/weyai-de/im-link-ca.pem'
BINDING = '/etc/weyai-de/im-link.json'
PEER = 'qaimpeer0'
PORT = 18443
PHASE = 'isolation'


def phase(name):
    global PHASE
    PHASE = name


def canon(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def idmark(path, file_hash=True):
    st = path.stat()
    return (st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid,
            *( [st.st_mtime_ns, q.filehash(path)] if file_hash else []))


def tree(base):
    return {p.relative_to(base).as_posix(): idmark(p, p.is_file()) for p in [base, *base.rglob('*')]}


def private_root(scope):
    q.create_root()
    q.write('qa/fixture-id', scope)
    q.write('etc/machine-id', secrets.token_hex(16)+'\n')
    for n in ('systemd','systemd-executor','systemd-shutdown'):
        q.bind('/usr/lib/systemd/'+n, q.target('/usr/lib/systemd/'+n))
    for n in ('qa','sysinit','basic','network','sockets','paths','timers','slices','shutdown','multi-user'):
        scaffold = {'qa': 'Wants=multi-user.target\nAfter=multi-user.target\n',
                    'multi-user': 'Wants=basic.target network.target sockets.target\nAfter=basic.target network.target sockets.target\n'}
        q.write('etc/systemd/system/'+n+'.target', '[Unit]\nDescription=Isolated QA '+n+
                '\nDefaultDependencies=no\n'+scaffold.get(n,''))
    q.write('etc/systemd/system.conf', '[Manager]\nDefaultStandardOutput=null\nDefaultStandardError=null\nLogLevel=warning\n')
    q.write('etc/hostname','A-test-linux\n')
    q.write('etc/nsswitch.conf','passwd: files systemd\ngroup: files systemd\nshadow: files\nhosts: files\n')
    q.bind('/dev/null',q.target('/dev/console'))
    q.target('/dev/fd').symlink_to('/proc/self/fd')
    for n in ('zero','full','tty'):
        q.bind('/dev/'+n,q.target('/dev/'+n))
    q.target('/var/tmp').mkdir(mode=0o1777)
    q.target('/var/tmp').chmod(0o1777)


def install(pins):
    need(set(pins)==set(v.MODULES), 'MODULE_SET')
    for name, sha in v.PINS.items():
        need(q.filehash(R/name)==sha, 'ARCHIVE_HASH')
    base = E/'verify13-hostpkg-4283cfdc96fe931a'
    approved = json.loads((base/'receipt.json').read_bytes())
    need(approved['status']=='PASS_ISOLATED_DPKG_INSTALL' and approved['archive']==Path(v.HOST_DEB).name, 'HOST_APPROVAL')
    link_paths = pkg.inspect_deb(R/v.LINK_DEB)
    for package, archive, dst in [('weyai-de-worker-host',v.HOST_DEB,'/qa/host.deb'), (pkg.NAME,v.LINK_DEB,'/qa/im-link.deb')]:
        q.inside('dpkg-query','-s',package,rc=1)
        q.bind(R/archive,q.target(dst))
        need(q.filehash(q.target(dst))==v.PINS[archive], 'ARCHIVE_TRANSFER')
        q.inside('dpkg','-i',dst)
        need(q.inside('dpkg-query','-W','-f=${Status}|${Version}|${Architecture}',package)
             == 'install ok installed|'+pkg.VERSION+'|amd64', 'DPKG_STATUS')
        need(q.inside('dpkg','--verify',package)=='', 'DPKG_VERIFY')
    shipped = {'/opt/weyai-de/service/resident.py': approved['source_sha256']['de-client/service/resident.py'],
               v.UNIT_DIR+W: approved['source_sha256']['de-client/service/'+W],
               **{'/'+p: sha for p,sha in link_paths.items()}}
    for path, sha in shipped.items():
        owner = 'weyai-de-worker-host' if path in ('/opt/weyai-de/service/resident.py',v.UNIT_DIR+W) else pkg.NAME
        need(q.filehash(q.target(path))==sha and q.inside('dpkg-query','-S',path)==owner+': '+path, 'PACKAGE_PAYLOAD')
    for n, dst in v.MODULES.items():
        source = (R/v.SEAT_SRC/n).read_bytes()
        need(hashlib.sha256(source).hexdigest()==pins[n], 'MODULE_INPUT_CHANGED')
        q.write(dst, source, 0o755 if n=='prepare.py' else 0o644)
        shipped[dst] = pins[n]
    for unit in (W,S):
        need(q.inside('systemctl','--root=/','is-enabled',unit,rc=1)=='disabled', 'PREINSTALLED_ENABLEMENT')
    q.inside('systemctl','--root=/','enable',W,S)
    enablement = {f'/etc/systemd/system/{target}.target.wants/{unit}': v.UNIT_DIR+unit
                  for target,unit in [('multi-user',W),('sockets',S)]}
    need(all(os.readlink(q.target(name)) == unit for name,unit in enablement.items()), 'BOOT_ENABLEMENT')
    old = json.loads((E/'verify13-ssh-release-1b2d216b31233c33/receipt.json').read_bytes())
    body = json.loads((E/'verify13-server-release-d5260fe4235df04d/review.json').read_bytes())['release']
    body['binding'] = old['binding']
    raw = canon(body)
    release = hashlib.sha256(raw).hexdigest()
    need(release==approved['release']==old['facts']['release'], 'PUBLISHED_APPROVAL')
    runtime = E/'verify13-bundle-20261208T145408Z-2b6a14'
    employee = E/'verify13-installed-211004c2b9c85815/layer'
    trusted = '/opt/weyai-de/trusted/'
    for typ, src, pub in [('runtime',runtime/'artifact/candidate.zip',runtime/'registration/local-test-root.der'),
                          ('employee',employee/'employee.zip',employee/'root.der')]:
        need(q.filehash(src)==body[typ+'_sha256'] and q.filehash(pub)==body[typ+'_root'], 'SIGNED_INPUT')
        q.bind(src,q.target('/qa/'+typ+'.zip'))
        q.write(trusted+typ+'.der',pub.read_bytes())
    q.write('/qa/registration.json',canon(body['target']))
    q.target(q.SEAT).mkdir(parents=True)
    py = ['python3','-IB']
    for n in ('install.py','employee_release.py'):
        q.write('/qa/'+n,(R/'de-client/distribution'/n).read_bytes())
    q.inside(*py,'/qa/install.py','install','/qa/runtime.zip',trusted+'runtime.der','/qa/registration.json',q.SEAT)
    q.inside(*py,'/qa/employee_release.py','install','/qa/runtime.zip','/qa/employee.zip',trusted+'employee.der',q.SEAT)
    q.write(q.SEAT+'/release.json',raw)
    q.write('/etc/weyai-de/approval.json',canon(dict(release=release,target=body['target'],binding=body['binding'])),0o600)
    need(json.loads(q.inside(*py,q.PUB,'prepare')) == dict(status='PUBLISHED',release=release), 'PUBLISH_ONCE')
    account = json.loads(q.inside(*py,q.PUB,'check-account'))
    q.event('installed',dict(debs=v.PINS, enabled_once=[W,S], zip_installs=2,published_once=True,dpkg_verified=True,
                             release=release, modules={v.MODULES[n]:sha for n,sha in pins.items()}))
    return release, body['target'], account, shipped, enablement


def json_cmd(prefix, *args):
    return json.loads(q.cmd(*prefix,'ip','-j',*args))


def prefix(pid):
    return ['nsenter','--target',str(pid),'--net','--']


def via(path):
    return ['nsenter','--net='+str(path),'--']


def interfaces(cmd):
    return sorted(x['ifname'] for x in json_cmd(cmd,'link','show'))


def addresses(cmd,name):
    return sorted(x['local']+'/'+str(x['prefixlen']) for row in json_cmd(cmd,'-4','addr','show','dev',name)
                  for x in row.get('addr_info',[]))


def no_default(cmd):
    return not any(json_cmd(cmd,af,'route','show','default') for af in ('-4','-6'))


def parent_state(pid):
    cmd = prefix(pid)
    row, = json_cmd(cmd,'-d','link','show','dev','deuplink0')
    return dict(name=row['ifname'],kind=row['linkinfo']['info_kind'],up='UP' in row['flags'],mac=row['address'],
                ipv4=addresses(cmd,'deuplink0'),default=json_cmd(cmd,'-4','route','show','default'),master=row.get('master'))


def start_ticks(pid):
    return (Path('/proc')/str(pid)/'stat').read_text().rsplit(')',1)[-1].split()[19]


@contextmanager
def manager(scope, case, im_pid=None):
    marker=secrets.token_hex(8)
    old = [os.readlink('/proc/self/ns/'+n) for n in ('mnt','pid','net','cgroup')]
    cmd = ['unshare','--mount','--propagation','private','--net','--pid','--fork','--kill-child','--mount-proc',
           '/usr/bin/python3','-IB',str(H/'guest.py'),scope,marker,*old]
    launcher=sp.Popen(cmd,env=q.ENV,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,bufsize=0)
    owner=None
    try:
        need(bool(select.select([launcher.stdout],[],[],14)[0]), 'GUEST_PREFLIGHT_TIMEOUT')
        raw = launcher.stdout.readline(4096)
        need(bool(raw), 'GUEST_PREFLIGHT_EOF')
        fresh=json.loads(raw)
        if 'error' in fresh:
            q.event('boot_error',dict(case=case,guest=fresh))
            raise RuntimeError('GUEST_PREFLIGHT')
        children=(Path('/proc')/str(launcher.pid)/'task'/str(launcher.pid)/'children').read_text().split()
        need(len(children)==1, 'GUEST_CHILD_PID')
        pid=int(children[0])
        owner=os.pidfd_open(pid)
        need(interfaces(prefix(pid))==['lo'] and interfaces([])==['lo'], 'FRESH_NETWORK')
        q.cmd('ip','link','add',PEER,'type','veth','peer','name','deuplink0')
        q.cmd('ip','link','set','dev','deuplink0','address',v.MAC,'netns',str(pid))
        q.cmd(*prefix(pid),'ip','link','set','lo','up')
        q.cmd(*prefix(pid),'ip','link','set','deuplink0','up')
        q.cmd('ip','link','set',PEER,'up')
        q.cmd('ip','addr','add',v.END+'/32','dev',PEER)
        q.cmd('ip','route','add',v.SRC+'/32','dev',PEER,'src',v.END)
        peer = json_cmd([], '-4','route','get',v.SRC)
        route = json_cmd([], '-4','route','show','dev',PEER)
        need(len(peer)==len(route)==1 and peer[0]['dev']==PEER and peer[0]['prefsrc']==v.END and
             route[0]['dst']==v.SRC and 'gateway' not in route[0] and addresses([],PEER)==[v.END+'/32'], 'CUMORA_PEER')
        net = parent_state(pid)
        need(net==dict(name='deuplink0',kind='veth',up=True,mac=v.MAC,ipv4=[],default=[],master=None) and
             no_default(prefix(pid)) and no_default([]) and interfaces(prefix(pid))==['deuplink0','lo'], 'QA_PARENT')
        gate = dict(case=case, marker=marker, fresh=fresh, pid_epoch=f'{pid}:{start_ticks(pid)}', fresh_cgroup=True,
                    parent=net, manager_interfaces=interfaces(prefix(pid)), peer_address=v.END+'/32',
                    peer_return=route[0]['dst']+'/32', outer_no_default=no_default([]))
        with socket.socket(socket.AF_PACKET,socket.SOCK_DGRAM,socket.htons(0x0800)) as packets:
            packets.bind((PEER,0x0800))
            packets.setblocking(False)
            yield pid, launcher, gate, packets
    finally:
        if owner is not None:
            try:
                signal.pidfd_send_signal(owner,signal.SIGKILL)
            except ProcessLookupError:
                pass
            finally:
                os.close(owner)
            # Let unshare reap its child. Killing both at once can orphan the
            # child to the Python namespace reaper and prolong veth destruction.
            launcher.wait(timeout=8)
        cross.close_process(launcher)
        cg = Path('/sys/fs/cgroup/system.slice')/(scope+'.scope')/('boot-'+marker)
        if owner is not None:
            emptied = m.until(lambda: cg.is_dir() and 'populated 0' in (cg/'cgroup.events').read_text(),6,'CGROUP_POPULATED')
            died = not Path('/proc',str(pid)).exists()
            m.until(lambda: PEER not in interfaces([]),6,'PEER_STILL_PRESENT')
            q.event('teardown',dict(case=case,marker=marker,manager_gone=died,cgroup_empty=emptied,
                                    runtime_mount_gone=not any(q.target('/run').iterdir()),peer_removed=True,
                                    cumora_same_pid=im_pid is None or Path('/proc',str(im_pid)).is_dir()))
            need(died and not any(q.target('/run').iterdir()), 'GUEST_SURVIVED')


def authenticate(pid, launcher, marker):
    path=Path('/proc',str(pid))
    if launcher.poll() is not None:
        diag=q.target('/qa/manager.stderr')
        if diag.is_file():
            # Before product execution systemd itself can report a fixed setup-stage message.
            phrases=('Operation not permitted','No such file or directory','Read-only file system',
                     'Failed to mount','Failed to allocate','Failed to initialize','Failed to load','Failed to set up','Freezing execution')
            q.event('boot_error',dict(manager_diagnostic_matches=sorted(x for x in phrases if x in diag.read_text(errors='replace'))))
        raise RuntimeError('GUEST_LAUNCHER_EXIT_'+str(launcher.returncode))
    try:
        if not os.path.samefile(path/'exe','/usr/lib/systemd/systemd') or \
           (path/'root/run/seatboot-generation').read_text().strip()!=marker:
            return None
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(1)
            conn.connect(str(path/'root/run/systemd/private'))
            peer,uid,_=struct.unpack('3i',conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
    except (ConnectionRefusedError,FileNotFoundError):
        return None
    identity=dict(peer_pid=peer,expected_pid=pid,uid=uid,guest_root=os.path.samefile(path/'root',q.ROOT),
                  systemd_exe=os.path.samefile(path/'exe','/usr/lib/systemd/systemd'),
                  inner_pid=next(x for x in (path/'status').read_text().splitlines() if x.startswith('NSpid:')).split()[-1])
    if not (peer==pid and uid==0 and identity['guest_root'] and identity['systemd_exe'] and identity['inner_pid']=='1'):
        q.event('boot_error',dict(identity=identity))
        raise RuntimeError('WRONG_PID1')
    return path/'root'


def natural_boot(pid, launcher, gate):
    launcher.stdin.write(b'boot\n')
    launcher.stdin.close()
    root=m.until(lambda:authenticate(pid,launcher,gate['marker']),20,'PID1_SOCKET')
    targets=('qa.target','multi-user.target','sockets.target')
    states=m.until(lambda: [act.props(pid,u,'ActiveState')['ActiveState'] for u in targets] if
                   act.props(pid,targets[0],'ActiveState')['ActiveState']=='active' else None,12,'BOOT_TARGET')
    need(states==['active']*3 and (root/'run/seatboot-generation').read_text().strip()==gate['marker'], 'TARGET_OR_MARKER')
    return root, states


def unix_presence(root):
    try:
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(3)
            conn.connect(str(root/'run/weyai-de/employee.sock'))
            data = json.loads(conn.makefile('rb').readline(4096))
            return data if data.get('im_online') is True else None
    except (FileNotFoundError,ConnectionRefusedError,TimeoutError,ValueError):
        return None


def placement():
    return sql("""select json_build_object('employee',p.id,'org',p.company_id,'computer',p.computer_id,
    'assignment',p.runtime_assignment_id,'status',c.status,'version',c.daemon_version,'active',c.revoked_at is null,
    'last_seen',coalesce(c.last_seen_at::text,''),'tenant_devices',(select count(*) from computers where company_id='A'))
    from participants p join computers c on p.computer_id=c.id and c.company_id=p.company_id
    where p.id='A-sales' and p.company_id='A';""")


def sql(query):
    return json.loads(q.cmd('setpriv','--reuid=postgres','--regid=postgres','--clear-groups',
                            '/usr/lib/postgresql/16/bin/psql','-XAtqw','-h','/tmp/im/s','-p','35432',
                            '-d','t03_test','-c',query))


def local_sqlite(device,target):
    path=q.target(q.STATE)
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
        rows=[json.loads(row[0]) for row in db.execute('select value from scope')]
        origins=db.execute('select count(*) from origin').fetchone()[0]
    return dict(inode=path.stat().st_ino,scope_rows=len(rows),origin_rows=origins,
                exact_assignment=rows==[[target,device['computer'],device['assignment']]])


def observer(relay):
    records=relay.origin.copy()
    relevant={'/runtime/wake-stream':'sse','/api/computers/heartbeat':'heartbeat'}
    sts=relay.stats()
    need(all(r['origin_status']==200 and r['path'] in {'/api/computers/me/agents','/runtime/cli',
             '/api/agents/A-sales/runtime-token',*relevant} for r in records), 'UNEXPECTED_IM_ACTION')
    return {**{k:sts[k] for k in ('tcp_accepts','tls_handshakes','tls_failures','http_requests','source_ips','server_names')},
            **{n:sum(r['path']==path for r in records) for path,n in relevant.items()}}


def wire_count(sock):
    count=0
    while True:
        try:
            # Read only the IPv4 header, never TLS bytes (not retained).
            header, addr=sock.recvfrom(20)
        except BlockingIOError:
            return count
        if len(header)==20 and header[0]>>4==4 and addr[2]!=socket.PACKET_OUTGOING and socket.inet_ntoa(header[16:20])==v.END:
            count+=1


def status(pid):
    keys=('ActiveState','SubState','Result','MainPID','ExecMainCode','ExecMainStatus','InvocationID','FragmentPath','NRestarts',
          'ExecMainStartTimestampMonotonic','Triggers')
    return {u:act.props(pid,u,*keys) for u in UNITs}


def addr32(dst):
    return dst if '/' in dst else dst+'/32'


def net_audit(root, pid, proc_w, proc_l, baseline_parent):
    ep, emp = (root/PIN_EP.lstrip('/'), root/PIN_EMP.lstrip('/'))
    e,w = via(ep),via(emp)
    enet, wnet, mnet, onet = (os.readlink(p/'ns/net') for p in (proc_l,proc_w,Path('/proc',str(pid)),Path('/proc/self')))
    links=json_cmd(e,'-d','link','show')
    egress=[r for r in links if r['ifname']!='lo']
    ep_name=egress[0]['ifname'] if len(egress)==1 else ''
    routes=json_cmd(e,'-4','route','show')
    worker_routes=json_cmd(w,'-4','route','show')+json_cmd(w,'-6','route','show')
    return dict(worker_interfaces=interfaces(w),worker_routes=[r['dst'] for r in worker_routes],
                egress_macvlan=len(egress)==1 and 'UP' in egress[0]['flags'] and
                    egress[0].get('linkinfo',{}).get('info_kind')=='macvlan' and
                    len(routes)==1 and routes[0]['dev']==ep_name and 'gateway' not in routes[0],
                egress_v4=addresses(e,ep_name) if ep_name else [],egress_routes=[addr32(r['dst']) for r in routes],
                no_defaults=all(no_default(p) for p in ([],e,w,prefix(pid))),
                distinct_namespaces=len({enet,wnet,mnet,onet})==4,
                pins_match_pids=str(ep.stat().st_ino)==enet.removeprefix('net:[').removesuffix(']') and
                                str(emp.stat().st_ino)==wnet.removeprefix('net:[').removesuffix(']'),
                parent_preserved=parent_state(pid)==baseline_parent)


def inspect_live(pid, root, unit, ready, account, release, dev, shipped):
    worker=m.audit_worker(pid,ready,account,dev,release)
    wp=root/'proc'/unit[W]['MainPID']
    lp=root/'proc'/unit[L]['MainPID']
    stats=dict(row.split(':',1) for row in (lp/'status').read_text().splitlines() if ':' in row)
    uid=stats['Uid'].split()
    link='/opt/weyai-de/service/im_link.py'
    need((lp/'cmdline').read_bytes().split(b'\0')[:-1]==[b'/usr/bin/python3',b'-I',b'-B',link.encode()] and
         q.filehash(lp/'root'/link.lstrip('/'))==shipped[link] and
         q.filehash(wp/'root/opt/weyai-de/service/resident.py')==shipped['/opt/weyai-de/service/resident.py'], 'LIVE_PACKAGE')
    inode=listener(wp)
    fd=re.fullmatch(r'socket:\[(\d+)\]',os.readlink(lp/'fd/3'))
    creds='run/credentials/'+L
    paths={'ca':CA,'binding':BINDING,'release':q.STORE+'/release.json'}
    credroot=lp/'root'/creds
    out=dict(listener_inode=inode,fd3_inode=int(fd[1]) if fd else 0,
             pid1_socket=f'socket:[{inode}]' in act.fd_target(root/'proc/1/fd'),worker_uid=worker['uid'],link_uid=int(uid[0]),
             link_hardening=len(set(uid))==1 and int(stats['CapEff'],16)==0 and stats['NoNewPrivs'].strip()=='1' and
                            stats['PPid'].strip()=='1',worker_ro=worker['read_only'],
             link_credentials_ro_match=set(p.name for p in credroot.iterdir())==set(paths) and
                  all(q.filehash(credroot/n)==q.filehash(q.target(p)) for n,p in paths.items()) and
                  any(r.split()[4]=='/'+creds and 'ro' in r.split()[5].split(',') for r in (lp/'mountinfo').read_text().splitlines()),
             presence_running=ready['im_online'] and ready['release']==release and ready['computer']==dev,
             worker_invocation=unit[W]['InvocationID'],worker_generation=ready['worker'])
    return out,wp,lp


def listener(proc):
    found=[int(fields[9]) for line in (proc/'net/tcp').read_text().splitlines()[1:]
           if (fields:=line.split())[1]==f'0100007F:{PORT:04X}' and fields[3]=='0A']
    need(len(found)<=1,'AMBIGUOUS_LISTENER')
    return found[0] if found else 0


def invariant(shipped,enablement):
    return (all(q.filehash(q.target(p))==sha for p,sha in shipped.items()) and
            all(os.readlink(q.target(p))==x for p,x in enablement.items()))


def cold_case(handle, case, relay, target, account, release, shipped, enablement, bootmark, ca_present, registration):
    pid, launcher, gate, packets = handle
    reg=q.target(REG)
    regmark=idmark(reg)
    n=reg.stat()
    need(json.loads(reg.read_bytes())==registration and q.target(CA).exists()==ca_present and
         (n.st_uid,n.st_gid,stat.S_IMODE(n.st_mode))==(0,0,0o600), 'CASE_INPUT')
    im_before=observer(relay)
    seen=placement()['last_seen']
    q.event('cold_gate',dict(**gate,ca_present=ca_present,registration=registration,registration_owner_mode=[0,0,'0600'],
                             sqlite_inode=q.target(q.STATE).stat().st_ino if q.target(q.STATE).exists() else None))
    root, targets = natural_boot(pid,launcher,gate)
    live={}
    try:
        if case in ('cold-1','cold-2'):
            def pulse():
                current=observer(relay)
                return current['sse']>im_before['sse'] and current['heartbeat']>im_before['heartbeat']
            m.until(pulse,36,'NO_FRESH_HEARTBEAT')
            ready=m.until(lambda:unix_presence(root),8,'EMPLOYEE_NOT_READY')
            dev=placement()
            unit=status(pid)
            info,wp,lp=inspect_live(pid,root,unit,ready,account,release,dev['computer'],shipped)
            live=dict(live=info, net=net_audit(root,pid,wp,lp,gate['parent']))
        else:
            m.until(lambda:act.props(pid,P,'ActiveState')['ActiveState']=='failed',8,'PREP_DID_NOT_FAIL')
            time.sleep(2)
            unit=status(pid)
            dev=placement()
            live=dict(no_listeners=not listener(root/'proc/1') and not listener(Path('/proc/self')) and
                        not (root/'run/weyai-de/employee.sock').exists(),
                      parent_preserved=parent_state(pid)==gate['parent'],
                      no_product_pins=all(not (root/n.lstrip('/')).exists() for n in (PIN_EMP,PIN_EP)))
        im_after=observer(relay)
        q.event('boot',dict(case=case,marker=gate['marker'],manager_pid=1,boot_targets=targets,
                            units=unit,device=dev,last_seen_before=seen,
                            im_before=im_before,im_after=im_after,
                            im_delta={k:im_after[k]-im_before[k] for k in v.COUNTERS},peer_im_packets=wire_count(packets),
                            sqlite=local_sqlite(dev,target),registration_preserved=idmark(reg)==regmark,
                            credential_preserved=idmark(q.target(q.BOOT))==bootmark,
                            install_preserved=invariant(shipped,enablement),**live))
    except Exception:
        try:
            q.event('boot_error',dict(case=case,units=status(pid),peer_im_packets=wire_count(packets),im=observer(relay),
                                      pins_present=[(root/n.lstrip('/')).exists() for n in (PIN_EMP,PIN_EP)]))
        except Exception:
            pass
        raise


def full(scope,pins):
    phase('package_install')
    release,target,account,shipped,enablement=install(pins)
    seat=q.target(q.SEAT); published=q.target(q.STORE)
    before_seat,before_pub=tree(seat),tree(published)
    need(tls.IP==v.END and tls.HOST==v.HOST and not q.target(q.STATE).exists(), 'INITIAL_CONTRACT')
    phase('cumora_and_pair')
    with ExitStack() as stack:
        im,port,(owner,_,_)=act.imcase.start_im()
        stack.callback(cross.close_process,im)
        pg_pid=int(Path('/tmp/im/pg/postmaster.pid').read_text().splitlines()[0])
        backend_start=(start_ticks(im.pid),start_ticks(pg_pid))
        api=act.imcase.call_api
        devices_before=sql("select count(*) from computers where company_id='A';")
        need(devices_before==0, 'UNEXPECTED_DEVICE')
        code=api(port,'/api/computers',owner,{},201)['code']
        pair=api(port,'/api/computers/pair',payload={'code':code,'hostName':target['host'],'engines':['claude']})
        dev=pair['computerId']
        need(pair['companyId']=='A' and re.fullmatch('comp-[0-9a-f-]+',dev), 'PAIR')
        api(port,'/api/agents/A-sales/computer',owner,{'computerId':dev,'engine':'claude'})
        assigned=placement()
        need(assigned['computer']==dev and assigned['tenant_devices']==1, 'ASSIGNMENT')
        ca,leaves=tls.certificates(Path('/tmp/seatboot-pki'))
        ca_file=q.write(CA,Path(ca).read_bytes(),0o600)
        ca_mark=idmark(ca_file)
        conf=dict(release=release,parent='deuplink0',parent_mac=v.MAC,source=v.SRC,endpoint=v.END)
        reg=q.write(REG,canon(conf),0o600)
        reg_identity=idmark(reg,False)
        credentials=q.write(q.BOOT,canon(dict(release=release,computer=dev,device_token=pair['deviceToken'],
                                               im_base=f'http://127.0.0.1:{PORT}',model_base='http://127.0.0.1:9/v1'))+b'\n',0o600)
        bootmark=idmark(credentials)
        q.event('paired',dict(release=release,device=dev,assignment=assigned['assignment'],pair_calls=1,assignment_calls=1,
                              tenant_devices_before=devices_before,tenant_devices_after=assigned['tenant_devices']))
        relay=None
        for case in v.CASES:
            phase(case)
            if case=='missing-ca':
                held=ca_file.with_name('im-link-ca.held')
                ca_file.rename(held)
            elif case=='wrong-parent-mac':
                held.rename(ca_file)
                conf=dict(conf,parent_mac=v.WRONG_MAC)
                reg.write_bytes(canon(conf))
            elif case=='cold-2':
                conf=dict(conf,parent_mac=v.MAC)
                reg.write_bytes(canon(conf))
            with manager(scope,case,im.pid) as handle:
                if relay is None:
                    relay=stack.enter_context(tls.TlsIngress(leaves['pinned'][0],port))
                    q.write(BINDING,canon(dict(release=release,org='A',employee='A-sales',im='fixture-im-sales',computer=dev,
                           device_sha256=hashlib.sha256(pair['deviceToken'].encode()).hexdigest(),host=tls.HOST,
                           ip=tls.IP,port=relay.server_address[1],cert_sha256=leaves['pinned'][1])),0o600)
                    bindingmark=idmark(q.target(BINDING))
                with relay.lock:
                    # Fixture gate tracks one stream credential at a time. Only clear its transient marker;
                    # don't change the endpoint, counters, key, PG or Cumora across boots.
                    relay.wake_token=None
                cold_case(handle,case,relay,target,account,release,shipped,enablement,bootmark,case!='missing-ca',conf)
            need(im.poll() is None and (start_ticks(im.pid),start_ticks(pg_pid))==backend_start, 'BACKEND_REPLACED')
        phase('cleanup')
        cross.close_process(im)
        redis=Path('/tmp/im/lib/usr/bin/redis-cli')
        rp=sp.run([redis,'-p','36379','shutdown','nosave'],env={**q.ENV,'LD_LIBRARY_PATH':'/tmp/im/lib/usr/lib/x86_64-linux-gnu'},
                  stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=6)
        need(rp.returncode==0,'REDIS_STOP')
        q.cmd('setpriv','--reuid=postgres','--regid=postgres','--clear-groups','/usr/lib/postgresql/16/bin/pg_ctl',
              '-D','/tmp/im/pg','-m','immediate','-w','-t','6','stop')
        relay.shutdown()
        relay.server_close()
        q.event('final',dict(device=dev,release=release,approved_registration_restored=json.loads(reg.read_bytes())==conf and conf['parent_mac']==v.MAC,
                             registration_same_inode=idmark(reg,False)==reg_identity,ca_restored=idmark(ca_file)==ca_mark,
                             original_credential_unchanged=idmark(credentials)==bootmark and idmark(q.target(BINDING))==bindingmark,
                             all_installed_unchanged=invariant(shipped,enablement),provider_requests=0,
                             fixture_processes_gone=im.poll() is not None and not Path('/tmp/im/pg/postmaster.pid').exists() and
                                interfaces([])==['lo'],published_tree_unchanged=tree(published)==before_pub,seat_tree_unchanged=tree(seat)==before_seat))


def run(scope,mode,*args):
    names=('mnt','uts','net','pid')
    ns={n:os.readlink('/proc/self/ns/'+n) for n in names}
    need(__debug__ and os.geteuid()==0 and os.getpid()==1 and re.fullmatch('weyai-qa-[a-f0-9]{16}',scope) and
         mode in ('probe','full') and len(args)==4+(len(v.MODULES) if mode=='full' else 0) and
         all(ns[n]!=old for n,old in zip(names,args[:4])) and socket.if_nameindex()==[(1,'lo')] and
         Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/'+scope+'.scope', 'NOT_PRIVATE')
    mounts=Path('/proc/self/mountinfo').read_text().splitlines()
    need(all(not any(x.startswith(('shared:','master:')) for x in row.split(' - ',1)[0].split()[6:]) for row in mounts), 'HOST_MOUNT_PROPAGATION')
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    q.cmd('mount','-t','tmpfs','-o','mode=1777,size=1800M,nosuid,nodev','seatboot-qa','/tmp')
    need(q.cmd('stat','-f','-c','%T','/tmp')=='tmpfs','GUEST_STAGING_TMPFS')
    socket.sethostname(b'A-test-linux')
    q.cmd('ip','link','set','lo','up')
    q.event('isolated',dict(ns=ns,initial_interfaces=interfaces([]),mount_private=True,provider_requests=0))
    phase('guest_root')
    private_root(scope)
    if mode=='full':
        full(scope,dict(zip(v.MODULES,args[4:])))
    else:
        for case in ('probe-1','probe-2'):
            phase(case)
            with manager(scope,case) as (pid,launcher,gate,_):
                q.event('cold_gate',gate)
                root,targets=natural_boot(pid,launcher,gate)
                q.event('probe',dict(case=case,marker=gate['marker'],manager_pid=1,targets=targets,
                                     no_product_netns=not (root/'run/netns').exists()))


if __name__=='__main__':
    try:
        run(*sys.argv[1:])
    except Exception as e:
        tag=str(e) if type(e) is RuntimeError and re.fullmatch('[A-Za-z0-9_-]{1,100}',str(e)) else None
        cmd=None
        if type(e) is RuntimeError and e.args and isinstance(e.args[0],tuple):
            op, _, rc, _, stderr=e.args[0]
            known={'Operation not permitted','No such file or directory','File exists','Invalid argument','Not supported'}
            cmd=dict(op=Path(op).name,exit=rc,errors=sorted(x for x in known if x in stderr))
        q.event('failure',dict(phase=PHASE,type=type(e).__name__,tag=tag,errno=getattr(e,'errno',None),
                               command=cmd,lines=[Path(x.filename).name+':'+str(x.lineno) for x in traceback.extract_tb(e.__traceback__)[-6:]]))
        sys.exit(2)
