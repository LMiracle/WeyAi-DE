"""Windows QA adapter to one fresh, loopback-only WSL SshSeat.

Use a fresh Ledger: enroll seat.candidate()['target'] with seat.identity(), then
stage seat.candidate(). Pass seat.candidate and seat to Control. No release
approval is loaded or created by this fixture.
"""
import json
import os
import queue
import re
import secrets
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WSL_ENV = ['/usr/bin/env', '-i', 'PATH=/usr/sbin:/usr/bin:/bin', 'LANG=C.UTF-8', 'HOME=/tmp']
GUEST = 'qa/validation/release-web/guest.py'
LIMIT = 32768

# Run outside the guest, after WSL has reaped the unshare supervisor. The
# unique scope must be gone, and no process may hold the guest mount namespace.
VERIFY = '''
import os, subprocess, sys
from pathlib import Path
unit, namespace = sys.argv[1:]
state = subprocess.check_output(['/usr/bin/systemctl', 'show', '-p', 'ActiveState',
                                 '-p', 'ControlGroup', '--', unit], text=True)
if set(state.splitlines()) != {'ActiveState=inactive', 'ControlGroup='}:
    sys.exit('scope still present')
if (Path('/sys/fs/cgroup/system.slice') / unit).exists():
    sys.exit('scope cgroup still present')
for proc in Path('/proc').iterdir() if namespace != '-' else ():
    if proc.name.isdecimal():
        try:
            if os.readlink(proc / 'ns/mnt') == namespace:
                sys.exit('guest mount namespace still in use')
        except (FileNotFoundError, ProcessLookupError):
            pass
'''


def _refused(code):
    path = str(ROOT / 'de-server/release')
    if path not in sys.path:
        sys.path.insert(0, path)
    from ledger import Refused
    return Refused(code)


class _Seat:
    def __init__(self, proc):
        self._proc = proc
        self._commands = queue.Queue(1)
        self._replies = queue.Queue(1)
        self._lock = threading.Lock()
        self._closed = False
        self._broken = False
        self._namespace = ''
        self.cleanup_verified = False
        self._io = threading.Thread(target=self._pump, name='release-seat-stdio', daemon=True)
        self._io.start()

    def _readline(self):
        line = self._proc.stdout.readline(LIMIT + 1)
        if len(line) > LIMIT or not line.endswith(b'\n'):
            raise RuntimeError('guest stdout closed or frame was oversized')
        reply = json.loads(line)
        if type(reply) is not dict:
            raise RuntimeError('guest reply was not a JSON object')
        return reply

    def _pump(self):
        try:
            self._replies.put(self._readline())
            while (line := self._commands.get()) is not None:
                self._proc.stdin.write(line)
                self._proc.stdin.flush()
                self._replies.put(self._readline())
        except (OSError, ValueError, RuntimeError) as exc:
            self._replies.put_nowait(RuntimeError(f'WSL seat IPC failed: {exc}'))
        finally:
            try:
                self._proc.stdin.close()
            except OSError:
                pass

    def _reply(self, timeout):
        try:
            reply = self._replies.get(timeout=timeout)
        except queue.Empty:
            self._broken = True
            raise RuntimeError('WSL seat IPC timed out; do not replay a dispatch') from None
        if isinstance(reply, RuntimeError):
            self._broken = True
            raise reply
        return reply

    def _ready(self):
        reply = self._reply(90)
        namespace = reply.get('namespace')
        if isinstance(namespace, str) and re.fullmatch(r'mnt:\[\d+\]', namespace):
            self._namespace = namespace
        binding = reply.get('binding')
        if not (self._namespace and isinstance(binding, str)
                and re.fullmatch(r'ssh-ed25519:[a-f0-9]{64}', binding)):
            raise RuntimeError(f'WSL seat startup failed ({reply.get("startup_error", "invalid handshake")})')
        self._binding = binding

    def _request(self, op, **args):
        frame = json.dumps({'op': op, **args}, ensure_ascii=True, allow_nan=False).encode('ascii') + b'\n'
        if len(frame) > LIMIT:
            raise _refused('ACTION')
        with self._lock:  # Control can be called from multiple HTTP handler threads.
            self.identity()
            self._commands.put_nowait(frame)
            reply = self._reply(490 if op == 'install' else 130)
            if set(reply) == {'ok'}:
                return reply['ok']
            code = reply.get('error')
            if set(reply) == {'error'} and isinstance(code, str) and re.fullmatch('[A-Z_]{1,64}', code):
                raise _refused(code)
            self._broken = True
            raise RuntimeError('invalid WSL seat response')

    def identity(self):
        """Actual Peer.binding from this run's newly generated SSH host key."""
        if self._closed or self._broken or self._proc.poll() is not None:
            raise RuntimeError('WSL seat is no longer available')
        return self._binding

    def candidate(self):
        """Signed, frozen QA candidate validated by the real WSL catalog."""
        return self._request('candidate')

    def install(self, body, digest):
        self._request('install', body=body, digest=digest)

    def inspect_release(self, digest):
        """Full SshSeat receipt, suitable for Ledger.record (not just readback)."""
        return self._request('inspect', digest=digest)

    def readback(self):
        """Independently read the active digest, CLI version, and apply command count.

        A pristine seat returns None for release and cli_version and zero applies.
        """
        return self._request('readback')

    def _close(self):
        self._closed = True
        try:
            self._commands.put_nowait(None)  # EOF lets PID 1 reap sshd and exit normally.
        except queue.Full:
            pass


