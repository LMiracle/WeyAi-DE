"""A-02: real Linux Chrome admin forms -> pinned OpenSSH -> one fresh seat.

Call deploy() from the prepared WSL PID 1; publish_test.py provides a separate
fresh-namespace runner. Return the canonical release body, not an annotated
copy: the approved owner lives at active/manifest.json#config.owner, linked by
body['runtime_manifest'] and body['config_approval'] (also read from SQLite).
"""

from contextlib import ExitStack, closing, contextmanager
from copy import copy
from http.client import HTTPConnection
import importlib.util
import json
import os
from pathlib import Path
import pwd
import re
import resource
import secrets
import select
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess as sp
import sys
import tempfile
import time
import zipfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
PRODUCT = REPO / 'de-server/release'
TRUST = Path('/opt/weyai-de/trusted')
SEAT = Path('/var/lib/weyai-de/seat')
TRACE = Path('/tmp/qa-verbs')  # existing SSH forced-command observer protocol
CHROME = Path('/opt/google/chrome/chrome')
PYTHON = '/usr/bin/python3'
INSTALL_UID, CONTROL_UID, BROWSER_UID, GID = 61121, 61122, 65534, 65534
APPROVER, DEPLOYER = 'a02-publisher-A', 'a02-deployer-A'
REVIEW = '/admin/employees/A-sales/release'
READBACK = '/v1/employees/A-sales/release'
CONFIG_SHA256 = 'd5ad3e64663c032a26111264f9ccbb69fd3ab945339b8ca30276423f97224f44'
ENV = {'PATH': '/usr/sbin:/usr/bin:/bin', 'LANG': 'C.UTF-8', 'HOME': '/tmp',
       'TMPDIR': '/tmp', 'DSH_TELEMETRY_DISABLED': '1', 'CHROME_HEADLESS': '1'}


def require(ok, code):
    if not ok:
        raise RuntimeError(code)


def load_product():
    sys.dont_write_bytecode = True
    if str(PRODUCT) not in sys.path:
        sys.path.insert(0, str(PRODUCT))
    spec = importlib.util.spec_from_file_location('a02_frozen', HERE.parent / 'server-release/run.py')
    frozen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(frozen)  # Reuse frozen input definitions only; no old runner actions.
    return frozen


def isolated():
    require(sys.platform == 'linux' and os.getpid() == 1 and os.geteuid() == 0 and
            socket.gethostname() == 'A-test-linux' and
            [name for _, name in socket.if_nameindex()] == ['lo'], 'A02_PRIVATE_PID1_REQUIRED')
    mounts = [line.split() for line in Path('/proc/self/mountinfo').read_text().splitlines()]
    for path in ('/tmp', '/run', '/opt', '/var/lib'):
        rows = [row for row in mounts if row[4] == path and os.makedev(*map(int, row[2].split(':'))) == Path(path).stat().st_dev]
        require(len(rows) == 1 and rows[0][-3] == 'tmpfs' and (path == '/opt' or 'noswap' in rows[0][-1].split(',')) and
                not any(x.startswith(('shared:', 'master:')) for x in rows[0][6:rows[0].index('-')]),
                'A02_PRIVATE_NOSWAP_TMPFS_REQUIRED:' + path)
    require(any(row[4] == '/opt/google' and 'ro' in row[5].split(',') for row in mounts)
            and CHROME.is_file() and bool(os.statvfs(CHROME).f_flag & os.ST_RDONLY), 'A02_READONLY_LINUX_CHROME_REQUIRED')
    require(any(row[4] == '/etc/passwd' and 'ro' in row[5].split(',') for row in mounts), 'A02_PRIVATE_PASSWD_REQUIRED')
    for uid, name in ((INSTALL_UID, 'deinstall'), (CONTROL_UID, 'decontrol')):
        p = pwd.getpwuid(uid)
        require((p.pw_name, p.pw_gid) == (name, GID), 'A02_QA_ACCOUNT_REQUIRED')
    for path, parent, owner in ((TRUST, Path('/opt'), 0), (SEAT, Path('/var/lib'), INSTALL_UID)):
        st = path.stat()
        require(path.is_dir() and path.resolve() == path and st.st_dev == parent.stat().st_dev and
                st.st_uid == owner and st.st_mode & 0o022 == 0, 'A02_UNSAFE_TARGET_TREE')
    require(not any(SEAT.iterdir()), 'A02_TARGET_NOT_EMPTY')
    # Prevent WSL's piped host crash handler from receiving fixture dumps.
    core = 1 if Path('/proc/sys/kernel/core_pattern').read_bytes().startswith(b'|') else 0
    resource.setrlimit(resource.RLIMIT_CORE, (core, core))


