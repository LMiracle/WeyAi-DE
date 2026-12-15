"""Tenant text-only employee. Start inside a supervisor-owned private Linux seat.
No pairing, CLI supplied by chat, plugin execution, private-memory disclosure or remote URL.
The caller projects only pinned runtime leaves, read-only service modules and the installed slot.
"""
import base64,fcntl,hashlib,json,os,re,socket,sqlite3,stat,sys,tempfile,time
from contextlib import closing
from pathlib import Path
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE))
import employee,engine,tenant_profile_receiver as profile
SLOT=Path('/profile-slot');ACTIVE=Path('/opt/weyai-de/running/active');STATE=Path('/state')
PINS={engine.EXE:'ad35d8d764002adb6812cfb5e97aa55abf887ada0ea7ca9156ff1cbb2d1ed7a8',engine.NATIVE:'23048ee9bb5ee3bc20bce334b2fc7d3b5ad9c6b17028d0d40c2c54e199f0b826',engine.SYSTEM:'dfa6d5861f51ddb5112a7c92e560752d79c2a89362c0634c8d4f0fc888b21487'}
need=profile.need

def event(name,**v):print(json.dumps(dict(event=name,**v)),flush=True)

def active_profile(boot):
    need(os.geteuid()!=0 and SLOT==SLOT.resolve(strict=True) and os.statvfs(SLOT).f_flag&os.ST_RDONLY,'READ_ONLY_SEAT_REQUIRED')
    dbpath=SLOT/'registration.sqlite';need(dbpath==dbpath.resolve(strict=True) and dbpath.is_file(),'REGISTRATION')
    with closing(sqlite3.connect(dbpath.as_uri()+'?mode=ro',uri=True)) as db:
        row=db.execute('SELECT reg,active FROM seat WHERE id=1').fetchone();need(row and row[1]==boot['digest'],'PROFILE_INACTIVE');reg=json.loads(row[0]);need(reg==dict(target=boot['target'],digest=boot['digest'],revision=boot['revision'],public=boot['public']),'PROFILE_BINDING');facts=profile.readback(SLOT,reg)
    raw=(SLOT/boot['digest']/'onboarding-config.json').read_bytes();need(profile.sha(raw)==facts['config_sha256'],'CONFIG_CHANGED');return json.loads(raw)['profile']

def instructions(p):
    # The seed memory and resource references are not text for a model. Never
    # let an unsupported requested capability silently turn into an enabled tool.
    need(not any(p[k] for k in ('skills','plugins','groups')),'TEXT_ONLY_PROFILE_REQUIRED')
    out='你是'+p['name']+'。只在负责人私聊中以文字答复；没有业务工具权限。\n岗位：'+p['soul']+'\n工作规范：'+p['agent']+'\n操作限制：'+p['rules'];need(len(out.encode())<=8192,'PERSONA_TOO_LARGE');return out

def runtime_files():
    for name,pin in PINS.items():
        f=ACTIVE/name;need(f==f.resolve(strict=True) and f.is_file() and os.statvfs(f).f_flag&os.ST_RDONLY,'RUNTIME_MOUNT')
        with f.open('rb') as stream:need(hashlib.file_digest(stream,'sha256').hexdigest()==pin,'RUNTIME_PIN')

def frames(res):
    name=None;parts=[];size=0
    while True:
        raw=res.readline(16385);need(0<len(raw)<=16384 and raw.endswith(b'\n'),'IM_STREAM');line=raw.rstrip(b'\r\n');size+=len(line);need(size<=65536,'IM_FRAME')
        if not line:
            if name and parts:yield name,json.loads(b'\n'.join(parts))
            name=None;parts=[];size=0
        elif line.startswith(b': ping '):yield 'ping',None
        elif line.startswith(b'event:'):name=line[6:].strip().decode('ascii')
        elif line.startswith(b'data:'):parts.append(line[5:].lstrip())

def safe_body(s):
    return (type(s) is str and 0<len(s.encode())<=4096 and s==s.strip() and all(c in '\r\n\t' or (ord(c)>=32 and ord(c)!=127) for c in s) and not s.startswith(('\ufeff','--as=')) and not s.endswith('\ufeff') and s!='--as' and not re.search(r'</?(?:tool_call|function_call)>',s,re.I))

