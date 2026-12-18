"""Versioned DSH SDK process. No task routing or model/tool loop here."""
import hashlib,json,os,re,selectors,signal,subprocess,tarfile,time
from pathlib import Path

def validate(archive,lock):
    with archive.open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=lock['sha256']: raise ValueError('RUNTIME_DIGEST')
    with tarfile.open(archive) as tar:
        manifest=tar.extractfile('runtime.json')
        if manifest is None or json.load(manifest)!={k:v for k,v in lock.items() if k!='sha256'}:raise ValueError('RUNTIME_LOCK')

HANDOFF='skill:sales-handoff@1.0.0'
SKILL_SHA='d5985395d15952f8d0064827b0b1bea454f72e5a0655904ddcd45cc47b5d7f9c'
HANDOFF2='skill:sales-handoff@1.1.0'
SKILLS={HANDOFF:('/opt/de-skills',SKILL_SHA),HANDOFF2:('/opt/de-sales-v2','ffb86aa40d078284dbf5f8c2d3ced6c3084409df5fa79f0e002890bf3f474ef9')}
def verify_skill(k):
    directory,digest=SKILLS[k]
    path=Path(directory)/'sales-handoff/SKILL.md'
    if hashlib.sha256(path.read_bytes().replace(b'\r\n',b'\n')).hexdigest()!=digest:raise ValueError('SKILL_DIGEST')

PLUGINS=(*SKILLS,'tool-fs','tool-fs-search','tool-todo','tool-bash')
def preset(persona,plugins):
    if type(plugins) is not list or any(k not in PLUGINS for k in plugins) or len(set(plugins))!=len(plugins):raise ValueError('PLUGIN_DENIED')
    if len(set(plugins)&SKILLS.keys())>1:raise ValueError('PLUGIN_DENIED')
    items=[dict(id='persona',name='@deepseek-ai/dsh-persona',config=dict(prefix=persona))]
    for k in plugins:
        if k in SKILLS:
            items.extend([dict(id='skill-filesystem',name='@deepseek-ai/dsh-skill-filesystem',
                               config=dict(includeDefaultRoots=False,watch=False,customSkillDirs=[SKILLS[k][0]])),
                          dict(id='tool-skill',name='@deepseek-ai/dsh-tool-skill')])
            continue
        item=dict(id=k,name='@deepseek-ai/dsh-'+k)
        if k=='tool-fs-search':item['config']=dict(sampleOverCapGlobResults=False)
        if k=='tool-todo':item['config']=dict(allowParallelInProgress=False)
        items.append(item)
    return dict(id='preset-standard',config=dict(id='standard',order=1,plugins=items))

def config(persona,url,model,plugins=None):
    if not re.fullmatch(r'http://127\.0\.0\.1:[0-9]{1,5}/v1',url): raise ValueError('LOCAL_PROVIDER_REQUIRED')
    provider=dict(displayName='DE local',api='openai-completions',baseURL=url,headers={'Authorization':'None'},
                  models=[dict(id=model,input=['text'],contextWindow=32768,maxTokens=2048)])
    return [dict(id=i,disabled=True) for i in ('hmr','llm-retry')]+[
        preset(persona,['tool-fs','tool-fs-search','tool-todo'] if plugins is None else plugins),
        dict(id='llm-pi-ai',config=dict(providers={'de-local':provider}))]

