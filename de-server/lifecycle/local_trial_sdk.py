"""Verify a single registered fallback ELF and both approved read-only sessions in one process."""
from hashlib import file_digest
from pathlib import Path
import json,os,subprocess as sp,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parent));import engine

def require(x):
    if not x:raise ValueError('READBACK_REFUSED')

def main(f):
    home=Path('/work');active=Path('/programs/previous');exe=active/engine.EXE;pin=f['pin'];items=f['items'];require(os.getuid()==os.geteuid()!=0 and all(os.statvfs(p).f_flag&os.ST_RDONLY for p in (exe,'/work/dsh/sessions','/copy','/svc/local_trial_sdk.py','/svc/local_trial_files.mjs','/svc/engine.py')))
    with exe.open('rb') as stream:require(file_digest(stream,'sha256').hexdigest()==pin['sha256'])
    env={'PATH':'/usr/bin:/bin','HOME':'/work','TMPDIR':'/work/tmp','DSH_HOME':'/work/dsh','DSH_TELEMETRY_DISABLED':'1'};(home/'tmp').mkdir();(home/'items.json').write_text(json.dumps(items))
    if (active/engine.SYSTEM).is_file():
        link=home/'.cache'/engine.SYSTEM;link.parent.mkdir(parents=True);link.symlink_to(active/engine.SYSTEM);env['NARB_NATIVE_CACHE_DIR']=str(active/'immutable-native')
    version=sp.run([str(exe),'--version'],capture_output=True,stdin=sp.DEVNULL,env=env,cwd=home,timeout=12,check=True).stdout.decode().strip();require(version==pin['version']);cfg=[{'id':x,'disabled':True} for x in engine.OFF]+[{'id':'attachment-local','config':{'dshHome':'/copy/dsh'}},{'insert':[{'id':'probe-provider','name':'@deepseek-ai/dsh-llm-pi-ai','config':{'providers':{'de-probe':{'displayName':'Offline','api':'openai-completions','baseURL':'http://127.0.0.1:1/v1','models':[{'id':'offline','input':['text'],'contextWindow':16384,'maxTokens':512}]}}}},{'id':'offline-readback','name':'/svc/local_trial_files.mjs'}]}];pfile=home/'fixed.json';pfile.write_text(json.dumps(cfg));p=sp.Popen([str(exe),'--profile','sdk-minimal','--patch',str(pfile)],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,env=env,cwd=home,bufsize=0,umask=0o077)
    try:
        live=os.readlink(f'/proc/{p.pid}/exe');st=os.stat(f'/proc/{p.pid}/exe');require(live==str(exe) and os.path.samestat(st,exe.stat()));wire=engine._Wire(p,time.monotonic()+40,'unused');info=wire.rpc('initialize',dict(cwd='/work',provider='de-probe',model='offline'))['serverInfo'];report=json.loads((home/'readback.json').read_bytes());require(info['name']=='deepseek-harness-sdk-runtime' and report==dict(ok=True,items=items));require(wire.rpc('shutdown',{})=={} and not wire.events);p.stdin.close();rc=p.wait(timeout=5);require(rc==0);return dict(witness=dict(slot='previous',started=True,ready=True,version=version,sha256=pin['sha256'],exit_code=rc),live=live,device=st.st_dev,inode=st.st_ino,uid=os.getuid(),sdk=info,observed_items=report['items'],methods=['initialize','shutdown'])
    finally:
        if p.poll() is None:p.kill();p.wait(timeout=5)
        p.stdout.close();p.stdin.close()
if __name__=='__main__':
    try:buf=sys.stdin.buffer.read(16385);require(0<len(buf)<=16384);print(json.dumps(main(json.loads(buf))))
    except Exception:sys.exit(2)