class Native:
    def __init__(self,b,owner):
        self.b=b;t=b['target'];self.emp=t['employee'];self.workspace=t['workspace'];self.owner=owner;self.room=b['room'];self.device=b['device_token'];self.api=employee.Loopback(b['im_base'],self.workspace)
        need(self.api.port!=employee.Loopback(b['model_base'][:-3],self.workspace).port and b['model_base'].endswith('/v1'),'MODEL_ROUTE');need([r['id'] for r in self.assigned()]==[self.emp],'ASSIGNMENT');self.jwt=self.api.open('/api/agents/'+self.emp+'/runtime-token',self.device,{})['token'];need(self.jwt!=self.device,'IDENTITY');self.check()
    def assigned(self):return self.api.open('/api/computers/me/agents',self.device)
    def cli(self,*argv):
        r=self.api.open('/runtime/cli',self.jwt,{'argv':list(argv)});need(r.get('ok') is True and r.get('exitCode')==0,'IM_CLI');return r
    def rows(self,*argv):return json.loads(self.cli(*argv,'--json')['text'])
    def check(self):
        who=self.rows('whoami');chunk=self.jwt.split('.')[1];claims=json.loads(base64.urlsafe_b64decode(chunk+'='*(-len(chunk)%4)));need(who.get('id')==self.emp and who.get('kind')=='agent' and [claims[k] for k in ('sub','companyId','computerId','scope')]==[self.emp,self.workspace,self.b['computer'],'agent-runner'] and employee.handle(claims['assignmentId']),'IDENTITY');rooms=[r for r in self.rows('conversations') if r['id']==self.room];need(len(rooms)==1 and rooms[0]['kind']=='direct' and employee.recipient(self.emp,self.owner,self.rows('members',self.room),self.rows('participants'),self.assigned()),'OWNER_DM')
    def last(self,anchor=None):
        rows=self.rows('messages',self.room)
        if not rows:return None
        if anchor is None:
            if len(rows)!=1:return None
        elif len(rows)<2 or (rows[-2].get('id'),rows[-2].get('sequence'))!=anchor:return None
        r=rows[-1];mid=r.get('id');text=r.get('body');user=r.get('author_id')
        if user!=self.owner or not employee.handle(mid) or not safe_body(text) or r.get('kind')!='text' or r.get('attachments') or r.get('attachment'):return None
        hits=[x for x in self.api.open('/runtime/context',self.jwt,{'conversationIds':[self.room]})['rows'] if x.get('id')==mid];need(len(hits)==1 and [hits[0].get(k) for k in ('company_id','conversation_id','conversation_kind','author_id','author_kind','kind','body')]==[self.workspace,self.room,'direct',self.owner,'human','text',text],'ORIGIN_SCOPE');return mid,text
    def pulse(self):
        self.check();need(self.api.open('/api/computers/heartbeat',self.device,{'version':'weyai-tenant/1'}).get('ok') is True,'HEARTBEAT')
    def post(self,mid,answer):
        need(safe_body(answer),'MODEL_TEXT');effect,=self.cli('reply',self.room,'--quote',mid,'--',answer)['sideEffects'];rid=effect.get('messageId');need(employee.handle(rid) and rid!=mid and [effect.get(k) for k in ('event','command','medium','companyId','conversationId','authorId','quotedMessageId')]==['message.posted','reply','chat',self.workspace,self.room,self.emp,mid],'POST_UNKNOWN');hits=[x for x in self.rows('messages',self.room) if x['id']==rid];need(len(hits)==1 and [hits[0].get(k) for k in ('author_id','body','quoted_message_id')]==[self.emp,answer,mid],'POST_READBACK');return rid,hits[0]['sequence']


