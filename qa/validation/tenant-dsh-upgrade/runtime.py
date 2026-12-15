from hashlib import file_digest
from pathlib import Path
import json,os,re,subprocess as sp,sys,time,traceback
sys.path.insert(0,'/svc');import engine
P=Path('/work');active=Path('/image');need=engine._need

def main(frame):
    mode=Path('/qa-mode').read_text();seed=mode=='seed';need(mode in ('seed','upgrade') and os.getuid()==os.geteuid()!=0,'ROLE');sid=frame['session'];need(re.fullmatch('de-[0-9a-f]{24}',sid) and type(frame['port']) is int and 0<frame['port']<65536,'FRAME');pin=frame['pin'];exe=active/engine.EXE;need(os.statvfs(exe).f_flag&os.ST_RDONLY,'IMAGE_MOUNT');
    with exe.open('rb') as f:need(file_digest(f,'sha256').hexdigest()==pin['sha256'],'ELF_PIN')
    (P/'tmp').mkdir();env={'HOME':'/work','DSH_HOME':'/work/dsh','TMPDIR':'/work/tmp','PATH':'/usr/bin:/bin','DSH_TELEMETRY_DISABLED':'1'}
    if (active/engine.SYSTEM).is_file():
        link=P/'.cache'/engine.SYSTEM;link.parent.mkdir(parents=True);link.symlink_to(active/engine.SYSTEM);env['NARB_NATIVE_CACHE_DIR']='/image/immutable-native'
    version=sp.run([str(exe),'--version'],cwd=P,env=env,stdin=sp.DEVNULL,capture_output=True,timeout=15,check=True).stdout.decode().strip();need(version==pin['version'],'WRONG_CLI')
    provider={'displayName':'Fixture only','api':'openai-completions','baseURL':f"http://127.0.0.1:{frame['port']}/v1",'headers':{'Authorization':'None'},'models':[{'id':'file-read-pilot','input':['text'],'contextWindow':16384,'maxTokens':512}]};config=[{'id':x,'disabled':True} for x in engine.OFF]+[{'id':'attachment-local','config':{'dshHome':'/work/dsh' if seed else '/copy/dsh'}},{'id':'system-prompt','config':{'includeHarnessIdentity':False,'includeRuntimeContext':False,'personaPrefix':'Synthetic upgrade test.'}},{'insert':[{'id':'qa-model','name':'@deepseek-ai/dsh-llm-pi-ai','config':{'providers':{'local-file':provider}}},{'id':'qa-upgrade','name':'/svc/upgrade-probe.mjs'}]}];profile=P/'profile.json';profile.write_text(json.dumps(config));p=sp.Popen([str(exe),'--profile','sdk-minimal','--patch',str(profile)],env=env,cwd=P,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,bufsize=0,umask=0o077);start=time.monotonic_ns();steps=[]
    try:
        live=os.readlink(f'/proc/{p.pid}/exe');need(live==str(exe) and os.path.samefile(f'/proc/{p.pid}/exe',exe),'LIVE_ELF');wire=engine._Wire(p,time.monotonic()+55,sid)
        def rpc(k,data):steps.append(k);return wire.rpc(k,data)
        info=rpc('initialize',dict(cwd='/work',provider='local-file',model='file-read-pilot',maxTokens=512))['serverInfo'];need(info['name']=='deepseek-harness-sdk-runtime','SDK_INIT');result=json.loads((P/'report.json').read_bytes());
        if not result.get('ok'):raise ValueError('PROBE_'+result['phase'].upper()+'_'+result['code'])
        if seed:mid=rpc('session/prompt',dict(sessionId=sid,contentBlocks=[dict(type='text',text='Confirm test file.'),dict(type='file',attachment=result['ref'])]))['messageId']
        else:
            need(rpc('session/resume',{'sessionId':sid})=={},'RESUME');need(rpc('session/working-directory/get',{'sessionId':sid})=={'cwd':'/work'},'CWD');mid=result['projection']['message']
        need(rpc('session/wait',{'sessionId':sid})=={},'WAIT');need(rpc('shutdown',{})=={},'STOP');p.stdin.close();need(p.wait(timeout=8)==0,'EXIT');need((engine._result(wire.events,mid)=='FILE_OK') if seed else not wire.events,'EXECUTION_WITNESS');return dict(report=result,cli=version,sha256=pin['sha256'],live=live,ino=exe.stat().st_ino,device=exe.stat().st_dev,session=sid,message=mid,start=start,exited=time.monotonic_ns(),sdk_exit=0,methods=steps,wire_events=[e['type'] for e in wire.events],uid=os.geteuid())
    finally:
        if p.poll() is None:p.kill();p.wait(timeout=5)
        p.stdout.close();p.stdin.close()
if __name__=='__main__':
    try:r=main(json.load(sys.stdin));rc=0
    except Exception as e:r=dict(error=str(e) if re.fullmatch('[A-Za-z0-9_:/-]{1,90}',str(e)) else type(e).__name__,sites=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(e.__traceback__)[-4:]]);rc=2
    print(json.dumps(r));sys.exit(rc)
