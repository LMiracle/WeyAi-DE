"""WeyAi-DE shared Linux host inventory. Run as python3 -IB - on SSH stdin.
No writes, sudo, installs, remote sockets, name enumeration, env dump or container logs.
A successful report is inventory only, never authorization to operate a shared daemon.
"""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import stat
import subprocess


def inventory():
    if platform.system() != 'Linux':
        raise RuntimeError('LINUX_REQUIRED')
    usage = shutil.disk_usage(Path.home())
    mem = re.search(r'^MemAvailable:\s+(\d+) kB$', Path('/proc/meminfo').read_text('ascii'), re.M)
    report = dict(format='weyde-shared-host-preflight/1', os='Linux', arch=platform.machine(),
                  cpu_visible=os.cpu_count(), available_memory_mib=int(mem[1])//1024 if mem else None,
                  home_filesystem_free_mib=usage.free//(1024*1024), root_login=os.geteuid()==0,
                  standalone_rootless_launcher_present=Path('/usr/bin/dockerd-rootless.sh').is_file(),
                  docker=None, permits_mutation=False)
    client = next((p for p in ('/usr/bin/docker','/usr/local/bin/docker') if os.access(p,os.X_OK)),None)
    # Never follow a context/DOCKER_HOST/env pointing at a different machine.
    endpoint = Path('/var/run/docker.sock')
    if not client or not endpoint.is_socket():
        report['docker'] = {'state':'no_standard_local_client_or_socket'}
        return report
    def query(*args):
        result = subprocess.run([client,'--host','unix:///var/run/docker.sock',*args],stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=7,
                                env={'PATH':'/usr/bin:/bin','LC_ALL':'C','HOME':'/nonexistent','DOCKER_CONFIG':'/nonexistent'})
        if result.returncode or len(result.stdout)>2**20: raise ValueError()
        return result.stdout.decode('ascii').strip()
    try:
        info=query('info','--format','{{.ID}} {{.OSType}} {{.Architecture}}').split()
        if len(info)!=3 or info[1]!='linux' or not re.fullmatch('[A-Za-z0-9:_.-]{8,128}',info[0]): raise ValueError()
        def snapshot():
            ids=query('container','ls','-aq','--no-trunc').splitlines()
            if any(not re.fullmatch('[0-9a-f]{64}',v) for v in ids) or len(set(ids))!=len(ids):raise ValueError()
            return sorted(ids)
        before=snapshot(); after=snapshot()
        report['docker']=dict(state='readable' if before==after else 'inventory_changed',
                              engine_fingerprint=hashlib.sha256(info[0].encode()).hexdigest(),
                              architecture=info[2],container_count=len(after),
                              container_ids_digest=hashlib.sha256('\n'.join(after).encode()).hexdigest())
    except (OSError,ValueError,subprocess.TimeoutExpired):
        report['docker']={'state':'unknown_or_unavailable'}
    return report

if __name__=='__main__': print(json.dumps(inventory(),ensure_ascii=True,sort_keys=True))