def serve(b):
    import threading,retained_turn as kept
    t=b['target'];emp=t['employee'];room=b['room'];need(employee.handle(emp) and employee.handle(t['workspace']) and employee.handle(room) and employee.handle(b['computer']) and profile.hex64(b['public']) and profile.hex64(b['digest']) and type(b['revision']) is int and b['revision']>0 and type(b['device_token']) is str and 0<len(b['device_token'])<=2048,'BOOT')
    need({n for _,n in socket.if_nameindex()}=={'lo'} and not Path('/mnt').exists() and STATE==STATE.resolve(strict=True) and STATE.stat().st_uid==os.geteuid() and not STATE.stat().st_mode&0o077,'PRIVATE_SEAT_REQUIRED')
    p=active_profile(b);persona=instructions(p);runtime_files();need(employee.handle(p['owner']) and p['owner']!=emp,'OWNER_SCOPE')
    lock=(STATE/'worker.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    # Snapshot an existing workspace before schema initialization, IM authentication or wake handling.
    path=STATE/'progress.sqlite';existed=os.path.lexists(path);binding=profile.enc([t,b['computer'],room,p['owner']]).decode()
    if existed:
        st=path.lstat();need(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and st.st_uid==os.geteuid() and not st.st_mode&0o077,'WORKSPACE_UNCONFIRMED')
    db=sqlite3.connect(path.as_uri()+'?mode='+('rw' if existed else 'rwc'),uri=True);db.execute('PRAGMA trusted_schema=OFF');db.execute('PRAGMA synchronous=FULL')
    with db:
        db.execute('BEGIN IMMEDIATE');recovered=kept.check_existing(db,binding,b['digest']) if existed else None
        if not existed:
            for ddl in ('CREATE TABLE claims(id TEXT PRIMARY KEY)','CREATE TABLE anchor(k INTEGER PRIMARY KEY CHECK(k=1), id TEXT,seq INTEGER)','CREATE TABLE scope(k INTEGER PRIMARY KEY CHECK(k=1),binding TEXT NOT NULL)'):db.execute(ddl)
            db.execute('INSERT INTO scope VALUES(1,?)',(binding,));kept.setup(db)
        state=db.execute('SELECT state FROM retention_status WHERE k=1').fetchone()
        if state:
            db.execute('CREATE TABLE IF NOT EXISTS retention_boot(k INTEGER PRIMARY KEY CHECK(k=1),state TEXT NOT NULL,digest TEXT)');db.execute('INSERT OR REPLACE INTO retention_boot VALUES(1,?,?)',('readable' if recovered else state[0],recovered['sha256'] if recovered else None))
    native=Native(b,p['owner']);facts=dict(tenant=t['tenant'],workspace=t['workspace'],employee=emp,computer=b['computer'],revision=b['revision'],digest=b['digest'],room=room,heartbeat=True)
    conn,res=native.api.open('/runtime/wake-stream',native.jwt,stream=True);last_pulse=[0.0];stop=threading.Event();spath=STATE/'online.sock'
    try:
        stream=frames(res);k,h=next(stream);need(k=='ready' and h.get('agentId')==emp,'STREAM_IDENTITY');native.pulse();last_pulse[0]=time.monotonic()
        if spath.exists():need(stat.S_ISSOCK(spath.lstat().st_mode) and spath.lstat().st_uid==os.geteuid(),'SOCKET_PATH');spath.unlink()
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as server:
            server.bind(str(spath));spath.chmod(0o600);server.listen(3);server.settimeout(.5)
            def observe():
                while not stop.is_set():
                    try:client,_=server.accept()
                    except TimeoutError:continue
                    except OSError:return
                    with client:
                        try:
                            client.settimeout(2);need(time.monotonic()-last_pulse[0]<35,'STALE');active_profile(b);native.check();need(not stop.is_set() and time.monotonic()-last_pulse[0]<35,'STALE');client.sendall(profile.enc(facts)+b'\n')
                        except Exception:pass
            threading.Thread(target=observe,daemon=True).start();event('ready',**facts)
            for kind,data in stream:
                if kind=='ping':active_profile(b);native.pulse();last_pulse[0]=time.monotonic();continue
                if kind!='wake' or data.get('reason')!='message.new' or data.get('kind')!='wake' or data.get('conversationId')!=room:continue
                active_profile(b);native.check();anchor=db.execute('SELECT id,seq FROM anchor WHERE k=1').fetchone();item=native.last(anchor)
                if not item:continue
                mid,text=item
                with db:
                    if not db.execute('INSERT OR IGNORE INTO claims VALUES(?)',(mid,)).rowcount:continue
                with tempfile.TemporaryDirectory(dir=STATE) as home:
                    answer,proof=engine.answer(ACTIVE,Path(home),b['model_base'],persona,t['tenant'],emp,room,text)
                    try:
                        body=kept.capture(Path(home),binding,proof,text,answer,(p['memory'],b['device_token'],native.jwt));issue=None
                    except kept.Refused as exc:body=None;issue=str(exc)
                need(proof['sdk_exit']==0 and proof['model_requests']==1 and proof['finish']=='completed','SDK_RESULT');active_profile(b);native.check()
                if native.last(anchor)!=item:continue
                rid,seq=native.post(mid,answer)
                with db:retention=kept.confirm(db,binding,b['digest'],mid,rid,seq,body,unavailable='RETENTION_UNAVAILABLE' if body is None else None)
                if retention!='retained':event('retention_unavailable',origin=mid,reply=rid,code=issue or retention)
                event('posted',origin=mid,reply=rid,sdk_exit=0)
    finally:
        stop.set();last_pulse[0]=0;res.close();conn.close();db.close();lock.close()

if __name__=='__main__':
    try:
        os.umask(0o077);line=sys.stdin.buffer.readline(8193);need(0<len(line)<=8192 and line.endswith(b'\n') and not sys.stdin.buffer.read(1),'BOOT');b=json.loads(line);sys.stdin.close();need(type(b) is dict and set(b)=={'target','revision','digest','public','computer','room','im_base','model_base','device_token'},'BOOT');serve(b)
    except Exception as exc:
        code=str(exc);event('stopped',code=code if re.fullmatch('[A-Z][A-Z0-9_]{2,60}',code) else 'WORKER_UNAVAILABLE');sys.exit(2)

