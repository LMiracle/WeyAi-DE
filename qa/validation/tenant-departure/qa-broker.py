"""Production Broker composition with a QA launcher that mounts matching procfs.

The product's declared launcher is exercised separately with --strict-launch.
No native adapter, worker stop or cleanup result is replaced here.
"""
import hashlib
import json
import os
from pathlib import Path
import pwd
import signal
import socket
import subprocess as sp
import sys
from threading import Event

SVC = Path('/usr/lib/weyai-de/tenant-service')
sys.path.insert(0, str(SVC))
from tenant_activation import Broker, admin_directory, canon, need, private_fd, private_leaf, seat_key
from tenant_im_departure import make_im_departure
from tenant_retire import make_retirement, move_registration

BASE = Path('/etc/weyai-de/tenant-runtime')
RUN = Path('/run/weyai-de/activate')
ENV = {'PATH':'/usr/bin:/bin', 'LANG':'C.UTF-8'}


def launch_seat(key):
    need(os.getpid() == 1, 'QA_PRIVATE_PID1')
    cfg = json.loads(private_leaf(BASE/(key+'.json'), 0o600, 8192))
    acc = pwd.getpwnam(cfg.pop('user'))
    home = Path(acc.pw_dir)
    slots = home/'.weyai-de-profiles'
    state = slots/'r'/key[:24]
    pid = os.fork()
    if pid == 0:
        try:
            os.setgroups([])
            os.setgid(acc.pw_gid)
            os.setuid(acc.pw_uid)
            for p in (state.parent, state):
                p.mkdir(mode=0o700)
            os._exit(0)
        except BaseException:
            os._exit(2)
    need(os.waitpid(pid, 0)[1] == 0, 'QA_WORKSPACE')
    cfg['device_token'] = sys.stdin.buffer.read(2049).decode('ascii')
    active = '/opt/weyai-de/running/active'
    argv = ['/usr/bin/bwrap', '--unshare-ipc', '--new-session',
            '--ro-bind','/usr','/usr',
            *[v for name in ('bin','sbin','lib','lib64') for v in ('--symlink','usr/'+name,'/'+name)],
            '--proc','/proc','--dev','/dev','--tmpfs','/tmp','--clearenv',
            *[v for k,w in (ENV | {'HOME':'/state','TMPDIR':'/tmp'}).items() for v in ('--setenv',k,w)],
            '--ro-bind',str(slots/key),'/profile-slot','--bind',str(state),'/state','--chdir','/state',
            *[v for p in ('/opt','/opt/weyai-de','/opt/weyai-de/running','/svc') for v in ('--perms','0755','--dir',p)],
            '--ro-bind','/opt/weyai-de/tenant-runtime/active',active,
            *[v for name in ('tenant_worker.py','retained_turn.py','tenant_profile_receiver.py','engine.py','employee.py')
              for v in ('--ro-bind',str(SVC/name),'/svc/'+name)],
            '--','/usr/bin/setpriv',f'--reuid={acc.pw_uid}',f'--regid={acc.pw_gid}',
            '--clear-groups','--bounding-set=-all','--inh-caps=-all','--ambient-caps=-all','--no-new-privs',
            '--','/usr/bin/python3','-IB','/svc/tenant_worker.py']
    with sp.Popen(argv, stdin=sp.PIPE, close_fds=True, env=ENV) as proc:
        proc.communicate(canon(cfg)+b'\n')
        print(f'QA_WORKER_EXIT {proc.returncode}', flush=True)
        return proc.returncode


def serve(org, employee):
    need({n for _, n in socket.if_nameindex()} == {'lo'} and
         os.readlink('/proc/self/ns/net') != os.readlink('/proc/1/ns/net'), 'PRIVATE_NETWORK_REQUIRED')
    for p in (BASE,RUN):
        admin_directory(p)
    key = seat_key(org, employee)
    active, archived = BASE/(key+'.json'), BASE/(key+'.retired-registration')
    cfg = json.loads(private_leaf(active, 0o600, 8192))
    binding = {k:cfg[k] for k in ('target','revision','digest','computer','room')}
    acc = pwd.getpwnam(cfg['user'])
    argv = ['/usr/bin/python3','-IB','/qa-broker.py','worker',key]

    def launch():
        with os.fdopen(private_fd(BASE/(key+'.device'), 0o600, 2050),'rb') as token:
            return sp.Popen(['/usr/bin/unshare','--pid','--fork','--kill-child=SIGKILL','--mount-proc',
                             '--',*argv], stdin=token, close_fds=True, env=ENV)

    def depart(expected):
        try:
            return make_im_departure(cfg, BASE, key)(expected)
        except Exception as exc:
            print('QA_ADAPTER_ERROR '+str(exc) if exc.__class__.__name__ == 'DepartureError'
                  else 'QA_ADAPTER_ERROR '+type(exc).__name__, flush=True)
            raise

    stop = Event()
    for sig in (signal.SIGTERM,signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    retirement = make_retirement(cfg,BASE,key,Path(acc.pw_dir),acc.pw_uid,acc.pw_gid,depart)
    Broker(RUN,binding,acc.pw_uid,launch,public=cfg['public'],retire=retirement,state_directory=BASE,
           launch_namespace=True,disable_registration=lambda:move_registration(active,archived,cfg),
           worker_argv=argv).serve(stop)


if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1] == 'worker':
        sys.exit(launch_seat(sys.argv[2]))
    serve(*sys.argv[1:])
