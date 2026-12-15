"""Linux G-01 fixture, not a release issuer or an A03 authorization path.

The enclosing supervisor must already have run A02 deploy + publish_snapshot.
Only byte-pinned payload leaves from the verified host snapshot enter either seat.
"""
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess as sp
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
A02 = HERE.parent/'a02-web'
_SPEC = importlib.util.spec_from_file_location('g01_a02_worker', A02/'worker.py')
w = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(w)

SALES, FINANCE = 'A-sales', 'A-finance'
UID = {SALES: w.UID, FINANCE: 61125}
GID = 65534
NODE = Path('/root/.nvm/versions/node/v24.14.1/bin/node')
IMAGE = '/opt/weyai-de/running'
EXE = 'deepseek-harness-sdk-runtime-linux-x64'
NATIVE = 'immutable-native/node-addon-require-builtin-linux-x64-gnu/0.1.10/linux-x64-gnu/linux-x64-gnu-napi-v9.node'
SYSTEM = 'pkg/dfa6d5861f51ddb5112a7c92e560752d79c2a89362c0634c8d4f0fc888b21487/@deepseek-ai/node-addon-system-linux-x64/bin/glibc/system.node'
APP = {
    'g01-device.mjs': 'de-client/group/g01-device.mjs',
    'addressing.mjs': 'de-client/group/addressing.mjs',
    'turn.py': 'de-client/group/g01-turn.py',
    'weekly_engine.py': 'de-client/weekly-addon/weekly_engine.py',
    **{name: 'de-client/tools/weekly-sales/'+name for name in ('dsh.mjs','core.mjs','aggregate.mjs')},
}
DATA = {
    'sales.csv': '727d90f0739e42f8c1702bd48d419ed06720bb276c56a85762fa73f519b3a36d',
    'refunds.csv': '95d4eac6eb4b949e9c8e2739c6d47d7e6f1a9344854f7e2f1c9b9dc5862f7533',
}
IDENT = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}')
ROOM = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}')
HEX = re.compile(r'[a-f0-9]{64}')
_ACTIVE = {}  # used by one trusted, sequential supervisor / ExitStack
_LAST = {}


def _encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(',', ':')).encode('utf-8')


def _session(org, employee, room):
    return 'de-' + sha256(_encode([org, employee, room])).hexdigest()[:24]


def _seat(employee, cfg):
    valid = (type(employee) is str and employee in UID and type(cfg) is dict and
             set(cfg) == {'org', 'employee', 'group', 'dm', 'human', 'employees', 'instance'} and
             cfg['org'] == 'A' and cfg['employee'] == employee and cfg['human'] == 'A-backup' and
             type(cfg['group']) is str and ROOM.fullmatch(cfg['group']) and
             type(cfg['instance']) is str and IDENT.fullmatch(cfg['instance']))
    w.need(valid, 'G01_SEAT')
    w.need((employee == SALES and type(cfg['dm']) is str and ROOM.fullmatch(cfg['dm']) and cfg['dm'] != cfg['group']) or
           (employee == FINANCE and cfg['dm'] is None), 'G01_SEAT')
    rows = cfg['employees']
    w.need(type(rows) is list and len(rows) == 2 and all(
        type(row) is dict and set(row) == {'id','aliases'} and row['id'] in (SALES, FINANCE) and
        type(row['aliases']) is list and 1 <= len(row['aliases']) <= 8 and
        all(type(a) is str and 0 < len(a) <= 48 and a == a.strip() and a.isprintable()
            for a in row['aliases']) for row in rows) and {row['id'] for row in rows} == set(UID), 'G01_SEAT')
    return deepcopy(cfg)


def _policy(seat):
    if seat['employee'] != FINANCE:
        return {}
    scope = dict(org_id=seat['org'], employee_id=seat['employee'], instance_id=seat['instance'])
    return {'binding.json': dict(scope, session_id=_session(seat['org'], FINANCE, seat['group'])),
            'grants.json': dict(scope, revision=1, enabled=True, datasets=['weekly-sales'],
                                week_start='2026-11-30', utc_offset='+08:00')}


