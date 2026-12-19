"""Read-only SSH probe. HTTP users select an approved tenant-scoped alias, never a command or address."""
import json,os,re,subprocess,threading
from pathlib import Path

limit=threading.BoundedSemaphore(2)

def probe(tenant,name):
    if not all(type(x) is str and re.fullmatch('[A-Za-z0-9_-]{1,80}',x) for x in (tenant,name)):
        raise ValueError('INVALID_REQUEST')
    root=Path(os.getenv('DE_NODE_TARGETS',''))
    if not root.is_absolute():raise ValueError('SSH_DISABLED')
    folder=root/tenant
    target=folder/(name+'.json');secret=folder/(name+'.key')
    if not limit.acquire(blocking=False):raise ValueError('NODE_BUSY')
    try:
        if folder.is_symlink() or target.is_symlink() or not target.is_file() or target.stat().st_size>2048:
            raise ValueError('SSH_TARGET_UNKNOWN')
        packet=target.read_bytes()
        result=subprocess.run(['/usr/local/bin/de-bootstrap',str(secret)],input=packet,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=25)
        if result.returncode:
            code=result.stderr.strip()
            if code in (b'SSH_AUTH_FAILED',b'SSH_HOST_KEY_MISMATCH',b'SSH_CONNECT_FAILED',b'SSH_POLICY_INVALID'):
                raise ValueError(code.decode())
            raise ValueError('SSH_PROBE_FAILED')
        try:report=json.loads(result.stdout)
        except ValueError:raise ValueError('SSH_PROBE_FAILED') from None
        if not isinstance(report,dict) or set(report)!={'os','arch','freeKiB','systemd','python39','serviceUser','installed','dockerSocket'}:
            raise ValueError('SSH_PROBE_FAILED')
        return dict(target=name,report=report)
    except (OSError,subprocess.SubprocessError):raise ValueError('SSH_PROBE_FAILED') from None
    finally:limit.release()
