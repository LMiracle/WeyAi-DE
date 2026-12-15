from pathlib import Path
import base64,json,os,subprocess as sp,sys,time,traceback
sys.path.insert(0,'/svc');import engine
P=Path('/work');active=Path('/image');need=engine._need

def main(f):
    mode=Path('/qa-mode').read_text();need(os.geteuid()==os.getuid()!=0 and {p.name for p in P.iterdir()}==set(),'EMPTY_WORK');link=P/'.cache'/engine.SYSTEM;link.parent.mkdir(parents=True);link.symlink_to(active/engine.SYSTEM);(P/'tmp').mkdir();env={'HOME':'/work','DSH_HOME':'/work/dsh','TMPDIR':'/work/tmp','NARB_NATIVE_CACHE_DIR':'/image/immutable-native','PATH':'/usr/bin:/bin','DSH_TELEMETRY_DISABLED':'1'};exe=active/engine.EXE;port=f.get('port',1);provider={'displayName':'Fixture only','api':'openai-completions','baseURL':f'http://127.0.0.1:{port}/v1','headers':{'Authorization':'None'},'models':[{'id':'file-read-pilot','input':['text'],'contextWindow':16384,'maxTokens':512}]};profile=P/'settings.json';profile.write_text(json.dumps([{'id':x,'disabled':True} for x in engine.OFF]+[{'id':'attachment-local','config':{'dshHome':'/work/dsh' if mode=='seed' else '/copy/dsh'}},{'id':'system-prompt','config':{'includeHarnessIdentity':False,'includeRuntimeContext':False,'personaPrefix':'Synthetic file check.'}},{'insert':[{'id':'fixture-model','name':'@deepseek-ai/dsh-llm-pi-ai','config':{'providers':{'local-file':provider}}},{'id':'fixture-file-read','name':'/svc/fixture-plugin.mjs'}]}]));p=sp.Popen([str(exe),'--profile','sdk-minimal','--patch',str(profile)],env=env,cwd=P,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,bufsize=0,umask=0o077);start=time.monotonic_ns();methods=[]
    try:
        need(os.path.samefile(f'/proc/{p.pid}/exe',exe),'WRONG_EXE');wire=engine._Wire(p,time.monotonic()+45,f['session']);
        def rpc(m,v):methods.append(m);return wire.rpc(m,v)
        info=rpc('initialize',dict(cwd='/work',provider='local-file',model='file-read-pilot',maxTokens=512));need(info['serverInfo']['name']=='deepseek-harness-sdk-runtime','INIT');out=json.loads((P/'out.json').read_bytes());mid=None
        if mode=='seed':
            if not out['ok']:raise ValueError('SAVE_'+out['error']);
            mid=rpc('session/prompt',dict(sessionId=f['session'],contentBlocks=[{'type':'text','text':'Confirm test file.'},{'type':'file','attachment':out['ref']}]))['messageId'];need(rpc('session/wait',{'sessionId':f['session']})=={} and engine._result(wire.events,mid)=='FILE_OK','SEED_TURN')
        need(rpc('shutdown',{})=={},'STOP');p.stdin.close();need(p.wait(timeout=6)==0,'EXIT');return dict(out=out,message=mid,methods=methods,start=start,exit_at=time.monotonic_ns(),sdk_exit=0,uid=os.getuid(),executable=str(exe))
    finally:
        if p.poll() is None:p.kill();p.wait(timeout=5)
        p.stdin.close();p.stdout.close()
if __name__=='__main__':
    try:r=main(json.load(sys.stdin));rc=0
    except Exception as e:r=dict(error=str(e) if str(e).isascii() and len(str(e))<80 else type(e).__name__,sites=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(e.__traceback__)[-4:]]);rc=2
    print(json.dumps(r));sys.exit(rc)
