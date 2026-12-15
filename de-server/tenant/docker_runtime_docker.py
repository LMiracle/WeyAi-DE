"""Allowlisted Docker Desktop command transport and machine-local seat exclusion."""
from contextlib import contextmanager
import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from store import Problem, need

CONTEXT = 'desktop-linux'
ENDPOINT = 'npipe:////./pipe/dockerDesktopLinuxEngine'
ENTRY = ('/usr/bin/python3', '-IB', '/opt/weyai-de/employee/seat.py')
LABEL = 'com.weyai.de.'
BASE_ARGS = ('--pull=never', '--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges:true',
             '--log-driver=none', '--no-healthcheck', '--ipc=private', '--cgroupns=private', '--restart=no', '--pids-limit=128',
             '--ulimit=core=0:0', '--user=0:0', '--cap-add=SETUID', '--cap-add=SETGID')
HEX = re.compile('[a-f0-9]{64}').fullmatch
SHA = re.compile('sha256:[a-f0-9]{64}').fullmatch
IDENT = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}').fullmatch
VOLUME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{1,127}').fullmatch
ENGINE = re.compile(r'[A-Za-z0-9][A-Za-z0-9:_.-]{7,127}').fullmatch
SEAT_ERRORS = frozenset('''TARGET_MISMATCH BOOT_BINDING PRIVATE_FILE PRIVATE_DIRECTORY FORMAT SIZE
 DOCKER_SEAT_UNAVAILABLE TARGET_NOT_ACTIVE TARGET_DRIFT SIGNATURE NOT_APPROVED TARGET_MISSING
 ENROLLMENT_CONFLICT ACTIVATION_BINDING ACTIVATION_SIGNATURE ACTIVATION_EXPIRED
 ACTIVATION_RECONCILE DOCKER_REPLACE_RECONCILE TEXT_ONLY_PROFILE_REQUIRED
 PAIR_RECONCILE_REQUIRED PAIR_APPROVAL PAIR_BINDING PAIR_SIGNATURE PAIR_EXPIRED'''.split())


class Desktop:
    def __init__(self, engine):
        # Installation path comes from the trusted host, never from the binding or a shell.
        need(os.name == 'nt', 503, 'DOCKER_DESKTOP_REQUIRED')
        standard = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Docker/Docker/resources/bin/docker.exe'
        exe = str(standard) if standard.is_file() else shutil.which('docker.exe')
        need(exe and Path(exe).is_absolute(), 503, 'DOCKER_DESKTOP_REQUIRED')
        self.exe, self.engine = exe, engine
        self.env = {k: os.environ[k] for k in ('SystemRoot', 'WINDIR', 'PATH', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'TEMP', 'TMP') if k in os.environ}
        self.check()

    def exec(self, *args, raw=None, timeout=18, code='DOCKER_UNAVAILABLE', allow_missing=False, peer=False):
        try:
            locator = ('--context', CONTEXT) if args[:2] == ('context', 'inspect') else ('--host', ENDPOINT)
            out = subprocess.run((self.exe, *locator, *args), input=raw if raw is not None else b'',
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env,
                                 check=False, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            raise Problem(503, code) from None
        if out.returncode:
            if peer:
                try:
                    err = json.loads(out.stdout) if len(out.stdout) < 4096 else None
                    why = err.get('error') if type(err) is dict else None
                    if type(why) is str and why in SEAT_ERRORS:
                        raise Problem(409, why)
                except ValueError as exc:
                    if isinstance(exc, Problem):
                        raise
            if allow_missing:
                msg, name = out.stderr.strip(), args[-1].encode()
                if msg in (b'Error response from daemon: No such container: ' + name,
                           b'Error response from daemon: get ' + name + b': no such volume',
                           b'Error response from daemon: no such volume: ' + name):
                    return None
            raise Problem(503, code)
        need(len(out.stdout) < (2 << 20), 503, code)
        return out.stdout

    def obj(self, *args, **kwargs):
        raw = self.exec(*args, **kwargs)
        if raw is None:
            return None
        try:
            v = json.loads(raw)
            if type(v) is dict:
                return v
            if type(v) is list and len(v) == 1 and type(v[0]) is dict:
                return v[0]
        except (ValueError, TypeError, RecursionError):
            pass
        raise Problem(503, kwargs.get('code', 'DOCKER_UNAVAILABLE'))

    def check(self):
        host = self.exec('context', 'inspect', CONTEXT, '--format', '{{.Endpoints.docker.Host}}', code='DOCKER_CONTEXT').strip()
        need(host == ENDPOINT.encode(), 409, 'DOCKER_CONTEXT')
        desc = self.exec('info', '--format', '{{.ID}} {{.OSType}} {{.Architecture}}', code='DOCKER_ENGINE').strip().split()
        need(desc in ([self.engine.encode(), b'linux', b'x86_64'], [self.engine.encode(), b'linux', b'amd64']), 409, 'DOCKER_ENGINE')


@contextmanager
def gate(key):
    need(os.name == 'nt', 503, 'DOCKER_DESKTOP_REQUIRED')
    from ctypes import wintypes as w
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.CreateMutexW.argtypes = (ctypes.c_void_p, w.BOOL, w.LPCWSTR)
    k.CreateMutexW.restype = w.HANDLE
    k.WaitForSingleObject.argtypes = (w.HANDLE, w.DWORD)
    k.WaitForSingleObject.restype = w.DWORD
    k.ReleaseMutex.argtypes = k.CloseHandle.argtypes = (w.HANDLE,)
    k.ReleaseMutex.restype = k.CloseHandle.restype = w.BOOL
    h = k.CreateMutexW(None, False, 'Global\\WeyAi-DE-Docker-' + key)
    need(h, 503, 'DOCKER_SEAT_LOCK')
    locked = False
    try:
        rc = k.WaitForSingleObject(h, 12000)
        locked = rc in (0, 0x80)
        need(locked, 409, 'DOCKER_SEAT_BUSY')
        # Any old holder that died mid-operation left the on-volume journal;
        # never decide whether to replay based on mutex state alone.
        yield
    finally:
        if locked:
            k.ReleaseMutex(h)
        k.CloseHandle(h)


def public_ports(ins):
    h, c, n = (ins.get(k) or {} for k in ('HostConfig', 'Config', 'NetworkSettings'))
    return bool(h.get('PortBindings') or h.get('PublishAllPorts') or c.get('ExposedPorts') or n.get('Ports'))


def unsafe_host(h):
    return bool(h.get('Binds') or h.get('VolumesFrom') or h.get('Privileged') or h.get('Devices') or
                h.get('DeviceRequests') or h.get('Links') or h.get('PidMode') or h.get('UTSMode') or
                h.get('IpcMode', '') not in ('', 'private', 'none', 'shareable') or
                any(x in ('seccomp=unconfined', 'apparmor=unconfined', 'label=disable') for x in (h.get('SecurityOpt') or [])))


def mount(name, path, read_only):
    return ('--mount', f'type=volume,source={name},target={path},volume-nocopy' + (',readonly' if read_only else ''))
