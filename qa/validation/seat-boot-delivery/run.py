"""Windows launcher; only the pinned local WSL distro may run the acceptance probe."""
import argparse
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify as v

DISTRO = 'Ubuntu-22.04'
CLEAN = ['/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/sbin:/bin','HOME=/root','LC_ALL=C','LANG=C.UTF-8','SYSTEMD_OFFLINE=1']
HOST_PATHS = (*v.FILES, *v.LINKS, *v.MARKERS[:-3], *(v.UNITS+u for u in (v.WORKER,v.SOCKET,v.LINK)),
              *v.RUNTIME[2:], '/opt/weyai-de/service/resident.py','/opt/weyai-de/service/im_link.py','/tmp/root')
# /etc/machine-id exists on the host and is checked separately (hash never emitted by the child).
DIRTY_PATHS = set(HOST_PATHS)-{v.MACHINE}
HOST_PROBE = r'''
import json,os,socket,stat,sys,subprocess,hashlib
from pathlib import Path

def fingerprint(path):
    p=Path(path)
    try: s=p.lstat()
    except FileNotFoundError: return None
    return dict(uid=s.st_uid,gid=s.st_gid,mode=s.st_mode,inode=s.st_ino,mtime_ns=s.st_mtime_ns,
                link=os.readlink(p) if stat.S_ISLNK(s.st_mode) else None,
                sha256=hashlib.sha256(p.read_bytes()).hexdigest() if stat.S_ISREG(s.st_mode) else None)

def query(*args):
    p=subprocess.run(args,capture_output=True,timeout=8)
    return p.returncode,p.stdout.decode(),p.stderr.decode()

paths=sys.argv[1:]; ts=os.stat('/tmp')
print(json.dumps(dict(namespaces={n:os.readlink('/proc/self/ns/'+n) for n in ('mnt','uts','net','pid')},
    kernel=os.uname().release,hostname=socket.gethostname(),uid=os.geteuid(),
    interfaces=[n for _,n in socket.if_nameindex()],os_release=query('/usr/bin/cat','/usr/lib/os-release'),
    packages={p:query('/usr/bin/dpkg-query','-W','-f=${Status}|${Version}|${Architecture}',p)
              for p in ('weyai-de-worker-host','weyai-de-im-link')},
    accounts={n:query('/usr/bin/getent',x,v) for n,x,v in (('worker','passwd','weyai-de-worker'),('observer','group','weyai-de-observe'))},
    paths={x:fingerprint(x) for x in paths},
    dpkg_status=fingerprint('/var/lib/dpkg/status'),tmp=dict(device=ts.st_dev,inode=ts.st_ino,mode=ts.st_mode),
    tmp_mount=query('/usr/bin/findmnt','-n','-o','TARGET,SOURCE,FSTYPE,PROPAGATION','-T','/tmp')), sort_keys=True))
'''


def wsl(args, timeout):
    windows_env = {k:v for k,v in os.environ.items() if k.upper() in
                   {'SYSTEMROOT','PATH','USERPROFILE','LOCALAPPDATA','WINDIR','COMSPEC'}}
    return subprocess.run(['wsl.exe','-d',DISTRO,'--user','root','--exec',*CLEAN,*args],
                          env=windows_env,cwd=v.ROOT,capture_output=True,timeout=timeout)


def host():
    result = wsl(['/usr/bin/python3','-IB','-c',HOST_PROBE,*HOST_PATHS],35)
    if result.returncode:
        raise RuntimeError('HOST_READBACK: '+repr(result.stderr[-2500:]))
    return json.loads(result.stdout)


def launch(mode):
    v.need(sys.platform=='win32' and __debug__, 'WINDOWS_WSL_LAUNCHER_REQUIRED')
    identifier = 'verify13-seatdelivery-'+secrets.token_hex(8)
    out = v.EVIDENCE/identifier
    out.mkdir()
    print(out.relative_to(v.ROOT).as_posix(),flush=True)
    report = {'status':'FAIL','id':identifier,'mode':mode,'distro':DISTRO,'exit':None,'errors':[],
              'inputs_before':None,'inputs_after':None,'host_before':None,'host_after':None}
    raw = err = b''
    try:
        report['inputs_before'] = v.inventory(mode)
        before = report['host_before'] = host()
        v.need('microsoft-standard-WSL2' in before['kernel'] and before['uid']==0 and
               'ID=ubuntu\n' in before['os_release'][1] and 'VERSION_ID="24.04"\n' in before['os_release'][1] and
               all(p[0]==1 for p in before['packages'].values()) and all(p[0]==2 for p in before['accounts'].values()) and
               all(before['paths'][p] is None for p in DIRTY_PATHS),'NOT_CLEAN_LOCAL_UBUNTU_24_04_WSL')
        args = ['/usr/bin/timeout','-k','5','140','/usr/bin/unshare','--mount','--propagation','private','--uts','--net',
                '--pid','--fork','--kill-child','--mount-proc','/usr/bin/python3','-IB',v.SCENARIO,mode,identifier,
                *[before['namespaces'][k] for k in v.NAMESPACES]]
        report['linux_command'] = CLEAN+args
        result = wsl(args,160)
        raw,err = result.stdout,result.stderr
        report['exit'] = result.returncode
        v.need(result.returncode==0,'NAMESPACE_CHILD_EXIT: '+str(result.returncode))
        outcome = v.validate([json.loads(line) for line in raw.splitlines()],report)
    except Exception as ex:
        if isinstance(ex,subprocess.TimeoutExpired):
            raw,err = ex.stdout or b'',ex.stderr or b''
        report['errors'].append(f'{type(ex).__name__}: {ex}')
    finally:
        for before_key,after_key,read in (
            ('host_before','host_after',host),('inputs_before','inputs_after',lambda:v.inventory(mode)),
        ):
            if report[before_key] is not None:
                try:
                    report[after_key] = read()
                    v.need(report[after_key]==report[before_key], 'DRIFT: '+before_key)
                except Exception as ex:
                    report['errors'].append(f'{type(ex).__name__}: {ex}')
        (out/'events.jsonl').write_bytes(raw)
        (out/'stderr.log').write_bytes(err)
        report.update(events_sha256=v.sha(raw),stderr_sha256=v.sha(err))
        if not report['errors']:
            report.update(status=outcome['status'],outcome=outcome)
        (out/'receipt.json').write_bytes(v.canon(report)+b'\n')
    if report['errors']:
        print(json.dumps({'status':'FAIL','exit':report['exit'],'errors':report['errors']}),file=sys.stderr)
        if err:
            print(err.decode(errors='replace')[-3500:],file=sys.stderr)
        return 2
    print(json.dumps(v.readback(out),sort_keys=True))
    return 0


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--preflight',action='store_true',help='Check only isolation and the two frozen package installs, without importing the delivery or reading its ZIP.')
    args = p.parse_args()
    raise SystemExit(launch('preflight' if args.preflight else 'delivery'))
