"""Product supervisor for the installed sales demo employee in the private Linux seat.

The host provisions a dedicated Cumora device, passes only one boot frame, and
observes public lifecycle/counter events. It never reads or sends chat messages.
"""
from contextlib import closing, contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import socket
import subprocess as sp
import sys
import threading
import time

MODE = 'scripted-loopback'  # no external model or actual model inference
IMAGE = Path('/var/lib/weyai-de-host/current')
EMPLOYEE = '/opt/weyai-de/demo/employee.py'
ENV = dict(PATH='/usr/bin:/bin', LANG='C.UTF-8', HOME='/tmp')
CODE = re.compile(r'[A-Z][A-Z0-9_]{0,70}')
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}')


def need(ok, code):
    if not ok:
        raise RuntimeError(code)


def api(port, method, endpoint, token=None, payload=None, expected=(200,)):
    headers = {'X-Company-Id': 'A'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    body = None
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        body = json.dumps(payload).encode()
    with closing(HTTPConnection('127.0.0.1', port, timeout=8)) as conn:
        conn.request(method, endpoint, body, headers)
        res = conn.getresponse()
        need(res.status in expected, 'DEVICE_HTTP_'+str(res.status))
        raw = res.read((1 << 20) + 1)
        need(len(raw) <= 1 << 20, 'DEVICE_FRAME')
        return json.loads(raw)


@contextmanager
def device(im, target):
    port = im.port
    pairing = api(port, 'POST', '/api/computers', im.owner, {}, expected=(201,))['code']
    paired = api(port, 'POST', '/api/computers/pair', payload={'code': pairing, 'hostName': target['host'], 'engines': ['claude']}, expected=(200,201))
    computer = paired['computerId']
    need(type(computer) is str and re.fullmatch(r'comp-[a-z0-9-]{1,80}', computer), 'DEVICE_ID')
    endpoint = '/api/computers/' + computer
    try:
        credential = paired['deviceToken']
        need(paired['companyId'] == target['tenant'] == 'A' and type(credential) is str and
             0 < len(credential) <= 2048, 'DEVICE_PAIR')
        # Cumora's free-tier pair adopts unassigned employees before it returns.
        # Accept only a vacant device or one already holding our exact employee.
        enrolled = api(port, 'GET', '/api/computers/me/agents', credential)
        need(isinstance(enrolled, list) and [row.get('id') for row in enrolled] in ([], [target['employee']]), 'DEVICE_NOT_EXCLUSIVE')
        need(api(port, 'POST', '/api/agents/A-sales/computer', im.owner,
                 {'computerId': computer, 'engine': 'claude'})['ok'] is True, 'DEVICE_ASSIGN')
        assigned = api(port, 'GET', '/api/computers/me/agents', credential)
        need(type(assigned) is list and [row['id'] for row in assigned] == ['A-sales'], 'DEVICE_ASSIGN_READBACK')
        yield computer, credential
    finally:
        need(api(port, 'DELETE', endpoint, im.owner)['ok'] is True, 'DEVICE_REVOKE')
        roster = api(port, 'GET', '/api/computers', im.owner)
        need(type(roster) is list and all(row.get('id') != computer for row in roster), 'DEVICE_REVOKE_READBACK')


def command(slot):
    mounts = [(IMAGE, '/opt/weyai-de/running'), (slot/'employee.py', EMPLOYEE),
              (slot/'weekly','/opt/weyai-de/weekly'), (slot/'data', '/de-data'),
              (slot/'deployment','/de-deployment')]
    return ['/usr/bin/bwrap', '--die-with-parent', '--unshare-pid', '--unshare-ipc', '--unshare-cgroup-try', '--new-session',
            '--ro-bind', '/usr', '/usr', *[item for n in ('bin','sbin','lib','lib64') for item in ('--symlink','usr/'+n,'/'+n)],
            '--proc', '/proc', '--dev', '/dev', '--perms', '01777', '--tmpfs', '/tmp', '--clearenv',
            *[v for k, val in ENV.items() for v in ('--setenv', k, val)], '--chdir', '/tmp',
            # Do not rely on auto-created parents; bwrap may make them root-only.
            *[arg for d in ('/opt','/opt/weyai-de','/opt/weyai-de/demo') for arg in ('--perms','0755','--dir',d)],
            *[arg for src, dst in mounts for arg in ('--ro-bind', str(src), dst)], '--',
            '/usr/bin/setpriv', '--reuid=61124', '--regid=65534', '--clear-groups', '--bounding-set=-all',
            '--inh-caps=-all', '--ambient-caps=-all', '--no-new-privs', '--', '/usr/bin/python3', '-IB', EMPLOYEE]

def startup_probe(slot):
    # Same mount/user command, before any IM credential is minted. Report only
    # fixed path labels and numeric modes, never file contents or process env.
    probe = """import os
for label,p in [('root','/'),('opt','/opt'),('product','/opt/weyai-de'),('demo','/opt/weyai-de/demo'),('entry','/opt/weyai-de/demo/employee.py'),('image','/opt/weyai-de/running'),('tmp','/tmp')]:
 try: mode=os.stat(p).st_mode & 511
 except OSError: mode=0
 if not os.access(p,os.R_OK if label=='entry' else os.X_OK): print('START_'+label.upper()+'_'+format(mode,'03o'));break
else: print('OK')"""
    r=sp.run([*command(slot)[:-1],'-c',probe],input=b'',capture_output=True,timeout=10,env=ENV,umask=0o022,start_new_session=True)
    if r.returncode:
        # stdout/stderr from credential-free diagnostic; release only a fixed classification.
        err=r.stderr.lower(); label=next((k for k in (b'bwrap',b'setpriv',b'python3',b'permission denied',b'no such file') if k in err),b'unknown')
        raise RuntimeError('PRESTART_'+label.decode().upper().replace(' ','_')+'_'+str(r.returncode))
    tag=r.stdout.decode('ascii').strip();need(tag=='OK',tag if CODE.fullmatch(tag) else 'START_PROBE')


class Status:
    def __init__(self, proc, computer):
        self.proc, self.computer = proc, computer
        self.lock, self.started = threading.Lock(), threading.Event()
        self.ready = False
        self.error = None
        self.last = 0.0
        self.tool_calls = 0
        self.recent_calls = []

    def accept(self, msg):
        name = msg.get('event')
        if name == 'ready':
            need(not self.ready and msg == dict(event='ready', computer=self.computer, mode=MODE), 'EMPLOYEE_READY_FRAME')
            self.ready = True
            self.last = time.monotonic()
            self.started.set()
        elif name == 'pulse' and set(msg) == {'event'}:
            self.last = time.monotonic()
        elif name == 'tool' and set(msg) == {'event','call_id','result_sha256','reply_sha256','view'}:
            need(self.ready and re.fullmatch(r'call-[0-9a-f]{24}', msg['call_id']) and msg['view'] in ('total','region') and all(re.fullmatch('[0-9a-f]{64}',msg[k]) for k in ('result_sha256','reply_sha256')), 'EMPLOYEE_TOOL_FRAME')
            self.tool_calls += 1
            self.recent_calls=(self.recent_calls+[dict(msg)])[-16:]
        elif name == 'stopped' and type(msg.get('code')) is str and CODE.fullmatch(msg['code']):
            raise RuntimeError('EMPLOYEE_'+msg['code'])
        else:
            raise RuntimeError('EMPLOYEE_FRAME')

    def pump(self):
        try:
            while line := self.proc.stdout.readline(4097):
                need(line.endswith(b'\n') and len(line) <= 4096, 'EMPLOYEE_FRAME')
                with self.lock:
                    self.accept(json.loads(line))
            # Before Python starts there is no event channel. Classify the private
            # launcher diagnostic; never forward its raw bytes or the boot frame.
            err = self.proc.stderr.read(8192).lower() if self.proc.stderr else b''
            if b'permission denied' in err: raise RuntimeError('EMPLOYEE_START_PERMISSION')
            if b'no such file or directory' in err: raise RuntimeError('EMPLOYEE_START_PATH')
            if b'bwrap:' in err: raise RuntimeError('EMPLOYEE_START_MOUNTS')
            raise RuntimeError('EMPLOYEE_EXIT')
        except Exception as exc:
            code = str(exc)
            with self.lock:
                self.error = code if type(exc) is RuntimeError and CODE.fullmatch(code) else 'EMPLOYEE_FRAME'
                self.ready = False
                self.started.set()

    def snapshot(self):
        with self.lock:
            online = bool(self.ready and self.proc.poll() is None and time.monotonic()-self.last <= 90)
            result = dict(online=online, mode=MODE, device=self.computer, tool_calls=self.tool_calls, calls=self.recent_calls.copy())
            if self.error:
                result['error'] = self.error
            return result


@contextmanager
def serve(im, owner, slot, release):
    """Start from the approved slot. Yield snapshot() until deployment teardown."""
    need(sys.platform == 'linux' and os.getpid() == 1 and os.geteuid() == 0 and
         socket.gethostname() == 'A-test-linux' and {n for _, n in socket.if_nameindex()} == {'lo'}, 'PRIVATE_SEAT_REQUIRED')
    from delivery import check
    receipt = check(Path(slot), release)
    target = receipt['actual_install']['target']
    requester = im.rooms['A-requester']
    need(owner in ('A-backup','A-peer') and receipt['owner'] == owner and receipt['room'] == im.rooms[owner] and
         type(requester) is str and ID.fullmatch(requester) and requester != receipt['room'] and
         type(im.port) is int and 0 < im.port <= 65535 and target['employee'] == 'A-sales' and
         target['host'] == socket.gethostname(), 'APPROVED_OWNER_SCOPE')
    startup_probe(Path(slot))
    with device(im, target) as (computer, credential):
        with sp.Popen(command(Path(slot)), stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE,
                      # bwrap creates the read-only mount parents before dropping UID.
                      # The employee sets umask 077 before consuming its boot frame.
                      env=ENV, umask=0o022, bufsize=0, start_new_session=True) as proc:
            status = Status(proc, computer)
            reader = threading.Thread(target=status.pump, daemon=True)
            reader.start()
            try:
                boot = dict(release=release, computer=computer, device_token=credential,
                            im_base=f'http://127.0.0.1:{im.port}', requester_room=requester)
                proc.stdin.write(json.dumps(boot).encode() + b'\n')
                proc.stdin.close()
                del boot
                need(status.started.wait(35), 'EMPLOYEE_READY_TIMEOUT')
                live = status.snapshot()
                need(live['online'], live.get('error', 'EMPLOYEE_OFFLINE'))
                yield status.snapshot
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(5)
                    except sp.TimeoutExpired:
                        proc.kill()
                        proc.wait(5)
                reader.join(5)
                need(not reader.is_alive(), 'EMPLOYEE_CLEANUP')
