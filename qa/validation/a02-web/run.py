"""Windows supervisor. No Docker, upstream model or reusable guest. Never restarts the user's WSL distro."""
import argparse, hashlib, json, os, re, secrets, subprocess as sp, sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
sys.path.insert(0,str(HERE.parent/'release-web'));from seat_fixture import _check_cleanup,WSL_ENV

def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def run(mode):
    assert __debug__ and os.name=='nt'; nonce=secrets.token_hex(8);scope='weyai-a02-web-'+nonce+'.scope'; wsl=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04','-u','root','--cd',str(ROOT),'--exec',*WSL_ENV]
    args=[*wsl,'/usr/bin/systemd-run','--quiet','--scope','--unit='+scope,'--property=RuntimeMaxSec=480s','--property=TimeoutStopSec=6s','--','/usr/bin/unshare','--mount','--uts','--pid','--fork','--kill-child','--ipc','--net','--mount-proc','--','/bin/bash','qa/validation/a02-web/namespace.sh',mode]
    files=[p for p in HERE.iterdir() if p.suffix in ('.py','.sh','.ts')];inventory={p.name:sha(p) for p in files}
    evidence=None
    if mode=='accept':
        evidence=ROOT/'qa/evidence'/('a02-web-'+nonce);evidence.mkdir();print(evidence.relative_to(ROOT),flush=True)
    outcome={'mode':mode,'scope':scope,'source_sha256':inventory,'phases':[],'cleanup_verified':False};namespace=None
    try:
        v=sp.run(args,cwd=ROOT,capture_output=True,stdin=sp.DEVNULL,timeout=510);outcome['exit']=v.returncode
        for line in v.stdout.decode('utf-8',errors='replace').splitlines():
            if re.fullmatch(r'@namespace mnt:\[\d+\]',line):namespace=line.split()[1]
            if re.fullmatch(r'@phase [a-z_]{1,64}',line):outcome['phases'].append(line.split()[1]);print(line)
            if line.startswith(('@error ','@result ')) and len(line)<16384:
                key,raw=line.split(' ',1);outcome[key[1:]]=json.loads(raw)
        if v.returncode and not outcome.get('error'):
            # The shell only emits a fixed location/stage on ERR. Never dump arbitrary stderr.
            outcome['namespace_error']=[l for l in v.stderr.decode('utf-8',errors='replace').splitlines() if re.fullmatch(r'a02-namespace line=\d+ exit=\d+',l)]
        outcome['sources_unchanged']=all(sha(HERE/n)==v for n,v in inventory.items());assert outcome['sources_unchanged']
    finally:
        try:_check_cleanup(wsl,scope,namespace);outcome['cleanup_verified']=True
        finally:
            if evidence:(evidence/'receipt.json').write_text(json.dumps(outcome,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    if outcome.get('exit')!=0 or not outcome.get('result') or not namespace:
        print('FAIL',outcome.get('error',outcome.get('namespace_error','NO_RECEIPT')), 'exit',outcome.get('exit'),'cleanup',outcome['cleanup_verified']);return 2
    print(json.dumps(outcome['result'],ensure_ascii=False));print('WSL scope, cgroup and PID1 mount namespace released.');return 0

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('mode',choices=['preflight','accept']);sys.exit(run(parser.parse_args().mode))