class Runtime:
    def __init__(self,home,work,patch,model):
        self.seq=0; self.buf=bytearray();self.events=[];self.sel=selectors.DefaultSelector()
        root=Path('/opt/dsh');lock=json.loads(Path(__file__).with_name('runtime.lock.json').read_text());lock.pop('sha256')
        if json.loads((root/'runtime.json').read_text())!=lock:raise ValueError('RUNTIME_LOCK')
        home.mkdir(mode=0o700,parents=True,exist_ok=True);work.mkdir(mode=0o700,parents=True,exist_ok=True)
        skills=[x['config']['customSkillDirs'] for p in patch if p['id']=='preset-standard' for x in p['config']['plugins'] if x['id']=='skill-filesystem']
        if skills and not re.fullmatch(r'/tmp/skill16-[a-z0-9_]{8}',skills[0][0]):
            selected,=[k for k,(folder,_) in SKILLS.items() if skills==[[folder]]]
            verify_skill(selected)
        profile=home/'de.json';profile.write_text(json.dumps(patch))
        self.p=subprocess.Popen(['/usr/bin/python3','-IB',str(Path(__file__).with_name('sandbox16.py')),*(['--skills',skills[0][0]] if skills else []),str(root/'node/bin/node'),str(root/lock['entry']),'--profile','sdk-preset','--patch',str(profile)],cwd=work,
            env=dict(NARB_DISABLE_NATIVE_CACHE='1',HOME=str(home),DSH_HOME=str(home),TMPDIR=str(home),PATH='/opt/dsh/node/bin:/bin:/usr/bin:/opt/lines',LANG='C.UTF-8',SHELL='/bin/bash'),
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,start_new_session=True,bufsize=0)
        assert self.p.stdout and self.p.stdin
        self.sel.register(self.p.stdout,selectors.EVENT_READ)
        try:
            self.info=self.rpc('initialize',dict(cwd=str(work),provider='de-local',model=model,maxTokens=2048))['serverInfo']
            if self.info['name']!='deepseek-harness-sdk-runtime' or self.info['version']!='0.0.1':raise ValueError('SDK_IDENTITY')
        except BaseException:self.close();raise
    def rpc(self,method,params):
        assert self.p.stdin and self.p.stdout
        self.seq+=1
        # session/wait covers the entire multi-call inference loop, not one response.
        end=time.monotonic()+(300 if method=='session/wait' else 180)
        data=memoryview(json.dumps(dict(jsonrpc='2.0',id=self.seq,method=method,params=params)).encode()+b'\n')
        while data:data=data[os.write(self.p.stdin.fileno(),data):]
        while True:
            while b'\n' not in self.buf:
                if not self.sel.select(max(0,end-time.monotonic())):raise TimeoutError('SDK_TIMEOUT')
                part=os.read(self.p.stdout.fileno(),65536)
                if not part:raise RuntimeError('SDK_EOF')
                self.buf.extend(part)
                if len(self.buf)>4194304:raise ValueError('SDK_SIZE')
            row,_,self.buf=self.buf.partition(b'\n');msg=json.loads(row)
            if msg.get('jsonrpc')!='2.0':raise ValueError('SDK_PROTOCOL')
            if 'id' in msg:
                if msg['id']!=self.seq or 'result' not in msg:raise RuntimeError('SDK_RPC_'+method+':'+str(msg.get('error',{}).get('code')))
                return msg['result']
            if msg.get('method')=='session.event':
                e=msg['params']['event'];kind=e['type']
                if kind in ('turn/end','assistant/message','agent/inbox/spliced') or kind.startswith(('tool/','tool-call/')):
                    if len(self.events)>=512:raise ValueError('SDK_EVENTS')
                    self.events.append((msg['params']['sessionId'],kind,e.get('data',{})))
    def resume_existing(self,home,sid):
        # A failed first request leaves a journal without a success marker.
        if not re.fullmatch(r'de-[0-9a-f]{24}',sid):raise ValueError('DSH_STATE')
        journals=list((home/'sessions').glob('*/'+sid+'/session.v4.jsonl.zstd'))
        if len(journals)>1 or any(p.resolve()!=p or not p.is_file() for p in journals):
            raise ValueError('DSH_STATE')
        if not journals and not (home/'initialized').is_file():return False
        try:self.rpc('session/resume',dict(sessionId=sid))
        except RuntimeError as exc:raise ValueError('SDK_RESUME_FAILED') from exc
        return True

    def prompt(self,sid,text):
        self.events.clear()
        mid=self.rpc('session/prompt',dict(sessionId=sid,contentBlocks=[dict(type='text',text=text)]))['messageId']
        self.rpc('session/wait',dict(sessionId=sid))
        events=[(k,d) for s,k,d in self.events if s==sid]
        if mid not in [m['id'] for k,d in events if k=='agent/inbox/spliced' for m in d['inserted']]:raise ValueError('SDK_MESSAGE')
        if [d['reason']['kind'] for k,d in events if k=='turn/end'][-1:]!=['completed']:raise ValueError('SDK_INCOMPLETE')
        replies=[''.join(b['text'] for b in d['message']['content'] if b['type']=='text').strip() for k,d in events if k=='assistant/message']
        if not replies or not replies[-1]:raise ValueError('SDK_EMPTY')
        return replies[-1]
    def close(self):
        self.sel.close()
        try:os.killpg(self.p.pid,signal.SIGKILL)
        except ProcessLookupError:pass
        self.p.wait()
        if self.p.stdin:self.p.stdin.close()
        if self.p.stdout:self.p.stdout.close()
