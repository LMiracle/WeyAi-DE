from hashlib import sha256
from pathlib import Path
import json,os,re,subprocess as sp,sys,time,traceback
sys.path.insert(0,'/svc');import engine,tenant_worker,cold_session as cs
home=Path('/work');active=Path('/image');H=lambda b:sha256(b).hexdigest();need=engine._need

def main(mode,frame):
    need(os.getuid()==os.geteuid()!=0,'UID')
    if mode=='profile':
        prof=tenant_worker.active_profile(frame);return dict(memory_sha256=H(prof['memory'].encode()),persona=tenant_worker.instructions(prof))
    sid=frame['session'];reg=frame.get('pins');exe=active/engine.EXE;need(os.statvfs(exe).f_flag&os.ST_RDONLY and re.fullmatch('de-[0-9a-f]{24}',sid),'RUNTIME');link=home/'.cache'/engine.SYSTEM;link.parent.mkdir(parents=True);link.symlink_to(active/engine.SYSTEM);env={'HOME':'/work','TMPDIR':'/work/tmp','DSH_HOME':'/work/dsh','PATH':'/usr/bin:/bin','NARB_NATIVE_CACHE_DIR':'/image/immutable-native','DSH_TELEMETRY_DISABLED':'1'};(home/'tmp').mkdir();deadline=time.monotonic()+55;persona=frame['persona'];port=frame['port'];methods=[];endpoints=[];profile=home/'settings.json'
    def invoke(base,cold):
        provider={'displayName':'Synthetic','api':'openai-completions','baseURL':base,'headers':{'Authorization':'None'},'models':[{'id':'deployment-chat','input':['text'],'contextWindow':16384,'maxTokens':512}]};profile.write_text(json.dumps([{'id':n,'disabled':True} for n in engine.OFF]+[{'id':'system-prompt','config':{'includeHarnessIdentity':False,'includeRuntimeContext':False,'personaPrefix':persona}},{'insert':[{'id':'de-pi','name':'@deepseek-ai/dsh-llm-pi-ai','config':{'providers':{'de-local':provider}}}]}]),encoding='utf8');p=sp.Popen([str(exe),'--profile','sdk-minimal','--patch',str(profile)],cwd=home,env=env,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,bufsize=0,umask=0o077);booted=time.monotonic_ns();seen=[]
        try:
            live=os.readlink(f'/proc/{p.pid}/exe');need(live==str(exe),'ELF');wire=engine._Wire(p,deadline,sid)
            def rpc(k,params):methods.append(k);return wire.rpc(k,params)
            init=rpc('initialize',dict(cwd='/work',provider='de-local',model='deployment-chat',maxTokens=512));need(init['serverInfo']['name']=='deepseek-harness-sdk-runtime','INIT')
            if not cold:mid=rpc('session/prompt',dict(sessionId=sid,contentBlocks=[dict(type='text',text=frame['question'])]))['messageId']
            else:
                need(rpc('session/resume',{'sessionId':sid})=={},'RESUME');need(rpc('session/working-directory/get',{'sessionId':sid})=={'cwd':'/work'},'RESTORED_CWD');mid=reg['message_id']
            need(rpc('session/wait',{'sessionId':sid})=={} and rpc('shutdown',{})=={},'SDK_STOP');p.stdin.close();rc=p.wait(timeout=6);need(rc==0,'SDK_EXIT');seen=[e['type'] for e in wire.events]
            if cold:need(not seen,'UNEXPECTED_COLD_EXECUTION');reply=None
            else:reply=engine._result(wire.events,mid)
            return dict(methods=methods,live_exe=live,exit=rc,booted=booted,reaped=time.monotonic_ns(),work_inode=home.stat().st_ino,mount_namespace=os.readlink('/proc/self/ns/mnt'),message_id=mid,answer_hash=H(reply.encode()) if reply else None,observed_turn_events=seen,uid=os.getuid())
        finally:
            if p.poll() is None:p.kill();p.wait(timeout=4)
            p.stdin.close();p.stdout.close()
    if mode=='write':
        with engine._guard(port,frame['question'],deadline,persona=persona,home=home) as (base,guard):v=invoke(base,False);need(guard['requests']==1 and not guard['error'],'SCRIPTED_MODEL');return v
    need(mode=='cold','MODE');return invoke('http://127.0.0.1:'+str(port)+'/v1',True)
if __name__=='__main__':
    try:out=main(sys.argv[1],json.load(sys.stdin));rc=0
    except Exception as exc:
        s=str(exc);out=dict(error=s if re.fullmatch(r'[A-Za-z_/-]{1,80}',s) else type(exc).__name__,sites=[f'{Path(i.filename).name}:{i.lineno}' for i in traceback.extract_tb(exc.__traceback__)[-4:]]);rc=2
    print(json.dumps(out));sys.exit(rc)