def _scope():
    w.need(sys.platform == 'linux' and os.getpid() == 1 and os.geteuid() == 0 and
           socket.gethostname() == 'A-test-linux' and {name for _, name in socket.if_nameindex()} == {'lo'},
           'G01_PRIVATE_SCOPE')
    rows = [line.split() for line in Path('/proc/self/mountinfo').read_text().splitlines()]
    for target in ('/tmp','/var/lib'):
        matches = [row for row in rows if row[4] == target and
                   os.makedev(*map(int, row[2].split(':'))) == Path(target).stat().st_dev]
        w.need(len(matches) == 1, 'G01_TMPFS')
        row = matches[0]
        opts = row[-1].split(',')
        size = next((re.fullmatch(r'size=([0-9]+)([kmg]?)', opt) for opt in opts if opt.startswith('size=')), None)
        w.need(row[-3] == 'tmpfs' and 'noswap' in opts and size and
               0 < int(size[1])*{'':1,'k':1024,'m':1024**2,'g':1024**3}[size[2]] <= 1536*1024**2 and
               not any(opt.startswith(('shared:','master:')) for opt in row[6:row.index('-')]), 'G01_TMPFS')
    # No same-UID SDK/turn child may inspect its Node ancestor's live credential memory.
    yama = Path('/proc/sys/kernel/yama/ptrace_scope')
    w.need(yama.is_file() and yama.read_text().strip() in ('1','2','3'), 'G01_PTRACE_SCOPE')


def preflight():
    """Fail closed before A02 deploy if the private fixture prerequisites are absent."""
    _scope()


def _read(path, limit):
    attrs = path.lstat()
    w.need(stat.S_ISREG(attrs.st_mode) and path.resolve(strict=True) == path and 0 < attrs.st_size <= limit,
           'G01_SOURCE_FILE')
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    w.need(len(data) == attrs.st_size, 'G01_SOURCE_SIZE')
    return data


def _installed():
    current = w.STORE/'current'
    for path, mode in ((w.STORE, 0o700), (current, 0o555)):
        attrs = path.lstat()
        w.need(stat.S_ISDIR(attrs.st_mode) and path.resolve(strict=True) == path and attrs.st_uid == 0 and
               stat.S_IMODE(attrs.st_mode) == mode and attrs.st_dev == Path('/var/lib').stat().st_dev,
               'G01_HOST_SNAPSHOT')
    raw = _read(current/'release.json', 16384)
    release = sha256(raw).hexdigest()
    body = json.loads(raw)
    # The A02 package helper wrote this independent authorization and already verified the signatures.
    # Allow neither the seat nor the copied adapter to select a source or use this as a finance release.
    approval = json.loads(_read(w.PKG/'etc/weyai-de/approval.json', 4096))
    w.need(approval == dict(target=body['target'], binding=body['binding'], release=release) and
           _read(w.SRC/'release.json', 16384) == raw and body['format'] == 'de-release/1' and
           body['target']['tenant'] == 'A' and body['target']['employee'] == SALES and
           body['route'] == 'A-sales/chat' and body['cli_version'] == '0.2.3-alpha.3', 'G01_RELEASE_ORIGIN')
    runtime, app = body['runtime_files'], body['employee_files']
    w.need(set(runtime) == {EXE,NATIVE,SYSTEM} and set(app) == {'engine.py','employee.py'}, 'G01_RELEASE_FILES')
    pinned = {'active/'+p: digest for p, digest in runtime.items()} | {'app/engine.py': app['engine.py']}
    meta = {'active/manifest.json': body['runtime_manifest'], 'app/manifest.json': body['employee_manifest']}
    for name, digest in (pinned | meta).items():
        path = current/name
        attrs = path.lstat()
        mode = 0o555 if name == 'active/'+EXE else 0o444
        w.need(stat.S_ISREG(attrs.st_mode) and path.resolve(strict=True) == path and attrs.st_uid == 0 and
               stat.S_IMODE(attrs.st_mode) == mode and attrs.st_nlink == 1 and
               0 < attrs.st_size <= (256 << 20 if mode == 0o555 else 4 << 20) and
               type(digest) is str and HEX.fullmatch(digest) and w.file_sha(path) == digest, 'G01_INSTALLED_HASH')
    return release, pinned


