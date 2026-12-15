"""Fresh-process target observer and offline reader of the sealed local acceptance evidence."""
import argparse
import base64
import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
EVIDENCE = ROOT/'qa/evidence'
SCENARIO = 'qa/validation/seat-boot-delivery/scenario.py'
NAMESPACES = ('mnt', 'uts', 'net', 'pid')
PASS = 'PASS_LOCAL_ISOLATED_SEAT_BOOT_DELIVERY'
PREFLIGHT = 'PASS_ISOLATION_DPKG_PREFLIGHT_ONLY'
WORKER, SOCKET, LINK = 'weyai-de-worker.service', 'weyai-de-im-link.socket', 'weyai-de-im-link.service'
UNITS = '/usr/lib/systemd/system/'
PREP = 'weyai-de-seat-network.service'
SOURCE = 'de-client/transport/seat-boot/'
FILES = {
    '/usr/libexec/weyai-de-seat/prepare.py': ('prepare.py', 0o755),
    UNITS+PREP: (PREP, 0o644),
    UNITS+WORKER+'.d/20-seat-network.conf': ('worker.conf', 0o644),
    UNITS+SOCKET+'.d/20-seat-network.conf': ('socket.conf', 0o644),
    UNITS+LINK+'.d/20-seat-network.conf': ('link.conf', 0o644),
}
LINKS = {
    '/etc/systemd/system/multi-user.target.wants/'+WORKER: UNITS+WORKER,
    '/etc/systemd/system/sockets.target.wants/'+SOCKET: UNITS+SOCKET,
}
APPROVAL = '/etc/weyai-de/approval.json'
BASE = '/var/lib/weyai-de-host/current/release.json'
MACHINE = '/etc/machine-id'
MARKERS = (APPROVAL, BASE, MACHINE, *(UNITS+u for u in (WORKER, SOCKET, LINK)))
RUNTIME = ('/run/systemd/private', '/run/dbus/system_bus_socket', '/run/netns/weyai-de', '/run/netns/weyai-de-im-egress',
           '/var/lib/weyai-de-worker/origins.sqlite', '/etc/weyai-de/employee.boot.jsonl',
           '/etc/weyai-de/seat-network.json', '/etc/weyai-de/im-link.json', '/etc/weyai-de/im-link-ca.pem')
PACKAGES = {
    'weyai-de-worker-host': ('qa/evidence/verify13-hostpkg-4283cfdc96fe931a/weyai-de-worker-host_0.1.0~pilot1-1_amd64.deb',
                             'b96818d2d4400b87db7c7a9b20bc226a777ab9e3297d05b0c94c95d9f89398bf'),
    'weyai-de-im-link': ('de-client/dist/pilot1/weyai-de-im-link_0.1.0~pilot1-1_amd64.deb',
                         '1e9ef4d181ce159f49b64537f4bf216eca0008fb75a11e8b0e7ee8bf3e45e6ca'),
}
DPKG_STATUS = 'install ok installed|0.1.0~pilot1-1|amd64'
ZIP = 'de-client/dist/pilot1/weyai-de-seat-boot_0.1.0-pilot1.zip'
REVIEW = 'qa/evidence/verify13-server-release-d5260fe4235df04d/review.json'
URL = '/v1/employees/A-sales/release'
# name, role/scope (never save credentials), HTTP method, suffix, request digest alias, result
CALLS = (
    ('review', 'viewer-A', 'GET', '', None, 200),
    ('cross-review', 'viewer-B', 'GET', '', None, 404),
    ('cross-approve', 'publisher-B', 'POST', '/approve', 'component', 404),
    ('cross-deploy', 'deployer-B', 'POST', '/deploy', 'component', 404),
    ('unapproved', 'deployer-A', 'POST', '/deploy', 'component', 409),
    ('stale-approve', 'publisher-A', 'POST', '/approve', 'base', 409),
    ('approve', 'publisher-A', 'POST', '/approve', 'component', 200),
    ('stale-deploy', 'deployer-A', 'POST', '/deploy', 'base', 409),
    ('deploy', 'deployer-A', 'POST', '/deploy', 'component', 200),
    ('repeat', 'deployer-A', 'POST', '/deploy', 'component', 200),
    ('readback', 'viewer-A', 'GET', '', None, 200),
)
ERRORS = {'cross-review': 'NOT_FOUND', 'cross-approve': 'NOT_FOUND', 'cross-deploy': 'NOT_FOUND',
          'unapproved': 'NOT_APPROVED', 'stale-approve': 'STALE', 'stale-deploy': 'STALE'}
