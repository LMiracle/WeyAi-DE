"""Local-only. identity exercises the new entry separately; joined/replay require the assembled signed release."""
import hashlib,json,os,re,secrets,subprocess as sp,sys
from pathlib import Path
H=Path(__file__).resolve().parent;R=H.parents[2]
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def main():
    assert __debug__ and sys.platform=='win32' and len(sys.argv) in (2,3);mode=sys.argv[1];assert mode in ('identity','joined','replay') and ((len(sys.argv)==3)==(mode=='replay'))
    nonce=secrets.token_hex(8);out=R/'qa/evidence'/('verify13-installed-'+nonce);mnt=H/('ns-'+nonce);out.mkdir();mnt.mkdir();print(out.relative_to(R),flush=True);env={k:os.environ[k] for k in ('SystemRoot','WINDIR')};wsl=[str(Path(env['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04','--exec','/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/bin','LANG=C.UTF-8'];files=[H/f for f in ('namespace.py','run.py','readback.py','human.mjs')]+[R/'de-client/employee/employee.py',R/'de-client/distribution/install.py'];record=dict(result='FAIL',mode=mode,events=[],markers=[],inputs={});layer=out/'layer'
    if mode!='identity':files.extend([R/'de-client/employee/engine.py',R/'de-client/distribution/employee_release.py'])
    try:
        record['inputs']={p.relative_to(R).as_posix():sha(p) for p in files};uts=sp.check_output(wsl+['readlink','/proc/self/ns/uts'],env=env,text=True).strip();assert re.fullmatch(r'uts:\[\d+\]',uts);more=[]
        if mode=='replay':
            tag=sys.argv[2];assert re.fullmatch('verify13-installed-[0-9a-f]{16}',tag);prev=R/'qa/evidence'/tag;origin=json.loads((prev/'receipt.json').read_bytes());assert origin['mode']=='joined' and origin['result']=='PASS_INTEGRATION';layer=prev/'layer';assert sha(layer/'employee.zip')==origin['layer_sha256'] and sha(layer/'root.der')==origin['trust_sha256'];more=[tag]
        cmd=wsl+['timeout','-k','4','260','unshare','--mount','--propagation','private','--uts','--net','--ipc','--pid','--fork','--kill-child','--mount-proc','/usr/bin/python3','-I','-B','qa/validation/installed-dm/namespace.py',nonce,mode,uts,*more];proc=sp.run(cmd,cwd=R,env=env,capture_output=True,timeout=288);record['exit']=proc.returncode
        for s in proc.stdout.decode('utf8').splitlines():
            if re.fullmatch(r'@[a-z_]+|cache_blobs=\d+ npm=\d+ deb=\d+',s):record['markers'].append(s)
            elif s.startswith('{'):record['events'].append(json.loads(s))
        ev=record['events'];print(record['markers'],[(e['event'],e.get('stage'),e.get('code')) for e in ev],flush=True);assert proc.returncode==0 and record['markers'][-1]=='@clean_exit';assert [v['event'] for v in ev]==['unassigned-denied','online']+(['business'] if mode!='identity' else [])+['employee-exit','sql'];assert ev[1]['entrySha']==record['inputs']['de-client/employee/employee.py'] and ev[1]['computer']==ev[-1]['assignment'][0]['computer']
        if mode!='identity':
            assert ev[2]['hist']==ev[-1]['rows'] and ev[2]['modelRequests']==1 and ev[2]['posted']['engine']['sdk_exit']==0;record['layer_sha256']=sha(layer/'employee.zip');record['trust_sha256']=sha(layer/'root.der')
        assert all(sha(R/p)==v for p,v in record['inputs'].items());record['result']='PASS_INTEGRATION'
    finally:
        mnt.rmdir();(out/'receipt.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf8');print(record['result'],flush=True)
if __name__=='__main__':main()
