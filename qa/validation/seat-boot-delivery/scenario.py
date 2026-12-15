"""Inner E2E: install the two frozen .debs, submit only the release digest over the real local API."""
import http.client
import importlib.util
import json
import os
import re
import secrets
import socket
import stat
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify as v


def emit(stage, data):
    print(json.dumps({'stage':stage,'data':data}, sort_keys=True), flush=True)


def load_helper():
    spec = importlib.util.spec_from_file_location('hostpkg_isolated', v.HERE.parent/'host-package/isolated.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def private_mounts():
    rows = [row.split(' - ', 1)[0].split()[6:] for row in Path('/proc/self/mountinfo').read_text().splitlines()]
    return all(not field.startswith(('shared:', 'master:', 'propagate_from:')) for row in rows for field in row)


def network(q):
    return {'interfaces':[name for _, name in socket.if_nameindex()],
            **{f'ipv{i}_routes':json.loads(q.cmd('ip','-j',f'-{i}','route','show','table','main')) for i in (4,6)}}


def snapshot(with_bytes=False):
    return json.loads(subprocess.check_output([sys.executable,'-IB',str(v.HERE/'verify.py'),'--live',
                                               'bytes' if with_bytes else 'metadata'], env=v.ENV, timeout=22))


def install_base(q):
    packages = {}
    for i, (name, (rel, pin)) in enumerate(v.PACKAGES.items()):
        source = v.ROOT/rel
        v.need(q.filehash(source)==pin, 'FROZEN_DEB: '+name)
        q.inside('dpkg-query','-s',name,rc=1)
        guest = f'/qa/frozen-{i}.deb'
        q.bind(source,q.target(guest))
        copied = q.filehash(q.target(guest))
        v.need(copied==pin, 'BOUND_DEB: '+name)
        output = q.inside('dpkg','-i',guest)
        db = q.inside('dpkg-query','-W','-f=${Status}|${Version}|${Architecture}',name)
        verified = q.inside('dpkg','--verify',name)
        v.need(db==v.DPKG_STATUS and verified=='', 'INSTALLED_DEB: '+name)
        packages[name] = {'sha256':pin,'target_sha256':copied,'pre_install_exit':1,'dpkg_status':db,
                          'dpkg_verify':verified,'dpkg_install_stdout':output}
    return packages


@contextmanager
def listener(local_api, service, principals):
    tokens = {name:secrets.token_urlsafe(32) for name in principals}
    granted = {tokens[name]:principal for name,principal in principals.items()}
    with local_api(service,granted.get) as server:
        host, port = server.server_address
        v.need(host=='127.0.0.1', 'NOT_LOOPBACK')
        t = threading.Thread(target=server.serve_forever,kwargs={'poll_interval':0.05},daemon=True)
        t.start()
        try:
            yield host,port,tokens
        finally:
            server.shutdown()
            t.join(timeout=5)
            v.need(not t.is_alive(), 'LISTENER_NOT_STOPPED')


def request(addr, port, token, principal, case, method, path, body):
    conn = http.client.HTTPConnection(addr,port,timeout=15)
    try:
        conn.connect()
        v.need(conn.sock.getpeername()==(addr,port), 'HTTP_PEER')
        headers = {'Authorization':'Bearer '+token,'Connection':'close'}
        if body is not None:
            headers['Content-Type'] = 'application/json'
        conn.request(method,path,body,headers)
        r = conn.getresponse()
        raw = r.read(262145)
        v.need(len(raw)<=262144, 'RESPONSE_SIZE')
        emit('http',{'case':case,'principal':principal,'method':method,'path':path,'peer':addr,'port':port,
                     'request':None if body is None else body.decode('utf-8'),'status':r.status,
                     'content_type':r.getheader('Content-Type'),'cache_control':r.getheader('Cache-Control'),
                     'response':raw.decode('utf-8')})
        return r.status,json.loads(raw)
    finally:
        conn.close()


def exercise(root, registration, initial):
    sys.path.insert(0,str(v.ROOT/'de-server/release'))
    from control import local_api
    from ledger import Principal
    from seat_boot_delivery import BootDelivery

    principals = {name:Principal(name[-1], 'qa-'+name, name[:-2])
                  for name in ('viewer-A','publisher-A','deployer-A','viewer-B','publisher-B','deployer-B')}
    db = Path('/tmp/boot-delivery.sqlite')
    args = (db, root, v.ROOT/v.ZIP, registration['target'], registration['binding'],
            registration['machine_id'], registration['base_digest'])
    expected = v.expected_files()
    component = None
    installed = None

    def call(server, step):
        nonlocal component, installed
        case, name, method, suffix, which, wanted = step
        addr,port,tokens = server
        selected = component if which=='component' else registration['base_digest']
        body = v.canon({'digest':selected}) if which else None
        status, value = request(addr,port,tokens[name],name,case,method,v.URL+suffix,body)
        state = snapshot()
        emit('target',{'case':case,'snapshot':state})
        v.need(status==wanted, 'HTTP_STATUS: '+case)
        if case=='review':
            component = value['digest']
            v.need(re.fullmatch('[a-f0-9]{64}',component) and component!=registration['base_digest'], 'COMPONENT_DIGEST')
        if case in v.ERRORS:
            v.need(value=={'error':v.ERRORS[case]}, 'REFUSAL: '+case)
        if case=='deploy':
            v.need(value['deployment']=='boot_files_verified', 'DEPLOYMENT')
            v.check_snapshot(state,True,expected)
            installed = state
        v.need(state==(initial if installed is None else installed), 'UNEXPECTED_TARGET_WRITE: '+case)

    service = BootDelivery(*args)
    with listener(local_api,service,principals) as server:
        for step in v.CALLS[:-1]:
            call(server,step)
    # Read via a freshly constructed control service on the same persistent, dedicated DB.
    with listener(local_api,BootDelivery(*args),principals) as reader:
        call(reader,v.CALLS[-1])
    ledger = subprocess.check_output([sys.executable,'-IB',str(v.HERE/'verify.py'),'--ledger'],env=v.ENV,timeout=6)
    emit('ledger',json.loads(ledger))
    emit('final-target',snapshot(True))


def main():
    mode, case, *host = sys.argv[1:]
    v.need(mode in ('delivery','preflight') and __debug__ and re.fullmatch('verify13-seatdelivery-[a-f0-9]{16}',case) and
           len(host)==4 and all(re.fullmatch(k+r':\[\d+\]', val) for k,val in zip(v.NAMESPACES,host)) and
           sys.platform=='linux' and os.geteuid()==0 and os.getpid()==1,'NAMESPACE_LAUNCH_REQUIRED')
    ns = {k:os.readlink('/proc/self/ns/'+k) for k in v.NAMESPACES}
    v.need(all(ns[k]!=old for k,old in zip(v.NAMESPACES,host)) and private_mounts() and
           socket.if_nameindex()==[(1,'lo')], 'NAMESPACES_NOT_ISOLATED')
    os.umask(0o022)
    q = load_helper()
    q.cmd('mount','--bind',v.ROOT,v.ROOT)
    q.cmd('mount','-o','remount,bind,ro',v.ROOT)
    repo_ro = bool(os.statvfs(v.ROOT).f_flag & os.ST_RDONLY)
    q.cmd('mount','-t','tmpfs','-o','mode=700,size=96M,nosuid,nodev','seatdelivery-qa','/tmp')
    v.need(repo_ro and q.cmd('stat','-f','-c','%T','/tmp')=='tmpfs', 'READONLY_REPO_OR_TMPFS')
    q.create_root()
    root = q.ROOT
    rs = root.lstat()
    root_mode = stat.S_IMODE(rs.st_mode)
    v.need(stat.S_ISDIR(rs.st_mode) and rs.st_uid==rs.st_gid==0 and root_mode==0o755 and
           rs.st_dev!=os.stat('/').st_dev and private_mounts(),'UNSAFE_ROOT')
    nonce = case.removeprefix('verify13-seatdelivery-')
    target = {'tenant':'A','employee':'A-sales','host':'qa-seat-'+nonce,'instance':'inst-'+nonce,'im':'im-'+nonce}
    socket.sethostname(target['host'].encode())
    q.cmd('ip','link','set','lo','up')
    net = network(q)
    v.need(net=={'interfaces':['lo'],'ipv4_routes':[],'ipv6_routes':[]}, 'NOT_LOOPBACK_ONLY')
    emit('isolated',{'pid':os.getpid(),'uid':os.geteuid(),'namespaces':ns,'hostname':socket.gethostname(),
                     'root':{'path':str(root),'filesystem':q.cmd('stat','-f','-c','%T',root),
                             'uid':rs.st_uid,'gid':rs.st_gid,'mode':root_mode},
                     'mount_private':True,'repo_readonly':repo_ro,**net})

    emit('packages',install_base(q))
    binding = 'ssh-ed25519:'+secrets.token_hex(32)
    machine = secrets.token_hex(16)
    release = json.loads((v.ROOT/v.REVIEW).read_bytes())['release']
    release.update(binding=binding,target=target)
    base = v.canon(release)
    base_digest = v.sha(base)
    approval = v.canon({'release':base_digest,'binding':binding,'target':target})
    # Fixture inputs only. Five product paths and both enablement links are never written here.
    q.write(v.MACHINE,machine+'\n')
    q.write(v.BASE,base)
    q.write(v.APPROVAL,approval,0o600)
    reg = {'target':target,'binding':binding,'machine_id':machine,'base_digest':base_digest,
           'base_release':base.decode('utf-8'),'approval':approval.decode('utf-8')}
    emit('registration',reg)
    initial = snapshot()
    emit('initial-target',initial)
    v.check_snapshot(initial,False)
    if mode=='delivery':
        exercise(root,reg,initial)
    procs = {p.name:(p/'comm').read_text().strip() for p in Path('/proc').iterdir() if p.name.isdecimal()}
    v.need(procs=={'1':'python3'}, 'UNEXPECTED_GUEST_PROCESSES')
    emit('complete',{'status':v.PASS if mode=='delivery' else v.PREFLIGHT,
                     'service_manager_started':False,'tracked_processes':procs,**network(q)})


if __name__=='__main__':
    main()