ENV = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C.UTF-8', 'LC_ALL': 'C', 'HOME': '/root', 'SYSTEMD_OFFLINE': '1'}


def need(ok, code):
    if not ok:
        raise RuntimeError(code)


def canon(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def fingerprint(path):
    s = path.stat()
    return {'sha256': digest(path), 'size': s.st_size, 'mtime_ns': s.st_mtime_ns}


def inventory(mode):
    paths = {SCENARIO, *(f'qa/validation/seat-boot-delivery/{p}' for p in ('verify.py', 'run.py', 'README.md')),
             'qa/validation/host-package/isolated.py', 'de-client/service/packaging/build_host.py',
             *[rel for rel, _ in PACKAGES.values()], REVIEW}
    if mode == 'delivery':
        paths.update({ZIP, *[SOURCE+n for n, _ in FILES.values()],
                      *['de-server/release/'+p for p in ('control.py','seat_boot_delivery.py','ledger.py','presence.py')]})
    result = {p: fingerprint(ROOT/p) for p in sorted(paths)}
    need(all(result[rel]['sha256'] == pin for rel, pin in PACKAGES.values()), 'FROZEN_DEB_SHA256')
    return result


def file_state(path, with_bytes=False):
    try:
        s = path.lstat()
    except FileNotFoundError:
        return None
    r = {'uid': s.st_uid, 'gid': s.st_gid, 'mode': stat.S_IMODE(s.st_mode), 'inode': s.st_ino,
         'mtime_ns': s.st_mtime_ns, 'size': s.st_size}
    if stat.S_ISLNK(s.st_mode):
        r.update(kind='symlink', target=os.readlink(path))
    elif stat.S_ISREG(s.st_mode):
        raw = path.read_bytes()
        r.update(kind='file', sha256=sha(raw))
        if with_bytes:
            r['base64'] = base64.b64encode(raw).decode('ascii')
    else:
        r['kind'] = 'other'
    return r


def live_snapshot(include_bytes):
    # Run only as a fresh process of the private PID 1, with one fixed disposable root.
    root = Path('/tmp/root')
    s = root.lstat()
    need(sys.platform == 'linux' and os.geteuid() == 0 and os.getppid() == 1 and
         s.st_uid == s.st_gid == 0 and stat.S_ISDIR(s.st_mode) and stat.S_IMODE(s.st_mode) & 0o022 == 0 and
         subprocess.check_output(['/usr/bin/stat', '-f', '-c', '%T', root], env=ENV, timeout=5).strip() == b'tmpfs',
         'NOT_PRIVATE_TARGET_OBSERVER')
    read = lambda p: root/p.lstrip('/')
    units = {}
    for unit in (WORKER, SOCKET):
        cmd = ['/usr/bin/systemctl', '--root=/tmp/root', 'is-enabled', unit]
        p = subprocess.run(cmd, env=ENV, capture_output=True, timeout=8)
        units[unit] = {'argv': cmd, 'exit': p.returncode, 'stdout': p.stdout.decode(), 'stderr': p.stderr.decode()}
    return {'files': {p: file_state(read(p), include_bytes) for p in FILES},
            'links': {p: file_state(read(p)) for p in LINKS},
            'markers': {p: file_state(read(p)) for p in MARKERS}, 'units': units,
            'runtime_paths': {p: os.path.lexists(read(p)) for p in RUNTIME}}


def expected_files():
    # Independent of the production ZIP reader, including the two byte-identical drop-ins.
    result = {}
    with zipfile.ZipFile(ROOT/ZIP) as z:
        names = z.namelist()
        need(len(names)==len(FILES) and set(names)=={n for n,_ in FILES.values()}, 'ZIP_MEMBERS')
        for p,(name,mode) in FILES.items():
            source = (ROOT/(SOURCE+name)).read_bytes().replace(b'\r\n', b'\n')
            need(z.read(name)==source, 'ZIP_PAYLOAD: '+p)
            result[p] = {'sha256':sha(source),'mode':mode}
    return result


def live_ledger():
    path = Path('/tmp/boot-delivery.sqlite')
    s = path.lstat()
    need(sys.platform=='linux' and os.getppid()==1 and os.geteuid()==0 and s.st_uid==0 and stat.S_ISREG(s.st_mode) and
         subprocess.check_output(['/usr/bin/stat','-f','-c','%T',path],env=ENV,timeout=5).strip()==b'tmpfs', 'NOT_PRIVATE_LEDGER')
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
        return {'heads': db.execute('SELECT org,employee,digest,body,approver,phase,facts FROM heads').fetchall(),
                'journal': db.execute('SELECT org,employee,digest,actor,event FROM journal ORDER BY id').fetchall(),
                'integrity': db.execute('PRAGMA quick_check').fetchall()}


def check_snapshot(state, enabled, expected=None):
    need(set(state['files']) == set(FILES) and set(state['links']) == set(LINKS) and
         set(state['markers']) == set(MARKERS) and state['runtime_paths'] == dict.fromkeys(RUNTIME, False), 'TARGET_LAYOUT')
    status = 'enabled' if enabled else 'disabled'
    need(state['units'] == {unit: {'argv': ['/usr/bin/systemctl','--root=/tmp/root','is-enabled',unit],
                                    'exit': 0 if enabled else 1, 'stdout': status+'\n','stderr': ''}
                           for unit in (WORKER, SOCKET)}, 'OFFLINE_ENABLEMENT')
    if not enabled:
        need(state['files'] == dict.fromkeys(FILES) and state['links'] == dict.fromkeys(LINKS), 'PRODUCT_ALREADY_PRESENT')
        return
    for p, rec in state['files'].items():
        need(rec['kind']=='file' and rec['uid']==rec['gid']==0 and rec['mode']==expected[p]['mode'] and
             rec['sha256']==expected[p]['sha256'] and rec['mtime_ns']>0 and rec['inode']>0, 'FILE: '+p)
    for p, rec in state['links'].items():
        need(rec['kind']=='symlink' and rec['uid']==rec['gid']==0 and rec['target']==LINKS[p] and
             rec['mtime_ns']>0 and rec['inode']>0, 'LINK: '+p)


def validate(rows, report):
    mode = report['mode']
    need(mode in ('delivery', 'preflight'), 'MODE')
    tail = [part for _ in CALLS for part in ('http','target')]+['ledger','final-target'] if mode == 'delivery' else []
    stages = ['isolated', 'packages', 'registration', 'initial-target', *tail, 'complete']
    need([r['stage'] for r in rows] == stages, 'EVENT_SEQUENCE')
    iso, packages, reg, initial, *tail, done = [r['data'] for r in rows]
    need(iso['pid']==1 and iso['uid']==0 and iso['root']=={'path':'/tmp/root','filesystem':'tmpfs','uid':0,'gid':0,'mode':0o755} and
         iso['mount_private'] and iso['repo_readonly'] and iso['interfaces']==['lo'] and iso['ipv4_routes']==iso['ipv6_routes']==[] and
         set(iso['namespaces']) == set(NAMESPACES) and all(iso['namespaces'][k] != report['host_before']['namespaces'][k] for k in NAMESPACES),
         'ISOLATION')
    need(set(packages)==set(PACKAGES), 'BASE_PACKAGES')
    for name, pkg in packages.items():
        rel, pin = PACKAGES[name]
        need(pkg['sha256']==pkg['target_sha256']==report['inputs_before'][rel]['sha256']==pin and pkg['pre_install_exit']==1 and
             pkg['dpkg_status']==DPKG_STATUS and pkg['dpkg_verify']=='', 'DPKG: '+name)
    digest0 = sha(reg['base_release'].encode('utf-8'))
    binding, target, machine = reg['binding'], reg['target'], reg['machine_id']
    nonce = report['id'].removeprefix('verify13-seatdelivery-')
    need(target == {'tenant':'A','employee':'A-sales','host':'qa-seat-'+nonce,'instance':'inst-'+nonce,'im':'im-'+nonce} and
         iso['hostname']==target['host'] and re.fullmatch('ssh-ed25519:[0-9a-f]{64}', binding) and
         re.fullmatch('[0-9a-f]{32}', machine), 'INDEPENDENT_REGISTRATION')
    release = json.loads((ROOT/REVIEW).read_bytes())['release']
    release.update(target=target, binding=binding)
    approval = {'release':digest0,'target':target,'binding':binding}
    need(digest0 == reg['base_digest'] and canon(release)==reg['base_release'].encode() and
         canon(approval)==reg['approval'].encode(), 'BASE_APPROVAL')
    check_snapshot(initial, False)
    for path, raw in {BASE: reg['base_release'].encode(), APPROVAL: reg['approval'].encode(), MACHINE: (machine+'\n').encode()}.items():
        rec = initial['markers'][path]
        need(rec['kind']=='file' and rec['uid']==rec['gid']==0 and rec['sha256']==sha(raw) and rec['size']==len(raw) and
             (path!=APPROVAL or rec['mode']==0o600), 'REGISTRATION_MODE_OR_HASH: '+path)
    expected_status = PASS if mode == 'delivery' else PREFLIGHT
    need(done == {'status':expected_status,'tracked_processes':{'1':'python3'},'service_manager_started':False,
                  'interfaces':['lo'],'ipv4_routes':[],'ipv6_routes':[]}, 'TEARDOWN_AND_SCOPE')
    if mode == 'preflight':
        return {'status': PREFLIGHT, 'dpkg': list(packages), 'delivery_exercised': False}

    expected = expected_files()
    archive = report['inputs_before'][ZIP]['sha256']
    release = {'format':'de-offline-boot-files/1','machine_id':machine,'base_release':digest0,
               'binding':binding,'target':target,'archive_sha256':archive,
               'files':{p:{'sha256':r['sha256'],'mode':format(r['mode'],'04o')} for p,r in expected.items()},
               'enable_on_boot':[WORKER,SOCKET]}
    approved = delivered = None
    for i, (case, principal, method, suffix, alias, rc) in enumerate(CALLS):
        wire, observed = tail[2*i:2*i+2]
        need(wire['case']==observed['case']==case and wire['method']==method and wire['path']==URL+suffix and
             wire['principal']==principal and wire['status']==rc and wire['peer']=='127.0.0.1' and
             wire['content_type']=='application/json; charset=utf-8' and wire['cache_control']=='no-store', 'HTTP: '+case)
        body = json.loads(wire['response'])
        if i == 0:
            review = body
            component = review['digest']
            need(set(review)=={'digest','release','approved_by','deployment','last_receipt'} and
                 re.fullmatch('[a-f0-9]{64}', component) and component!=digest0 and review['release']==release and
                 sha(canon(release))==component and
                 review['approved_by'] is review['deployment'] is review['last_receipt'] is None, 'DISCOVERY')
        wanted_body = None if alias is None else canon({'digest':component if alias=='component' else digest0}).decode()
        need(wire['request']==wanted_body, 'REQUEST_DIGEST: '+case)
        state = observed['snapshot']
        if case in ERRORS:
            need(body=={'error':ERRORS[case]}, 'REFUSAL: '+case)
        elif case=='approve':
            approved = dict(review, approved_by='qa-publisher-A')
            need(body==approved, 'APPROVAL')
        elif case=='deploy':
            delivered = body
            facts = {'release':component,'base_release':digest0,'machine_id':machine,'target':target,'archive_sha256':archive,
                     'files':{p:r['sha256'] for p,r in expected.items()},'links':LINKS,
                     'enabled':dict.fromkeys((WORKER,SOCKET),'enabled'),'im_online':None}
            need(body==dict(approved, deployment='boot_files_verified', last_receipt=facts), 'DEPLOYMENT_RECEIPT')
            installed = state
        elif case in ('repeat', 'readback'):
            need(body==delivered, 'RECEIPT_STABILITY: '+case)
        if delivered is None:
            need(state==initial, 'PREDEPLOY_TARGET_CHANGED: '+case)
        else:
            check_snapshot(state, True, expected)
            need(state['markers']==initial['markers'], 'BASE_LAYER_CHANGED: '+case)
            need(state==installed, 'REPLAY_TARGET_CHANGED: '+case)
    ledger, final = tail[-2:]
    need(ledger=={'heads':[['A','A-sales',component,canon(release).decode(),'qa-publisher-A','boot_files_verified',canon(facts).decode()]],
                  'journal':[['A','A-sales',component,a,e] for a,e in (('catalog','staged'),('qa-publisher-A','approved'),
                                      ('qa-deployer-A','dispatch_reserved'),('qa-deployer-A','boot_files_verified'))],
                  'integrity':[['ok']]}, 'PERSISTED_LEDGER_AND_SINGLE_DISPATCH')
    for p, rec in final['files'].items():
        raw = base64.b64decode(rec.pop('base64'), validate=True)
        need(sha(raw)==expected[p]['sha256'] and len(raw)==rec['size'], 'RETAINED_PAYLOAD: '+p)
    need(final==installed, 'FINAL_TARGET_CHANGED')
    return {'status': PASS, 'component_digest': component, 'archive_sha256':report['inputs_before'][ZIP]['sha256'],
            'files':len(FILES), 'enablement_links':len(LINKS), 'http_exchanges':len(CALLS), 'deployment':delivered['deployment']}


def readback(directory):
    directory = directory.resolve()
    report = json.loads((directory/'receipt.json').read_bytes())
    need(directory.parent == EVIDENCE and directory.name==report['id'] and
         re.fullmatch(r'verify13-seatdelivery-[a-f0-9]{16}', directory.name), 'EVIDENCE_DIRECTORY')
    raw = (directory/'events.jsonl').read_bytes()
    need(report['exit']==0 and not report['errors'] and report['host_before']==report['host_after'] and
         report['inputs_before']==report['inputs_after']==inventory(report['mode']) and
         report['events_sha256']==sha(raw) and report['stderr_sha256']==digest(directory/'stderr.log'), 'RECEIPT_SEAL')
    outcome = validate([json.loads(line) for line in raw.splitlines()], report)
    need(report['status']==outcome['status'] and report['outcome']==outcome, 'RECEIPT_STATUS')
    return outcome


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('receipt', type=Path, nargs='?')
    parser.add_argument('--live', choices=['metadata','bytes'])
    parser.add_argument('--ledger', action='store_true')
    args = parser.parse_args()
    if args.live or args.ledger:
        need(args.receipt is None, 'MODE')
        print(json.dumps(live_ledger() if args.ledger else live_snapshot(args.live=='bytes'), sort_keys=True))
    else:
        need(args.receipt is not None, 'RECEIPT_REQUIRED')
        print(json.dumps(readback(args.receipt), sort_keys=True))