def child_env(home):
    return {**ENV, 'HOME': str(home), 'TMPDIR': str(home), 'XDG_CONFIG_HOME': str(home / 'config'),
            'XDG_CACHE_HOME': str(home / 'cache')}


def child_ids(uid):
    return dict(user=uid, group=GID, extra_groups=[], umask=0o077)


def run(argv, *, uid=None, cwd='/tmp', env=ENV, timeout=20):
    result = sp.run(argv, cwd=cwd, env=env, stdin=sp.DEVNULL, stdout=sp.PIPE,
                    stderr=sp.DEVNULL, timeout=timeout, **({} if uid is None else child_ids(uid)))
    return result.returncode, result.stdout


def successful(argv, *, code, **kwargs):
    status, data = run(argv, **kwargs)
    require(status == 0, f'{code}:{status}')
    return data


def terminate_group(process):
    # Each started service/browser is the leader of a newly created session.
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            break
        if sig == signal.SIGTERM:
            try:
                process.wait(timeout=5)
            except sp.TimeoutExpired:
                pass
    process.wait(timeout=5)


@contextmanager
def managed(argv, *, cwd='/tmp', env=ENV, uid=None, pipes=False):
    with sp.Popen(argv, cwd=cwd, env=env, start_new_session=True,
                  stdin=sp.PIPE if pipes else sp.DEVNULL,
                  stdout=sp.PIPE if pipes else sp.DEVNULL, stderr=sp.DEVNULL,
                  **({} if uid is None else child_ids(uid))) as proc:
        try:
            yield proc
        finally:
            terminate_group(proc)


def send(pipe, obj):
    pipe.write(json.dumps(obj, ensure_ascii=True).encode('ascii') + b'\n')
    pipe.flush()


def packet(pipe):
    line = pipe.readline(8193)
    require(line.endswith(b'\n') and len(line) <= 8192, 'A02_IPC_FRAME')
    return json.loads(line)


def receive(proc, label, timeout):
    require(select.select([proc.stdout], [], [], timeout)[0], 'A02_WAIT:' + label)
    try:
        payload = packet(proc.stdout)
    except (RuntimeError, ValueError):
        raise RuntimeError(f'A02_WORKER_EXIT:{label}:{proc.poll()}') from None
    if isinstance(payload, dict) and 'error' in payload:
        raise RuntimeError(f'A02_WORKER:{label}:{payload["error"]}')
    return payload


def provision(frozen, catalog_dir):
    for src, dst in (
        (PRODUCT / 'ssh_gateway.py', TRUST / 'ssh_gateway.py'),
        (PRODUCT / 'receiver.py', TRUST / 'receiver.py'),
        (HERE.parent / 'ssh-release/observe.py', TRUST / 'observe.py'),
        (REPO / 'de-client/distribution/install.py', TRUST / 'install.py'),
        (REPO / 'de-client/distribution/employee_release.py', TRUST / 'employee_release.py'),
        (frozen.BASE / 'registration/seat.json', TRUST / 'registration.json'),
        (frozen.F.runtime_key, TRUST / 'runtime.der'),
        (frozen.F.employee_key, TRUST / 'employee.der'),
        (frozen.F.runtime, catalog_dir / 'runtime.zip'),
        (frozen.F.employee, catalog_dir / 'employee.zip'),
        (frozen.F.configuration_db, catalog_dir / 'configuration.sqlite'),
    ):
        if dst.exists() or dst.is_symlink():
            require(not dst.is_symlink() and dst.is_file() and dst.stat().st_uid == 0 and
                    dst.stat().st_mode & 0o022 == 0 and frozen.file_hash(src) == frozen.file_hash(dst),
                    'A02_PROVISION_CONFLICT:' + dst.name)
        else:
            with src.open('rb') as source, dst.open('xb') as dest:
                shutil.copyfileobj(source, dest, 1024 * 1024)
            dst.chmod(0o644)
    require(json.loads((TRUST / 'registration.json').read_bytes()) == frozen.T and
            frozen.file_hash(catalog_dir / 'configuration.sqlite') == CONFIG_SHA256, 'A02_FROZEN_REGISTRATION')


