"""Run from Windows. Isolate the only writable Linux volumes, network and PIDs; do not stop the distro."""
from pathlib import Path
import base64,hashlib,io,json,os,re,secrets,subprocess as sp,sys,zipfile
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];A02=HERE.parent/'a02-web'
sys.path.insert(0,str(HERE.parent/'release-web'));from seat_fixture import WSL_ENV,_check_cleanup

def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def run(mode):
    assert os.name=='nt' and __debug__ and mode in ('accept','preflight')
    nonce=secrets.token_hex(8);scope='weyai-a03-'+nonce+'.scope';e=ROOT/'qa/evidence'/('a03-web-'+nonce);e.mkdir();print(e.relative_to(ROOT),flush=True)
    wsl=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04','-u','root','--cd',str(ROOT),'--exec',*WSL_ENV]
    # Reuse the exact maintained sandbox recipe, never the A-02 business scenario.
    script=(A02/'namespace.sh').read_text(encoding='utf-8');a='qa/validation/a02-web/scenario.py';assert script.count(a)==1
    script=script.replace(a,'qa/validation/a03-web/scenario.py');files=[p for d in (HERE,A02,ROOT/'de-client/weekly-addon',ROOT/'de-client/tools/weekly-sales',ROOT/'qa/fixtures/sales-week') for p in d.iterdir() if p.is_file() and p.suffix in ('.csv','.py','.ts','.sh','.mjs','.json')];files.extend(p for p in (ROOT/'de-client/distribution/weekly_addon.py',ROOT/'de-server/release/weekly_delivery.py') if p.exists());pins={p.relative_to(ROOT).as_posix():sha(p) for p in files};ns=None
    r=dict(scope=scope,mode=mode,sources=pins,cleanup_verified=False,phases=[])
    try:
        argv=[*wsl,'/usr/bin/systemd-run','--quiet','--scope','--unit='+scope,'--property=MemorySwapMax=0','--property=RuntimeMaxSec=540s','--property=TimeoutStopSec=5s','--','/usr/bin/unshare','--mount','--uts','--pid','--fork','--kill-child','--ipc','--net','--mount-proc','--','/bin/bash','-s','--',mode]
        p=sp.run(argv,input=script.encode(),cwd=ROOT,capture_output=True,timeout=570);r['exit']=p.returncode
        public=None
        for l in p.stdout.decode('utf-8',errors='replace').splitlines():
            if l.startswith('@public ') and len(l)<2000000:public=json.loads(l[8:])
            if re.fullmatch(r'@namespace mnt:\[\d+\]',l):ns=l.split()[1]
            if re.fullmatch(r'@phase [a-z_]{1,64}',l):r['phases'].append(l.split()[1]);print(l)
            if l.startswith(('@result ','@error ')) and len(l)<64000:k,v=l.split(' ',1);r[k[1:]]=json.loads(v)
        r['sources_unchanged']=all(sha(ROOT/n)==v for n,v in pins.items());assert r['sources_unchanged']
        if mode=='accept' and p.returncode==0:
            res=r['result'];assert set(public)=={'weekly.zip','issuer-public.der'};blob,der=[base64.b64decode(public[n],validate=True) for n in ('weekly.zip','issuer-public.der')];assert hashlib.sha256(blob).hexdigest()==res['addon']['addon_sha256'] and len(der)==44 and der.startswith(bytes.fromhex('302a300506032b6570032100')) and hashlib.sha256(der).hexdigest()==res['addon_key_sha256'];assert set(zipfile.ZipFile(io.BytesIO(blob)).namelist())=={'weekly_engine.py','weekly_resident.py','aggregate.mjs','core.mjs','dsh.mjs','manifest.json','manifest.sig'}
            for n,b in [('weekly.zip',blob),('issuer-public.der',der)]:
                with (e/n).open('xb') as f:f.write(b)
        if not ns:r['namespace_errors']=[l for l in p.stderr.decode(errors='replace').splitlines() if re.fullmatch(r'a02-namespace line=\d+ exit=\d+',l)]
    finally:
        try:_check_cleanup(wsl,scope,ns);r['cleanup_verified']=True
        finally:(e/'receipt.json').write_text(json.dumps(r,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    ok=ns and r['exit']==0 and r.get('result');print(ok['status'] if ok else r.get('error',{}).get('code','NO_RECEIPT'),'cleanup',r['cleanup_verified']);return 0 if ok else 2

if __name__=='__main__':sys.exit(run(sys.argv[1]))