def _check_cleanup(wsl, unit, namespace):
    stop = subprocess.run(wsl + ['/usr/bin/systemctl', 'stop', '--', unit],
                          capture_output=True, timeout=25)
    # A completed transient scope is already unloaded (systemctl returns 5).
    if stop.returncode not in (0, 5):
        raise RuntimeError(f'WSL seat scope stop failed ({unit}, exit {stop.returncode})')
    result = subprocess.run(wsl + ['/usr/bin/python3', '-IB', '-c', VERIFY, unit, namespace or '-'],
                            capture_output=True, timeout=25)
    if result.returncode:
        raise RuntimeError(f'WSL seat cleanup not verified ({unit}, exit {result.returncode}): '
                           + result.stderr.decode(errors='replace').strip())


@contextmanager
def disposable_seat():
    """Start a disposable QA-only target; verify cleanup before returning."""
    if sys.platform != 'win32':
        raise RuntimeError('the disposable release seat requires Windows WSL2 Ubuntu-22.04')
    wsl_binary = Path(os.environ['SystemRoot']) / 'System32/wsl.exe'
    wsl = [str(wsl_binary), '-d', 'Ubuntu-22.04', '-u', 'root', '--cd', str(ROOT), '--exec', *WSL_ENV]
    unit = 'weyai-release-web-' + secrets.token_hex(12) + '.scope'
    command = wsl + ['/usr/bin/systemd-run', '--quiet', '--scope', '--unit=' + unit,
                     '--property=RuntimeMaxSec=15min', '--property=TimeoutStopSec=8s', '--',
                     '/usr/bin/unshare', '--net', '--uts', '--mount', '--pid', '--fork',
                     '--kill-child', '--mount-proc', '--', '/usr/bin/python3', '-IB', GUEST]
    proc = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL)
    seat = _Seat(proc)
    try:
        seat._ready()
        yield seat
    finally:
        seat._close()
        try:
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                # Stop Linux processes via their exact scope before terminating wsl.exe.
                pass
            _check_cleanup(wsl, unit, seat._namespace)
            seat.cleanup_verified = True
        finally:
            if proc.poll() is None:
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=8)
            seat._io.join(timeout=5)
            proc.stdout.close()
        if proc.returncode and sys.exc_info()[0] is None:
            raise RuntimeError(f'WSL seat exited with status {proc.returncode}')