def ssh_setup(ctl, admin, authorized):
    host, identity = admin / 'host', ctl / 'identity'
    for path in (host, identity):
        successful(['/usr/bin/ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(path)], code='A02_KEYGEN')
    hostpub = host.with_suffix('.pub')
    key = ' '.join(hostpub.read_text(encoding='ascii').split()[:2])
    pin = successful(['/usr/bin/ssh-keygen', '-lf', str(hostpub)], code='A02_FINGERPRINT').decode().split()[1]
    with authorized.open('xb') as out:
        out.write(b'restrict ' + identity.with_suffix('.pub').read_bytes())
    authorized.chmod(0o644)
    identity.chmod(0o600)
    os.chown(identity, CONTROL_UID, GID)
    port = 22229
    cfg = admin / 'sshd_config'
    pidfile = admin / 'sshd.pid'
    cfg.write_text(f'''AddressFamily inet
ListenAddress 127.0.0.1
Port {port}
PidFile {pidfile}
HostKey {host}
PermitRootLogin no
AllowUsers deinstall
PasswordAuthentication no
KbdInteractiveAuthentication no
UsePAM no
UseDNS no
AuthenticationMethods publickey
AuthorizedKeysFile {authorized}
DisableForwarding yes
PermitTTY no
PermitUserRC no
PermitUserEnvironment no
ForceCommand {PYTHON} -IB {TRUST / 'observe.py'}
''', encoding='ascii')
    successful(['/usr/sbin/sshd', '-t', '-f', str(cfg)], code='A02_SSHD_CONFIG')
    return cfg, pidfile, port, key, pin


def wait_ssh(proc, pidfile):
    end = time.monotonic() + 8
    while time.monotonic() < end:
        require(proc.poll() is None, 'A02_SSHD_EXIT')
        if pidfile.exists():
            require(pidfile.read_text().strip() == str(proc.pid), 'A02_SSHD_PID')
            return
        time.sleep(0.04)
    raise RuntimeError('A02_SSHD_LISTEN')


def wire_verbs():
    lines = TRACE.read_text(encoding='ascii').splitlines()
    require(all(re.fullmatch(r'61121 (probe|upload-runtime|upload-employee|apply|inspect)', line)
                for line in lines), 'A02_UNEXPECTED_SSH_COMMAND')
    return [line.split(' ', 1)[1] for line in lines]


def negative_cases(root, catalog_dir, frozen):
    """Same frozen signed runtime, private registration/archive copies, no live seat writes."""
    folder = root / 'negative'
    folder.mkdir(mode=0o755)
    folder.chmod(0o755)  # PID 1 may have umask 077; the installer UID must reach the copies.
    original = catalog_dir / 'runtime.zip'
    copy_archive, bad_registration, copy_seat = (folder / n for n in ('runtime.zip', 'registration.json', 'seat'))
    frozen_registration = TRUST / 'registration.json'
    bad_registration.write_text(json.dumps({**frozen.T, 'employee': 'A-unassigned'}), encoding='ascii')
    bad_registration.chmod(0o644)
    copy_seat.mkdir(mode=0o700)
    os.chown(copy_seat, INSTALL_UID, GID)

    def rejected(archive, registration, error):
        require(not any(copy_seat.iterdir()) and not any(SEAT.iterdir()), 'A02_NEGATIVE_NOT_PRISTINE')
        code, raw = run([PYTHON, '-IB', str(TRUST / 'install.py'), 'install', str(archive),
                         str(TRUST / 'runtime.der'), str(registration), str(copy_seat)], uid=INSTALL_UID, timeout=90)
        require(code == 2 and json.loads(raw) == {'error': error}, 'A02_NEGATIVE_EXPECTED:' + error)
        require(not any(copy_seat.iterdir()) and not any(SEAT.iterdir()) and not wire_verbs(), 'A02_NEGATIVE_WROTE_TARGET')
        return json.loads(raw)['error']

    wrong_binding = rejected(original, bad_registration, 'BINDING')
    # Keep valid ZIP metadata/CRC and the same signed manifest; flip one byte of its signature.
    with zipfile.ZipFile(original) as clean, zipfile.ZipFile(copy_archive, 'x') as changed:
        for entry in clean.infolist():
            if entry.filename == 'manifest.sig':
                sig = clean.read(entry)
                changed.writestr(copy(entry), bytes([sig[0] ^ 1]) + sig[1:])
            else:
                with clean.open(entry) as source, changed.open(copy(entry), 'w') as dest:
                    shutil.copyfileobj(source, dest, 1024 * 1024)
    copy_archive.chmod(0o644)
    require(frozen.file_hash(original) == frozen.PINS['runtime_sha256'] and
            frozen.file_hash(copy_archive) != frozen.PINS['runtime_sha256'], 'A02_TAMPER_COPY')
    with zipfile.ZipFile(copy_archive) as changed:
        require(changed.read('manifest.sig') == bytes([sig[0] ^ 1]) + sig[1:] and
                frozen.key(json.loads(changed.read('manifest.json'))) == 'cddf6209418dc7a5fa35ca55f81419ca8348fd576fe328772de8fc7015b65d63',
                'A02_TAMPER_NOT_ISOLATED')
    tampered = rejected(copy_archive, frozen_registration, 'SIGNATURE')
    shutil.rmtree(folder)
    return {'wrong_binding': wrong_binding, 'tampered_signature': tampered}


def sql(path, statement, args=()):
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
        return db.execute(statement, args).fetchall()


def approved_config(catalog_dir, body, frozen):
    target = body['target']
    row = sql(catalog_dir / 'configuration.sqlite',
              'SELECT snapshot,digest FROM approved WHERE tenant=? AND employee=? AND revision=?',
              (target['tenant'], target['employee'], body['config_revision']))
    require(len(row) == 1, 'A02_CONFIG_ROW_COUNT')
    config = json.loads(row[0][0])
    require(row[0][1] == body['config_approval'] ==
            frozen.key([1, target['tenant'], target['employee'], body['config_revision'], config]) and
            (config['employee'], config['host'], config['owner']) == ('A-sales', 'A-test-linux', 'A-backup'),
            'A02_CONFIG_OWNER_BINDING')
    return config


def view(port, token):
    with closing(HTTPConnection('127.0.0.1', port, timeout=8)) as conn:
        conn.request('GET', READBACK, headers={'Authorization': 'Bearer ' + token})
        res = conn.getresponse()
        require(res.status == 200, 'A02_JSON_READBACK')
        return json.loads(res.read(16385))


def server(root, port):
    frozen = load_product()
    from admin_web import admin_api
    from catalog import Inputs
    from ledger import Principal
    from ssh_seat import Peer, ssh_control
    req = packet(sys.stdin.buffer)
    catalog_dir, ctl = root / 'catalog', root / 'controller'
    files = Inputs(catalog_dir / 'runtime.zip', catalog_dir / 'employee.zip', TRUST / 'runtime.der',
                   TRUST / 'employee.der', catalog_dir / 'configuration.sqlite')
    peer = Peer('127.0.0.1', port, 'deinstall', req['hostkey'], req['fingerprint'])
    ctrl = ssh_control(ctl / 'ledger.sqlite', files, dict(target=frozen.T, binding=peer.binding, **frozen.PINS),
                       peer, ctl / 'identity')
    roles = {'publisher': Principal('A', APPROVER, 'publisher'), 'deployer': Principal('A', DEPLOYER, 'deployer'),
             'viewer': Principal('A', 'a02-viewer-A', 'viewer'), 'other': Principal('B', 'a02-publisher-B', 'publisher')}
    resolve = {req['tokens'][role]: principal for role, principal in roles.items()}.get
    with admin_api(ctrl, resolve, files.configuration_db) as http:
        handler = http.RequestHandlerClass
        original = handler.do_POST

        def web_only(self):
            if self.path not in (REVIEW + '/approve', REVIEW + '/deploy'):
                return self.resp(405, {'error': 'WEB_ONLY'})  # Test-only: no JSON write surface is exposed.
            return original(self)

        handler.do_POST = web_only
        send(sys.stdout.buffer, {'port': http.server_port, 'uid': os.geteuid()})
        http.serve_forever()


def browser(root, port):
    from playwright.sync_api import expect, sync_playwright
    req = packet(sys.stdin.buffer)
    digest, summaries = req['digest'], req['summaries']
    origin = f'http://127.0.0.1:{port}'
    url = origin + REVIEW
    submitted = []
    home = root / 'browser'

    def label(page, title, value):
        expect(page.get_by_text(title, exact=True).locator('xpath=following-sibling::dd[1]')).to_have_text(str(value))

    def checkpoint(name):
        send(sys.stdout.buffer, {'stage': name})
        require(packet(sys.stdin.buffer) == {'continue': name}, 'A02_BROWSER_CHECKPOINT')

    def click(page, name, action):
        where = url + '/' + action
        with page.expect_response(lambda r: r.url == where and r.request.method == 'POST', timeout=180000) as event:
            page.get_by_role('button', name=name, exact=True).click(timeout=180000)
        response = event.value
        require(response.status == 303 and response.request.header_value('origin') == origin and
                response.request.post_data == 'digest=' + digest, 'A02_NATIVE_FORM:' + action)
        page.wait_for_url(url, timeout=15000)

    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=str(CHROME), headless=True, chromium_sandbox=True,
                               env=child_env(home), args=['--no-proxy-server', '--disable-breakpad',
                               '--disable-crash-reporter', '--disable-background-networking',
                               '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
        with ExitStack() as contexts:
            contexts.callback(b.close)
            pages = {}
            for role, token in req['tokens'].items():
                ctx = b.new_context(extra_http_headers={'Authorization': 'Bearer ' + token})
                contexts.callback(ctx.close)
                ctx.set_default_timeout(10000)
                page = ctx.new_page()
                page.on('request', lambda request: submitted.append(request.url) if request.method == 'POST' else None)
                statuses = []
                page.on('response', lambda response, seen=statuses: seen.append(response.status) if response.url == url else None)
                try:
                    result = page.goto(url, wait_until='domcontentloaded')
                except Exception as ex:
                    net_error = re.search(r'\bnet::ERR_[A-Z_]+\b', str(ex))
                    raise RuntimeError('A02_BROWSER_NAVIGATE:' + role + ':' +
                                       (str(statuses[-1]) if statuses else 'NO_RESPONSE') + ':' +
                                       (net_error[0][5:] if net_error else type(ex).__name__)) from None
                require(result.status == (404 if role == 'other' else 200), 'A02_BROWSER_REVIEW:' + role)
                expect(page.get_by_role('heading', name='员工发布复核')).to_be_visible()
                pages[role] = page
            p, d, v, other = (pages[k] for k in ('publisher', 'deployer', 'viewer', 'other'))
            expect(other.get_by_text('NOT_FOUND', exact=True)).to_be_visible()
            for page in (d, v, other):
                expect(page.get_by_role('button')).to_have_count(0)
            for title, value in [('企业 / 员工', 'A / A-sales'), ('登记主机', 'A-test-linux'),
                                 ('负责人', 'A-manager → A-backup'), ('发布批准人', '尚未批准'),
                                 ('部署结果', '尚未部署')]:
                label(p, title, value)
            p.get_by_text('查看发布摘要与包标识', exact=True).click()
            for title, value in summaries.items():
                label(p, title, value)
            checkpoint('unapproved')
            click(p, '批准此发布', 'approve')
            label(p, '发布批准人', APPROVER)
            label(p, '部署结果', '尚未部署')
            d.reload(wait_until='domcontentloaded')
            label(d, '发布批准人', APPROVER)
            expect(d.get_by_role('button', name='部署到登记主机')).to_be_enabled()
            checkpoint('approved_uninstalled')
            click(d, '部署到登记主机', 'deploy')
            label(d, '部署结果', '已核实安装')
            label(d, '目标核实版本', req['version'])
            label(d, 'IM 在线状态', '未经在线核实')
            v.reload(wait_until='domcontentloaded')
            label(v, '部署结果', '已核实安装')
            expect(v.get_by_role('button')).to_have_count(0)
            require(submitted == [url + '/approve', url + '/deploy'], 'A02_FORM_REQUEST_COUNT')
            require('HeadlessChrome/' in d.evaluate('navigator.userAgent') and
                    d.evaluate('navigator.platform') == 'Linux x86_64', 'A02_NOT_LINUX_CHROME')
    send(sys.stdout.buffer, {'stage': 'installed', 'uid': os.geteuid(), 'chrome_version': b.version})


def independently_installed(digest, body, config, frozen):
    current = SEAT / 'current'
    installed = current / 'release.json'
    require(frozen.file_hash(installed) == digest and json.loads(installed.read_bytes()) == body,
            'A02_INSTALLED_RELEASE')
    expected = {'current/release.json': digest, 'runtime.zip': body['runtime_sha256'],
                'employee.zip': body['employee_sha256']}
    for kind, dirname in (('runtime', 'active'), ('employee', 'app')):
        base = current / dirname
        with zipfile.ZipFile(SEAT / (kind + '.zip')) as archive:
            for name in ('manifest.json', 'manifest.sig'):
                require((base / name).read_bytes() == archive.read(name), 'A02_INSTALLED_METADATA')
        expected.update({f'current/{dirname}/{name}': h for name, h in body[kind + '_files'].items()})
        expected[f'current/{dirname}/manifest.json'] = body[kind + '_manifest']
        expected[f'current/{dirname}/manifest.sig'] = frozen.file_hash(base / 'manifest.sig')

    def fail_walk(ex):
        raise ex

    observed, directories = {}, set()
    for directory, children, names in os.walk(SEAT, onerror=fail_walk):
        for name in children + names:
            path = Path(directory) / name
            attrs = path.lstat()
            require(attrs.st_uid == INSTALL_UID and attrs.st_gid == GID and
                    attrs.st_mode & 0o022 == 0, 'A02_INSTALLED_OWNERSHIP')
            rel = path.relative_to(SEAT).as_posix()
            if name in children:
                require(stat.S_ISDIR(attrs.st_mode), 'A02_INSTALLED_DIRECTORY')
                directories.add(rel)
            else:
                require(stat.S_ISREG(attrs.st_mode), 'A02_INSTALLED_FILE')
                observed[rel] = frozen.file_hash(path)
    require(observed == expected and directories == {p.as_posix() for name in expected for p in Path(name).parents
                                                     if p != Path('.')}, 'A02_INSTALLED_INVENTORY')
    manifest = json.loads((current / 'active/manifest.json').read_bytes())
    require(manifest['config'] == config and manifest['config_approval'] == body['config_approval'],
            'A02_INSTALLED_CONFIG_OWNER')
    version = successful([str(current / 'active/deepseek-harness-sdk-runtime-linux-x64'), '--version'],
                         uid=INSTALL_UID, code='A02_INSTALLED_CLI').decode('utf-8').strip()
    require(version == body['cli_version'], 'A02_INSTALLED_CLI_VERSION')
    return version


def live_pids():
    result = set()
    for p in Path('/proc').iterdir():
        if p.name.isdecimal():
            try:
                if (p / 'stat').read_text().rsplit(') ', 1)[1].split()[0] != 'Z':
                    result.add(int(p.name))
            except (FileNotFoundError, ProcessLookupError):
                pass
    return result


def deploy():
    """Return (digest, canonical release body, redacted evidence); leave SEAT/current intact."""
    isolated()
    frozen = load_product()
    baseline = live_pids()
    authorized = TRUST / 'a02_authorized'
    require(not authorized.exists() and not authorized.is_symlink(), 'A02_AUTH_EXISTS')
    with ExitStack() as cleanup:
        root = Path(cleanup.enter_context(tempfile.TemporaryDirectory(prefix='weyai-a02-publish-', dir='/tmp')))
        root.chmod(0o711)
        admin, ctl, catalog_dir, home = (root / n for n in ('server', 'controller', 'catalog', 'browser'))
        for d in (admin, ctl, catalog_dir, home):
            d.mkdir(mode=0o700)
        os.chown(ctl, CONTROL_UID, GID)
        os.chown(home, BROWSER_UID, GID)
        catalog_dir.chmod(0o755)
        with TRACE.open('xb'):
            pass
        cleanup.callback(TRACE.unlink)
        os.chown(TRACE, 0, GID)
        TRACE.chmod(0o620)
        provision(frozen, catalog_dir)
        denied = negative_cases(root, catalog_dir, frozen)
        cleanup.callback(authorized.unlink, missing_ok=True)
        cfg, pidfile, ssh_port, pub, fp = ssh_setup(ctl, admin, authorized)
        sshd = cleanup.enter_context(managed(['/usr/sbin/sshd', '-D', '-e', '-f', str(cfg)]))
        wait_ssh(sshd, pidfile)
        base = [PYTHON, '-IB', str(HERE / 'publish.py')]
        ctrl = cleanup.enter_context(managed(base + ['server', str(root), str(ssh_port)], uid=CONTROL_UID,
                                             cwd=ctl, env=child_env(ctl), pipes=True))
        tokens = {name: secrets.token_urlsafe(32) for name in ('publisher', 'deployer', 'viewer', 'other')}
        send(ctrl.stdin, {'hostkey': pub, 'fingerprint': fp, 'tokens': tokens})
        start = receive(ctrl, 'server', 40)
        require(start['uid'] == CONTROL_UID, 'A02_CONTROLLER_UID')
        port = start['port']
        require(type(port) is int and 0 < port < 65536, 'A02_CONTROLLER_PORT')
        staged = view(port, tokens['publisher'])
        digest, body = staged['digest'], staged['release']
        require(frozen.key(body) == digest and body['target'] == frozen.T and body['binding'].startswith('ssh-ed25519:'),
                'A02_STAGED_CANDIDATE')
        config = approved_config(catalog_dir, body, frozen)
        db = ctl / 'ledger.sqlite'

        def head():
            return sql(db, 'SELECT org,employee,digest,body,approver,phase,facts FROM heads')

        def journal():
            return sql(db, 'SELECT org,employee,digest,event,actor FROM journal ORDER BY id')

        def pristine(phase):
            require(not any(SEAT.iterdir()) and not wire_verbs(), 'A02_TARGET_WRITTEN:' + phase)

        scope = ('A', 'A-sales', digest)
        base_head = (*scope, frozen.canon(body))
        staged_row = (*scope, 'staged', 'catalog')
        approved_row = (*scope, 'approved', APPROVER)
        require(staged['approved_by'] is staged['last_receipt'] is staged['deployment'] is None and
                head() == [(*base_head, None, None, None)] and journal() == [staged_row], 'A02_UNAPPROVED_SQL')
        pristine('before_browser')
        pw = cleanup.enter_context(managed(base + ['browser', str(root), str(port)], uid=BROWSER_UID,
                                           cwd=home, env=child_env(home), pipes=True))
        send(pw.stdin, {'tokens': tokens, 'digest': digest, 'version': body['cli_version'], 'summaries': {
            '候选发布': digest, '目标绑定': body['binding'], '配置审批': body['config_approval'],
            '运行时包': body['runtime_sha256'], '员工包': body['employee_sha256']}})
        require(receive(pw, 'unapproved', 40) == {'stage': 'unapproved'}, 'A02_BROWSER_UNAPPROVED')
        pristine('before_approve')
        send(pw.stdin, {'continue': 'unapproved'})
        require(receive(pw, 'approved_uninstalled', 40) == {'stage': 'approved_uninstalled'}, 'A02_BROWSER_APPROVAL')
        pristine('after_approve')
        require(head() == [(*base_head, APPROVER, None, None)] and journal() == [staged_row, approved_row] and
                view(port, tokens['viewer']) == {**staged, 'approved_by': APPROVER}, 'A02_APPROVED_UNINSTALLED_SQL')
        send(pw.stdin, {'continue': 'approved_uninstalled'})
        done = receive(pw, 'installed', 210)
        require(done['stage'] == 'installed' and done['uid'] == BROWSER_UID and
                re.fullmatch(r'\d+(?:\.\d+){3}', done['chrome_version']) and pw.wait(timeout=8) == 0,
                'A02_BROWSER_EXIT')
        verbs = wire_verbs()
        require(verbs == ['probe', 'upload-runtime', 'upload-employee', 'apply', 'inspect'], 'A02_SSH_SEQUENCE')
        actual = independently_installed(digest, body, config, frozen)
        receipt = view(port, tokens['viewer'])
        facts = receipt['last_receipt']
        require(receipt == {**staged, 'approved_by': APPROVER, 'deployment': 'installed_verified',
                            'last_receipt': facts} and facts['release'] == digest and facts['cli_version'] == actual
                and facts['im_online'] is None and facts['target'] == frozen.T and
                all(facts[k] == body[k] for k in ('config_approval', 'binding', 'route', 'runtime_sha256',
                    'employee_sha256', 'runtime_manifest', 'employee_manifest', 'runtime_files', 'employee_files')),
                'A02_INSTALL_RECEIPT')
        require(head() == [(*base_head, APPROVER, 'installed_verified', frozen.canon(facts))] and
                journal() == [staged_row, approved_row, (*scope, 'dispatch_reserved', DEPLOYER),
                              (*scope, 'installed_verified', DEPLOYER)] and
                sql(db, 'SELECT org,employee,target,binding FROM hosts') ==
                [('A', 'A-sales', frozen.canon(frozen.T), body['binding'])], 'A02_FINAL_SQL')
        for k, path in (('runtime_sha256', frozen.F.runtime), ('employee_sha256', frozen.F.employee),
                        ('runtime_root', frozen.F.runtime_key), ('employee_root', frozen.F.employee_key)):
            require(frozen.file_hash(path) == body[k], 'A02_FROZEN_DRIFT:' + k)
        require(frozen.file_hash(frozen.F.configuration_db) == CONFIG_SHA256, 'A02_FROZEN_CONFIG_DRIFT')
    deadline = time.monotonic() + 5
    while live_pids() - baseline and time.monotonic() < deadline:
        time.sleep(0.04)
    require(not (live_pids() - baseline) and not root.exists() and not authorized.exists() and not TRACE.exists(),
            'A02_CLEANUP')
    require((SEAT / 'current').is_dir(), 'A02_CURRENT_NOT_RETAINED')
    return digest, body, dict(
        status='PASS_A02_WEB_SSH_INSTALL', scope='WSL private namespaces, loopback only', release=digest,
        cli_version=actual, apply_count=verbs.count('apply'), approval_digest=approved_row[2],
        installed_digest=facts['release'], config_owner=config['owner'], config_owner_employee=body['target']['employee'],
        config_owner_path='current/active/manifest.json#config.owner', config_approval=body['config_approval'],
        chrome_version=done['chrome_version'], browser_uid=done['uid'], deployment=receipt['deployment'],
        im_online=None, denied=denied, ssh_verbs=verbs,
        checks=dict(empty_before_approval=True, approved_uninstalled=True, native_browser_forms=True,
                    separate_company_roles=True, pinned_openssh=True, installed_payloads=True,
                    approved_config_owner=True, sqlite=True, frozen_inputs_unchanged=True,
                    negative_targets_empty=True, processes_and_keys_cleaned=True, current_retained=True))


def worker(mode, root, port):
    expected_uid = {'server': CONTROL_UID, 'browser': BROWSER_UID}[mode]
    require(os.geteuid() == expected_uid and socket.gethostname() == 'A-test-linux' and
            [name for _, name in socket.if_nameindex()] == ['lo'] and root.parent == Path('/tmp') and
            root.name.startswith('weyai-a02-publish-'), 'A02_CHILD_ISOLATION')
    {'server': server, 'browser': browser}[mode](root, port)


if __name__ == '__main__':
    if not sys.argv[1:]:
        print(json.dumps(deploy()[2], sort_keys=True))
    else:
        try:
            _, mode, root, port = sys.argv
            worker(mode, Path(root), int(port))
        except Exception as ex:
            # Do not return browser/API exceptions with request headers, payloads or key paths.
            tag = str(ex) if type(ex) is RuntimeError and re.fullmatch(r'A02_[A-Za-z0-9_:-]+', str(ex)) else type(ex).__name__
            tag_line = 0
            frame = ex.__traceback__
            while frame:
                if frame.tb_frame.f_code.co_filename == str(HERE / 'publish.py'):
                    tag_line = frame.tb_lineno
                frame = frame.tb_next
            net_error = re.search(r'\bnet::ERR_[A-Z_]+\b', str(ex))
            send(sys.stdout.buffer, {'error': f'{tag}:line{tag_line}' + (':' + net_error[0] if net_error else '')})
            sys.exit(2)
