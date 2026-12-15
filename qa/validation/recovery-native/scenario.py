"""One local process crash. No live mode, credentials, writable dependency cache, or service package."""
import base64
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess as sp
import sys
import tempfile
import threading
import traceback

H=Path(__file__).resolve().parent; R=H.parents[2]; sys.path.insert(0,str(H))
from verify import check
from one_turn import one

def main():
    assert __debug__ and sys.platform=='win32' and len(sys.argv)==1 and H.drive.upper()=='D:'
    nonce=secrets.token_hex(8); out=R/'qa/evidence'/('verify13-recovery-native-'+nonce);out.mkdir()
    print(out.relative_to(R).as_posix(),flush=True)
    log=out/'raw.jsonl';receipt=out/'receipt.json'; stage='setup'; p=None
    record=dict(result='BLOCKED',namespaceMarkers=[],nonce=nonce,scope='Single synthetic QA DM; no live model, end-user install or release candidate')
    def save():receipt.write_text(json.dumps(record,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
    def raw(v):
        if 'snapshotB64' in v:
            assert v['event'] in ('before-exit','after-exit','reconciled');b=base64.b64decode(v.pop('snapshotB64'),validate=True);assert b.startswith(b'SQLite format 3\x00') and len(b)<131072
            name=v['event']+'.sqlite';(out/name).write_bytes(b);v['snapshot']={'file':name,'sha256':hashlib.sha256(b).hexdigest()}
        with log.open('a',encoding='utf8') as f:f.write(json.dumps(v,ensure_ascii=False)+'\n');f.flush();os.fsync(f.fileno())
        return v
    system=os.environ['SystemRoot'];wsl=Path(system)/'System32/wsl.exe';cache=os.environ['LOCALAPPDATA']; docker=Path(os.environ['ProgramFiles'])/'Docker/Docker/resources/bin/docker.exe';assert docker.is_file()
    with tempfile.TemporaryDirectory(prefix='work-',dir=H) as temp:
        work=Path(temp); cfg=work/'docker-empty';cfg.mkdir(); mount=H/('ns-'+nonce);mount.mkdir()
        # CLI gets only the fixed local Linux daemon, an empty config and disposable D: homes.
        env=dict(SystemRoot=system,WINDIR=system,PATH=str(docker.parent)+os.pathsep+str(wsl.parent),LOCALAPPDATA=cache,HOME=temp,USERPROFILE=temp,TEMP=temp,TMP=temp,DOCKER_CONFIG=str(cfg),DOCKER_HOST='npipe:////./pipe/dockerDesktopLinuxEngine')
        os.environ.clear();os.environ.update(env)
        try:
            stage='fixed-local-image';from host import RT, RUNTIME, SYSTEM
            record['pins']={'dshRuntimeSHA256':RUNTIME,'builtinSHA256':RT['BINDING'],'systemSHA256':SYSTEM,'imageID':RT['IMAGE']}
            record['command']='python -I -B -X utf8 qa/validation/recovery-native/scenario.py'
            files=[*H.glob('*.py'),*H.glob('*.mjs'),H.parent/'recovery/isolated.sh',H.parent/'conversations/native.py',R/'de-client/transport/recovery.mjs',R/'de-client/transport/window.mjs']
            record['inputs']={f.relative_to(R).as_posix():hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(files)}
            image=sp.run([docker,'image','inspect','--format','{{.Id}}',RT['IMAGE']],capture_output=True,timeout=12);record['imageInspectExit']=image.returncode;assert image.returncode==0 and image.stdout.decode().strip()==RT['IMAGE']
            stage='namespace';cmd=[wsl,'-d','Ubuntu-22.04','--exec','/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/bin','LANG=C.UTF-8','timeout','-k','3','320','unshare','--mount','--propagation','private','--net','--ipc','--pid','--fork','--kill-child','--mount-proc','/usr/bin/python3','-I','-B','qa/validation/recovery-native/namespace.py',nonce]
            p=sp.Popen(cmd,cwd=R,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE,env={'SystemRoot':system,'WINDIR':system});q=queue.Queue()
            def pump():
                for line in p.stdout:q.put(line)
                q.put(None)
            threading.Thread(target=pump,daemon=True).start()
            def read():
                data=q.get(timeout=170);assert data and len(data)<180000,'NAMESPACE_STREAM_ENDED';return data.decode('utf8').strip()
            def frame(tag):
                nonlocal stage
                stage=tag;msg=read()
                if re.fullmatch('@[a-z_]+',msg):record['namespaceMarkers'].append(msg);raise ValueError(msg)
                x=raw(json.loads(msg));assert x['event']==tag,'UNEXPECTED_'+x['event'];return x
            def send(op,**kwargs):p.stdin.write((json.dumps(dict(op=op,**kwargs))+'\n').encode());p.stdin.flush()
            for pattern in ('@isolated',r'cache_blobs=\d+ npm=246 deb=4'):
                s=read();record['namespaceMarkers'].append(s);assert re.fullmatch(pattern,s)
            frame('ready');source=frame('prompt')['source'];stage='native-tool-turn'
            with one(source,work) as (proof,finish):
                raw(proof);record['nativeRuntime']=proof['runtime'];send('answer',text=proof['answer']);frame('before-exit');send('crash');frame('after-exit');send('restart');frame('restarted');frame('reconciled');stage='native-shutdown';raw(finish())
            stage='namespace-exit';p.stdin.close();record['namespaceExit']=p.wait(timeout=30);assert record['namespaceExit']==0
            stage='verify';save();record.update(check(out));stage='complete'
        except Exception as e:
            record.update(stage=stage,error=str(e) if re.fullmatch('[@a-zA-Z_0-9:-]{1,90}',str(e)) else type(e).__name__,location=[Path(t.filename).name+':'+str(t.lineno) for t in traceback.extract_tb(e.__traceback__)[-5:]])
        finally:
            if p:
                if not p.stdin.closed:p.stdin.close()
                try:p.wait(timeout=12)
                except sp.TimeoutExpired:p.terminate();p.wait(timeout=12)
                record['namespaceExit']=p.returncode;p.stdout.close();p.stderr.close()
            mount.rmdir();record['ended']=dt.datetime.now().astimezone().isoformat();save()
    print(json.dumps(record,ensure_ascii=True),flush=True);return int(record['result']!='PASS')

if __name__=='__main__':sys.exit(main())
