from hashlib import file_digest
from pathlib import Path
import json,os,re,select,subprocess as sp,sys,tempfile,time,traceback
sys.path.insert(0,'/svc');import engine
P=Path('/work');active=Path('/image');need=engine._need

def line(w):
    while b'\n' not in w.buf:
        w.ready();b=os.read(w.p.stdout.fileno(),32768);need(b,'SDK_EOF');w.total+=len(b);w.buf.extend(b);need(len(w.buf)<262144 and w.total<1048576,'SDK_FRAME')
    l,_,w.buf=w.buf.partition(b'\n');return json.loads(l)

def main(f):
    mode=Path('/role').read_text();seed=mode=='seed';need(mode in ('seed','publish','cold') and os.getuid()==os.geteuid()!=0,'SCOPE');sid=f['session'];exe=active/engine.EXE;pin=f['binary'];need(os.statvfs(exe).f_flag&os.ST_RDONLY,'READONLY_BIN');
    with exe.open('rb') as fh:need(file_digest(fh,'sha256').hexdigest()==pin['sha256'],'BAD_ELF')
    # Each process has a new runtime home/cache. Only the explicitly mounted corpus is shared.
    (P/'tmp').mkdir();env={'HOME':'/work','DSH_HOME':'/work/dsh','TMPDIR':'/work/tmp','PATH':'/usr/bin:/bin','DSH_TELEMETRY_DISABLED':'1'}
    if (active/engine.SYSTEM).is_file():
        link=P/'.cache'/engine.SYSTEM;link.parent.mkdir(parents=True);link.symlink_to(active/engine.SYSTEM);env['NARB_NATIVE_CACHE_DIR']='/image/immutable-native'
    ver=sp.run([str(exe),'--version'],env=env,cwd=P,stdin=sp.DEVNULL,capture_output=True,timeout=14);need(ver.returncode==0 and ver.stdout.decode().strip()==pin['version'],'VERSION');provider={'displayName':'Offline peer','api':'openai-completions','baseURL':f"http://127.0.0.1:{f['port']}/v1",'headers':{'Authorization':'None'},'models':[{'id':'file-read-pilot','input':['text'],'contextWindow':16384,'maxTokens':512}]};insert=[{'id':'lab-model','name':'@deepseek-ai/dsh-llm-pi-ai','config':{'providers':{'local-version':provider}}}];
    if mode=='cold':need(os.statvfs(P/'dsh/sessions').f_flag&os.ST_RDONLY and not os.statvfs(P/'dsh').f_flag&os.ST_RDONLY,'FROZEN_SESSIONS_ONLY')
    if not seed:insert.append({'id':'lab-observer','name':'/svc/native-probe.mjs'})
    cfg=[{'id':k,'disabled':True} for k in engine.OFF]+[{'id':'system-prompt','config':{'includeHarnessIdentity':False,'includeRuntimeContext':False,'personaPrefix':'Local generation verification.'}},{'insert':insert}];profile=P/'settings.json';profile.write_text(json.dumps(cfg));p=sp.Popen([str(exe),'--profile','sdk-minimal','--patch',str(profile)],env=env,cwd=P,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,bufsize=0,umask=0o077);start=time.monotonic_ns();methods=[]
    try:
        need(os.path.samefile(f'/proc/{p.pid}/exe',exe),'LIVE_ELF');wire=engine._Wire(p,time.monotonic()+50,sid)
        def rpc(k,v):methods.append(k);return wire.rpc(k,v)
        need(rpc('initialize',dict(cwd='/work',provider='local-version',model='file-read-pilot',maxTokens=512))['serverInfo']['name']=='deepseek-harness-sdk-runtime','INIT');mid=None;obs=None
        if seed:
            mid=rpc('session/prompt',dict(sessionId=sid,contentBlocks=[dict(type='text',text='Confirm test file.')]))['messageId'];need(re.fullmatch('[A-Za-z0-9_.:-]{1,160}',mid),'MSG');
            # 0.1.5-rc.1 does not offer session/wait: consume its actual terminal event.
            while not any(e['type']=='turn/end' for e in wire.events):
                msg=line(wire)
                if msg.get('method')=='session.event':
                    par=msg['params'];need(par['sessionId']==sid,'SESSION');e=par['event'];need(not e['type'].startswith(('tool/','tool-call/','job/','subagent/')),'SIDE_EFFECT');
                    if e['type'] in ('agent/inbox/spliced','assistant/message','turn/end'):wire.events.append(e)
            need(engine._result(wire.events,mid)=='FILE_OK','SEED_TURN')
        else:obs=json.loads((P/'report.json').read_bytes())
        need(rpc('shutdown',{})=={},'STOP');p.stdin.close();need(p.wait(timeout=8)==0,'EXIT');need(seed or not wire.events,'NEW_EVENTS');return dict(cli=pin['version'],sha256=pin['sha256'],live=str(exe),ino=exe.stat().st_ino,device=exe.stat().st_dev,session=sid,message=mid,start=start,exited=time.monotonic_ns(),sdk_exit=0,methods=methods,wire_events=[e['type'] for e in wire.events],uid=os.getuid(),observation=obs)
    finally:
        if p.poll() is None:p.kill();p.wait(timeout=5)
        p.stdin.close();p.stdout.close()
if __name__=='__main__':
    try:r=main(json.load(sys.stdin));rc=0
    except Exception as e:r=dict(error=str(e) if re.fullmatch('[A-Za-z0-9_:/-]{1,90}',str(e)) else type(e).__name__,sites=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(e.__traceback__)[-4:]]);rc=2
    print(json.dumps(r));sys.exit(rc)
