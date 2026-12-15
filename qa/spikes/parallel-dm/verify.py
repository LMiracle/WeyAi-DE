"""Windows/WSL test driver. Synthetic dual IM + DSH on one instance; output only metadata."""
import ctypes,json,os,queue,re,runpy,secrets,subprocess,sys,threading,time
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];REL=HERE.relative_to(ROOT).as_posix()
D=runpy.run_path(str(HERE/'parallel_turns.py')); need=D['need']

def run(mode):
    if mode=='--dry-dsh':
        inputs=[{'org_id':'A','employee':'A-sales','author':u,'conversation':'dm-'+u,'message_id':'m-'+u,'text':'Reply with only DE-'+secrets.token_hex(8)+'.'} for u in ('A-requester','A-manager')]
        return D['turns'](inputs,gate_only=True)
    need(mode in ('--live','--im-fixture'),'unknown_mode');mount=HERE/'mount';mount.mkdir(exist_ok=True);need(not mount.is_symlink() and not any(mount.iterdir()),'invalid_mount');buf=ctypes.create_unicode_buffer(32768);n=ctypes.windll.kernel32.GetSystemDirectoryW(buf,len(buf));need(0<n<len(buf),'system_directory');sysdir=Path(buf.value);org_env={'SystemRoot':str(sysdir.parent),'WINDIR':str(sysdir.parent)}
    nonce=secrets.token_hex(8);cmd=[str(sysdir/'wsl.exe'),'-d','Ubuntu-22.04','--exec','/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/bin','LANG=C.UTF-8','timeout','-k','4','360','unshare','--mount','--propagation','private','--net','--pid','--fork','--kill-child','--mount-proc','/bin/bash','--noprofile','--norc',REL+'/isolated.sh',nonce];proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,cwd=ROOT,env=org_env);cq=queue.Queue()
    def read():
        for raw in proc.stdout:cq.put(raw.strip())
        cq.put(None)
    threading.Thread(target=read,daemon=True).start()
    def frame(seconds):
        try:x=cq.get(timeout=seconds)
        except queue.Empty:raise ValueError('bounded_IM_timeout') from None
        need(x and len(x)<4000,'bad_IM_frame');txt=x.decode('utf8');
        if txt.startswith('@failed') or txt=='@host_setup_failed':raise ValueError(txt[:64] if re.fullmatch(r'@[A-Za-z_]+',txt) else 'IM_failed')
        return txt
    try:
        need(frame(20)=='@isolated','namespace');need(re.fullmatch(r'cache_blobs=\d+ npm=246 deb=4',frame(140)),'im_sources');record=json.loads(frame(80));need(record.get('event')=='inputs','im_observe');inputs=record['inputs'];D['B']['bind'](inputs);need(inputs[0]['text']!=inputs[1]['text'] and any(v['text']=='Reply with only DE-'+nonce+'.' for v in inputs),'nonce_binding')
        if mode=='--im-fixture':
            replies=[{'conversation':v['conversation'],'message_id':v['message_id'],'answer':v['text'].split()[-1][:-1]} for v in reversed(inputs)];proof={'scope':'locally supplied answer; no model'}
        else:replies,proof=D['turns'](inputs)
        proc.stdin.write((json.dumps({'replies':replies})+'\n').encode());proc.stdin.flush();proc.stdin.close();need(frame(40)=='@views_ok','IM_history');out=json.loads(frame(20));need(out.get('event')=='verified' and out.get('sqlVerified') is True,'sql_result');need({(r['conversation'],r['message_id'],r['author']) for r in inputs}=={(r['conversation'],r['message_id'],r['author']) for r in out['rows']},'sql_vs_source');need(len(set(r['answer_id'] for r in out['rows']))==2,'reply_id_collision');rc=proc.wait(timeout=20);need(rc==0,'namespace_exit');return {'scope':mode,'im':out,'dsh':proof,'exit':rc}
    finally:
        if not proc.stdin.closed:proc.stdin.close()
        if proc.poll() is None:
            try:proc.wait(timeout=12)
            except subprocess.TimeoutExpired:proc.terminate();proc.wait(timeout=8)
if __name__=='__main__':
    try:print(json.dumps(run(sys.argv[1]),ensure_ascii=True));sys.exit(0)
    except Exception as err:
        code=str(err);print(json.dumps({'failure':code if isinstance(err,ValueError) and re.fullmatch(r'[@A-Za-z0-9_=:\-]{1,180}',code) else type(err).__name__}));sys.exit(1)
