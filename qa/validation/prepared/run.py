"""A local QA-only prepared-draft crash with active and departed recipients. No DSH cache required."""
import hashlib,json,os,re,secrets,subprocess,sys
from pathlib import Path
H=Path(__file__).resolve().parent;R=H.parents[2];sys.path.insert(0,str(H));from verify import check

def main():
    assert __debug__ and sys.platform=='win32';n=secrets.token_hex(8);mount=H/('ns-'+n);out=R/'qa/evidence'/('verify13-prepared-'+n);out.mkdir();mount.mkdir()
    files=[*H.glob('*.py'),*H.glob('*.mjs'),H.parent/'recovery/isolated.sh',R/'de-client/conversation/current-authority.mjs',*(R/'de-client/transport').glob('*.mjs'),*(R/'de-client/tools/weekly-sales').glob('*.mjs'),*(R/'qa/spikes/t03-im-bridge'/x for x in ['materialize.py','host.ts','http.mjs']),R/'de-im/upstream.lock.json',*(R/'qa/fixtures/sales-week'/x for x in ['expected.json','sales.csv','refunds.csv'])]
    def pins():return {f.relative_to(R).as_posix():hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    r={'level':'real Cumora/PostgreSQL + SQLite recovery and sales core; QA driver, no DSH or final install','outcome':'FAIL','inputs':pins(),'events':[],'markers':[]};print(out.relative_to(R),flush=True)
    cmd=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04','--exec','/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/bin','LANG=C.UTF-8','timeout','-k','3','220','unshare','--mount','--propagation','private','--net','--ipc','--pid','--fork','--kill-child','--mount-proc','/usr/bin/python3','-I','-B','qa/validation/prepared/namespace.py',n]
    try:
        p=subprocess.run(cmd,env={k:os.environ[k] for k in ['SystemRoot','WINDIR']},cwd=R,capture_output=True,timeout=245);r['exit']=p.returncode
        for line in p.stdout.decode('utf8').splitlines():
            if line.startswith('{'):r['events'].append(json.loads(line))
            elif re.fullmatch(r'@[a-z_]+|cache_blobs=\d+ npm=\d+ deb=\d+',line):r['markers'].append(line)
        assert r['inputs']==pins();r['counts']=check(r);r['outcome']='PASS_INTEGRATION'
    finally:
        mount.rmdir();(out/'receipt.json').write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf8');print(r['outcome'],r.get('exit'),r['markers'],[(v['event'],v.get('stage')) for v in r['events']],flush=True)
if __name__=='__main__':main()