def _directory(path):
    path.mkdir(mode=0o755)
    path.chmod(0o755)
    return path


def _write(path, data, mode=0o444):
    with path.open('xb') as stream:
        stream.write(data)
    path.chmod(mode)
    return sha256(data).hexdigest()


_PROBE = r'''
import hashlib, json, os, re, socket, stat, sys
from pathlib import Path
# Only bounded diagnostic classes and fixed mount names; no exception messages or data.
import traceback
def safe_error(typ,exc,tb):
    loc=traceback.extract_tb(tb)[0].lineno
    print(json.dumps(dict(event='stopped',code='PROBE_'+typ.__name__.upper()+'_'+str(loc))),flush=True)
sys.excepthook=safe_error
expected = json.loads(sys.argv[1]); uid = int(sys.argv[2]); p = Path('/state')
def need(value, code):
    if not value:
        print(json.dumps(dict(event='stopped', code=code)), flush=True)
        sys.exit(2)
need(os.getresuid() == (uid,)*3 and os.getresgid() == (65534,)*3 and not os.getgroups() and
     (p.stat().st_uid, stat.S_IMODE(p.stat().st_mode)) == (uid, 0o700) and p == Path.cwd() and
     set(os.environ) <= {'HOME','PATH','LANG','TMPDIR','PWD'} and os.environ.get('PWD','/state') == '/state' and
     {n for _, n in socket.if_nameindex()} == {'lo'}, 'G01_SANDBOX_ID')
status = Path('/proc/self/status').read_text()
need(all(re.search(r'^'+key+r':\s+0+$', status, re.M) for key in ('CapEff','CapPrm','CapBnd')) and
     re.search(r'^NoNewPrivs:\s+1$', status, re.M), 'G01_SANDBOX_PRIVILEGES')
for i,n in enumerate((
     '/mnt','/home','/root','/tmp/a02-project','/etc/weyai-de','/run/sshd','/opt/weyai-de/trusted',
     '/opt/weyai-de/running/release.json','/opt/weyai-de/running/active/manifest.json',
     '/opt/weyai-de/running/app/manifest.json','/opt/weyai-de/running/app/employee.py')):
    try: absent=not Path(n).exists()
    except PermissionError: need(False,'G01_UNTRAVERSABLE_'+str(i))
    need(absent,'G01_SANDBOX_EXPOSURE')
need(all(os.statvfs(n).f_flag & os.ST_RDONLY for n in (
     '/app','/cfg','/turn-config','/de-data','/de-deployment','/opt/weyai-de/running/active',
     '/opt/weyai-de/running/app','/node')), 'G01_SANDBOX_READ_ONLY')
seen = {}
for name in expected:
    path = Path(name)
    need(path.is_file() and path.resolve() == path and os.statvfs(path).f_flag & os.ST_RDONLY, 'G01_MOUNT_FILE')
    with path.open('rb') as stream:
        h = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            h.update(chunk)
        seen[name] = h.hexdigest()
need(seen == expected, 'G01_MOUNT_HASH')
need(set(os.listdir('/de-data')) == {Path(n).name for n in expected if n.startswith('/de-data/')} and
     set(os.listdir('/de-deployment')) == {Path(n).name for n in expected if n.startswith('/de-deployment/')},
     'G01_MOUNT_SCOPE')
ns = {name: os.readlink('/proc/self/ns/'+name) for name in ('mnt','pid','net')}
print(json.dumps(dict(event='sandbox', uid=uid, ns=ns, readback_sha256=seen)), flush=True)
entry=sys.argv[3];need(entry in ('g01-device.mjs','g02-device.mjs'),'SEAT_ENTRY')
os.execv('/node', ['/node', '--disable-sigusr1', '/app/'+entry])
'''


