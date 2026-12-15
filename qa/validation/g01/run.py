"""One named WSL scope; keep only bounded, non-secret observations. Never restart shared WSL."""
import hashlib,json,os,re,secrets,subprocess as sp,sys
from pathlib import Path
H=Path(__file__).resolve().parent;ROOT=H.parents[2];A02=H.parent/'a02-web';sys.path.insert(0,str(H.parent/'release-web'))
from seat_fixture import _check_cleanup,WSL_ENV

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def run(mode,suite='g01'):
    assert os.name=='nt' and __debug__ and mode in ('accept','preflight') and suite in ('g01','g02','g03');nonce=secrets.token_hex(8);name='weyai-'+suite+'-'+nonce+'.scope';dest=ROOT/'qa/evidence'/(suite+'-'+nonce);dest.mkdir();print(dest.relative_to(ROOT),flush=True)
    wsl=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04','-u','root','--cd',str(ROOT),'--exec',*WSL_ENV]
    sh=(A02/'namespace.sh').read_text(encoding='utf8');old='qa/validation/a02-web/scenario.py "$1"';assert sh.count(old)==1;sh=sh.replace(old,f'qa/validation/{suite}/scenario.py "$1" '+nonce)
    sources=[p for d in (H,ROOT/'de-client/group',ROOT/'de-client/weekly-addon',ROOT/'de-client/tools/weekly-sales',A02,ROOT/'de-im/migrations',ROOT/'de-im/patches') for p in d.iterdir() if p.is_file() and p.suffix in ('.py','.ts','.mjs','.sh','.sql','.patch')]
    for extra in {'g01':(), 'g02':('g02',), 'g03':('g02','g03')}[suite]:sources.extend(p for p in (H.parent/extra).iterdir() if p.is_file() and p.suffix in ('.py','.mjs'))
    if suite=='g02':sources.extend([ROOT/'de-server/release/finance_profile.py',ROOT/'de-server/release/ledger.py',ROOT/'de-client/distribution/weekly_addon.py'])
    sources += [H.parent/'a04-owner/people.py',ROOT/'de-im/upstream.lock.json',ROOT/'qa/fixtures/sales-week/sales.csv',ROOT/'qa/fixtures/sales-week/refunds.csv'];pins={p.relative_to(ROOT).as_posix():sha(p) for p in sources}
    r={'mode':mode,'scope':name,'sources':pins,'phases':[],'cleanup_verified':False,'observations':[]};ns=None
    try:
        cmd=[*wsl,'/usr/bin/systemd-run','--quiet','--scope','--unit='+name,'--property=MemorySwapMax=0','--property=RuntimeMaxSec=440s','--property=TimeoutStopSec=5s','--','/usr/bin/unshare','--mount','--uts','--pid','--fork','--kill-child','--ipc','--net','--mount-proc','--','/bin/bash','-s','--',mode]
        p=sp.run(cmd,input=sh.encode(),capture_output=True,timeout=470,cwd=ROOT);r['exit']=p.returncode
        for line in p.stdout.decode('utf8',errors='replace').splitlines():
            if re.fullmatch(r'@namespace mnt:\[\d+\]',line):ns=line.split()[1]
            elif re.fullmatch(r'@phase [a-z_]{1,50}',line):r['phases'].append(line.split()[1]);print(line)
            elif line.startswith(('@error ','@result ','@observation ')) and len(line)<64000:
                field,v=line.split(' ',1);v=json.loads(v)
                if field=='@observation':r['observations'].append(v)
                else:r[field[1:]]=v
        if not r.get('result') and not r.get('error'):r['shell_error']=[s for s in p.stderr.decode(errors='replace').splitlines() if re.fullmatch(r'a02-namespace line=\d+ exit=\d+',s)]
        r['sources_unchanged']=all(sha(ROOT/k)==v for k,v in pins.items());assert r['sources_unchanged']
    finally:
        try:_check_cleanup(wsl,name,ns or '');r['cleanup_verified']=True
        finally:(dest/'receipt.json').write_text(json.dumps(r,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
    print('exit',r.get('exit'),'result',r.get('result',{}).get('status'),'error',r.get('error'),'cleanup',r['cleanup_verified']);return 0 if ns and r['exit']==0 and r.get('result') else 2
if __name__=='__main__':sys.exit(run(*sys.argv[1:]))
