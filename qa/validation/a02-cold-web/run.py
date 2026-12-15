"""Run the local two-boot test in one disposable scope. Never restart the WSL distribution."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess as sp
import sys

HERE = Path(__file__).resolve().parent
Q = HERE.parent
ROOT = Q.parents[1]
sys.path.insert(0, str(Q / 'release-web'))
from seat_fixture import WSL_ENV, _check_cleanup


def source_pins():
    roots = [HERE, Q/'a02-web', Q/'seat-coldboot']
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for root in roots for p in root.iterdir() if p.suffix in ('.py', '.ts', '.sh')}


def run():
    assert os.name == 'nt' and __debug__
    nonce = secrets.token_hex(8)
    scope = 'weyai-qa-' + nonce
    unit = scope + '.scope'
    out = ROOT/'qa/evidence'/('a02-cold-web-' + nonce)
    out.mkdir()
    print(out.relative_to(ROOT), flush=True)
    wsl = [str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'), '-d', 'Ubuntu-22.04', '-u', 'root', '--cd', str(ROOT), '--exec', *WSL_ENV]
    cmd = [*wsl, '/usr/bin/systemd-run', '--quiet', '--scope', '--unit='+unit, '--property=Delegate=yes', '--property=MemoryMax=3G', '--property=MemorySwapMax=0', '--property=TasksMax=640', '--property=RuntimeMaxSec=490s', '--property=TimeoutStopSec=6s', '--', '/usr/bin/unshare', '--mount', '--propagation', 'private', '--uts', '--pid', '--fork', '--kill-child', '--ipc', '--net', '--mount-proc', '--', '/bin/bash', 'qa/validation/a02-cold-web/namespace.sh', scope]
    result = dict(unit=unit, sources=source_pins(), phases=[], cleanup_verified=False)
    namespace = None
    try:
        raw = sp.run(cmd, capture_output=True, stdin=sp.DEVNULL, timeout=510)
        result['exit'] = raw.returncode
        for line in raw.stdout.decode('utf-8', errors='replace').splitlines():
            if re.fullmatch(r'@namespace mnt:\[\d+\]', line): namespace=line.split()[1]
            if re.fullmatch(r'@phase [a-z0-9_]{1,64}', line):
                result['phases'].append(line.split()[1]); print(line, flush=True)
            for name in ('result','error'):
                if line.startswith('@'+name+' ') and len(line)<32000:
                    result[name]=json.loads(line.split(' ',1)[1])
        if not result.get('result') and not result.get('error'):
            result['shell']=[s for s in raw.stderr.decode(errors='replace').splitlines() if re.fullmatch(r'a02-namespace line=\d+ exit=\d+',s)]
    finally:
        try:
            _check_cleanup(wsl,unit,namespace)
            result['cleanup_verified']=True
        finally:
            result['sources_unchanged']=result['sources']==source_pins()
            (out/'receipt.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    ok=bool(namespace and result.get('exit')==0 and result.get('result',{}).get('status')=='PASS_WSL_COLDBOOT_WEB_DM' and result['sources_unchanged'] and result['cleanup_verified'])
    print('PASS_WSL_COLDBOOT_WEB_DM' if ok else result.get('error',result.get('shell','NO_RESULT')), 'scope cleaned:',result['cleanup_verified'])
    return 0 if ok else 2

if __name__=='__main__':
    sys.exit(run())
