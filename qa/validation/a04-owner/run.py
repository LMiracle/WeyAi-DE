"""Windows entry. One ephemeral WSL seat; only the inert public addon and filtered receipts persist."""
from pathlib import Path
import hashlib,json,os,re,secrets,subprocess as sp,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];A02=HERE.parent/'a02-web';sys.path[:0]=[str(ROOT/'de-server/release'),str(HERE.parent/'release-web')]
from seat_fixture import WSL_ENV,_check_cleanup
import decision_delivery as dd

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def run(mode):
    assert os.name=='nt' and __debug__ and mode in ('accept','preflight');nonce=secrets.token_hex(8);scope='weyai-a04-'+nonce+'.scope';e=ROOT/'qa/evidence'/('a04-owner-'+nonce);e.mkdir();print(e.relative_to(ROOT),flush=True)
    ext=ROOT/'de-client/conversation';arc=e/'decisions.zip';arc.write_bytes(dd.package(ext));pin=sha(arc);wsl=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04','-u','root','--cd',str(ROOT),'--exec',*WSL_ENV];files=[*(ext/n for n in dd.NAMES),ROOT/'de-server/release/decision_delivery.py',ROOT/'de-server/release/ledger.py',ROOT/'de-client/distribution/weekly_addon.py',*HERE.glob('*.py'),*HERE.glob('*.ts'),*HERE.glob('*.mjs'),*(p for p in A02.iterdir() if p.suffix in ('.ts','.py','.sh'))];pins={p.relative_to(ROOT).as_posix():sha(p) for p in files};ns=None
    script=(A02/'namespace.sh').read_text(encoding='utf-8');old='qa/validation/a02-web/scenario.py "$1"';assert script.count(old)==1;script=script.replace(old,f'qa/validation/a04-owner/scenario.py "$1" {nonce} {pin}');r=dict(mode=mode,scope=scope,sources=pins,package=pin,cleanup_verified=False,phases=[])
    try:
        cmd=[*wsl,'/usr/bin/systemd-run','--quiet','--scope','--unit='+scope,'--property=MemorySwapMax=0','--property=RuntimeMaxSec=420s','--property=TimeoutStopSec=5s','--','/usr/bin/unshare','--mount','--uts','--pid','--fork','--kill-child','--ipc','--net','--mount-proc','--','/bin/bash','-s','--',mode]
        p=sp.run(cmd,input=script.encode(),cwd=ROOT,capture_output=True,timeout=455);r['exit']=p.returncode
        for line in p.stdout.decode('utf-8',errors='replace').splitlines():
            if re.fullmatch(r'@namespace mnt:\[\d+\]',line):ns=line.split()[1]
            if re.fullmatch(r'@phase [a-z_]{1,48}',line):r['phases'].append(line.split()[1]);print(line)
            if line.startswith(('@error ','@result ','@midpoint ')) and len(line)<64000:
                k,v=line.split(' ',1);r[k[1:]]=json.loads(v)
        if not ns:r['namespace_failure']=[s for s in p.stderr.decode(errors='replace').splitlines() if re.fullmatch(r'a02-namespace line=\d+ exit=\d+',s)]
        r['sources_unchanged']=all(sha(ROOT/n)==v for n,v in pins.items()) and sha(arc)==pin;assert r['sources_unchanged']
    finally:
        try:_check_cleanup(wsl,scope,ns);r['cleanup_verified']=True
        finally:(e/'receipt.json').write_text(json.dumps(r,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    ok=ns and r['exit']==0 and r.get('result');print(ok['status'] if ok else r.get('error','NO_RECEIPT'),'cleanup',r['cleanup_verified']);return 0 if ok else 2
if __name__=='__main__':sys.exit(run(sys.argv[1]))