def _mount_finance_profile(cfg_dir, seat, released, mounts, hashes):
    slot, receipt = released
    names = ('seat.json','cooperation.json')
    w.need(seat['employee']==FINANCE and receipt.get('scope')=='routing-only' and
           set(receipt['files'])==set(names), 'G02_PROFILE_BINDING')
    checked = {}
    for name in names:
        source=slot/name; data=_read(source,8192); digest=sha256(data).hexdigest()
        w.need(digest==receipt['files'][name] and
               (name!='seat.json' or data==_encode(seat)), 'G02_PROFILE_BINDING')
        checked[name]=(source,digest)
    for name,(source,digest) in checked.items():
        _write(cfg_dir/name,b'')  # placeholder only; bwrap overlays the installed file read-only.
        dest='/cfg/'+name;mounts[source]=dest;hashes[dest]=digest


def _layout(slot, seat, model_port, installed, profile=None, released=None):
    dirs = {name: _directory(slot/name) for name in ('app','cfg','provider','data','deployment','runtime')}
    for name in ('state', 'tmp'):
        path = slot/name
        path.mkdir(mode=0o700)
        os.chown(path, UID[seat['employee']], GID)
    mounts = {dirs[name]: target for name, target in (
        ('app','/app'), ('cfg','/cfg'), ('provider','/turn-config'), ('data','/de-data'),
        ('deployment','/de-deployment'), ('runtime',IMAGE),
    )}
    mounts[NODE] = '/node'
    hashes = {'/node': w.file_sha(NODE)}
    for name, src in (APP if profile is None else profile.app(APP)).items():
        hashes['/app/'+name] = _write(dirs['app']/name, _read(ROOT/src, 2 << 20))
    if released is not None:
        w.need(profile is not None,'G02_PROFILE_BINDING')
        _mount_finance_profile(dirs['cfg'],seat,released,mounts,hashes)
    else:
        hashes['/cfg/seat.json'] = _write(dirs['cfg']/'seat.json', _encode(seat))
        if profile is not None:
            hashes['/cfg/cooperation.json'] = _write(dirs['cfg']/'cooperation.json',_encode(profile.binding(seat)))
    hashes['/turn-config/provider.json'] = _write(dirs['provider']/'provider.json', _encode({'port': model_port}))
    for name, value in (_policy(seat) if profile is None else profile.grants(seat)).items():
        hashes['/de-deployment/'+name] = _write(dirs['deployment']/name, _encode(value))
    if profile is not None:
        for name, data in profile.tables(seat).items():
            w.need(name in DATA,'G02_TABLE');hashes['/de-data/'+name]=_write(dirs['data']/name,data)
    elif seat['employee'] == FINANCE:
        for name, digest in DATA.items():
            data = _read(ROOT/'qa/fixtures/sales-week'/name, 1 << 20)
            w.need(sha256(data).hexdigest() == digest, 'G01_DATA_FIXTURE')
            hashes['/de-data/'+name] = _write(dirs['data']/name, data)
    for name, digest in installed.items():
        placeholder = dirs['runtime']/name
        placeholder.parent.mkdir(parents=True, exist_ok=True)
        for p in placeholder.parents:
            if p == dirs['runtime']:
                break
            p.chmod(0o755)
        # Overlay only the named installed inode; the read-only scaffold has no manifest/profile/config.
        _write(placeholder, b'')
        source, dest = w.STORE/'current'/name, IMAGE+'/'+name
        mounts[source] = dest
        hashes[dest] = digest
    return mounts, hashes


def _command(slot, seat, mounts, hashes, entry='g01-device.mjs'):
    uid = str(UID[seat['employee']])
    base = w.kernel_root()
    tmp = base.index('--tmpfs')
    w.need(base[tmp:tmp+2] == ['--tmpfs','/tmp'], 'G01_A02_SANDBOX')
    base[tmp:tmp+2] = ['--bind',str(slot/'tmp'),'/tmp']
    drop = [arg if not arg.startswith('--reuid=') else '--reuid='+uid for arg in w.DROP]
    # Explicitly traversable scaffold: the supervisor runs with umask 077;
    # implicit bwrap parents would hide the read-only runtime from this UID.
    parents = [v for dest in ('/opt','/opt/weyai-de') for v in ('--perms','0755','--dir',dest)]
    return [*base, *parents, '--setenv','HOME','/state','--setenv','TMPDIR','/tmp',
            '--bind',str(slot/'state'),'/state','--chdir','/state',
            *[v for path,dest in mounts.items() for v in ('--ro-bind',str(path),dest)],
            '--',*drop,'/usr/bin/python3','-IB','-c',_PROBE,_encode(hashes).decode('utf-8'),uid,entry]


def inventory(cfg):
    """Return redacted source/readback evidence for this exact cfg after ready."""
    seat = _seat(cfg['employee'], cfg)
    key = sha256(_encode(seat)).hexdigest()
    w.need(key in _LAST, 'G01_NO_READBACK')
    return deepcopy(_LAST[key])


@contextmanager
def running(employee, cfg, im_port, computer, token, model_port, *, fixture_profile=None, released=None):
    """Run one nonroot Node worker, supply device boot via one stdin frame, then close it."""
    seat = _seat(employee, cfg)
    _scope()
    w.need(type(computer) is str and re.fullmatch(r'comp-[a-z0-9-]{1,80}', computer) and
           type(token) is str and re.fullmatch(r'[!-~]{1,2048}', token) and
           all(type(port) is int and 0 < port < 65536 for port in (im_port, model_port)) and
           im_port != model_port, 'G01_BOOT_INPUT')
    w.need(employee not in _ACTIVE and all(
        seat['group'] == other['cfg']['group'] and seat['employees'] == other['cfg']['employees'] and
        seat['instance'] != other['cfg']['instance'] and computer != other['computer'] and
        im_port == other['im_port'] and model_port != other['model_port'] for other in _ACTIVE.values()),
        'G01_SEAT_COLLISION')
    release, installed = _installed()
    w.need(all(other['release'] == release and other['installed'] == installed for other in _ACTIVE.values()),
           'G01_RUNTIME_DRIFT')
    key = sha256(_encode(seat)).hexdigest()
    with TemporaryDirectory(prefix='g01-seat-', dir='/tmp') as name:
        slot = Path(name)
        mounts, hashes = _layout(slot, seat, model_port, installed,fixture_profile, released) if released is not None else _layout(slot, seat, model_port, installed,fixture_profile)
        cmd = _command(slot, seat, mounts, hashes,'g02-device.mjs' if fixture_profile else 'g01-device.mjs')
        _LAST.pop(key, None)
        with sp.Popen(cmd, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL, close_fds=True,
                      env=w.ENV, bufsize=0, umask=0o022) as p:
            try:
                probe = w.event(p, 'sandbox', 25)
                ns = probe['ns']
                w.need(probe['uid'] == UID[employee] and probe['readback_sha256'] == hashes and
                       all(ns[k] != os.readlink('/proc/self/ns/'+k) for k in ('mnt','pid')) and
                       ns['net'] == os.readlink('/proc/self/ns/net') and all(
                       all(ns[k] != other['ns'][k] for k in ('mnt','pid')) for other in _ACTIVE.values()),
                       'G01_SANDBOX_READBACK')
                p.stdin.write(_encode(dict(im=f'http://127.0.0.1:{im_port}', computer=computer, token=token)) + b'\n')
                p.stdin.close()
                ready = w.event(p, 'ready', 35)
                w.need(ready.get('computer') == computer and ready.get('employee') == employee,
                       'G01_READY_IDENTITY')
                _ACTIVE[employee] = dict(cfg=seat, computer=computer, im_port=im_port, model_port=model_port,
                                         ns=ns, release=release, installed=installed)
                public_hashes = {k: v for k,v in hashes.items() if not k.startswith('/turn-config/')}
                _LAST[key] = dict(evidence='verified-A02-installed-byte-reuse-and-synthetic-seat',
                                  origin_sales_release_sha256=release, employee=employee, instance=seat['instance'],
                                  computer=computer, uid=UID[employee], namespaces=ns,
                                  source_sha256=public_hashes,
                                  readback_sha256={k: probe['readback_sha256'][k] for k in public_hashes},
                                  weekly_grant=(('synthetic-split-group-'+employee) if fixture_profile else ('synthetic-finance-group-only' if employee == FINANCE else 'absent')))
                yield p, ready
            finally:
                _ACTIVE.pop(employee, None)
                if p.poll() is None:
                    p.terminate()
                    try:
                        p.wait(5)
                    except sp.TimeoutExpired:
                        p.kill()
                        p.wait(5)
