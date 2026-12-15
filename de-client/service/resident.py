"""Linux single-seat host for an already installed frozen release. No pairing, shell or tools.
stdin is a supervisor-only credential frame on each start; stdout contains only public status IDs.
"""
import base64,hashlib,json,os,re,secrets,socket,sqlite3,stat,sys,tempfile,threading,time
from pathlib import Path
IMAGE=Path('/opt/weyai-de/running'); STATE=Path('/var/lib/weyai-de-worker'); RUN=Path('/run/weyai-de')
class Stop(Exception):pass
def need(x,tag):
    if not x:raise Stop(tag)
def ident(s):return type(s) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}',s)
def emit(event,**data):print(json.dumps(dict(event=event,**data)),flush=True)
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def events(res):
    name=None;parts=[];size=0
    while True:
        raw=res.readline(16385)
        if not raw:return
        need(len(raw)<=16384 and raw.endswith(b'\n'),'FRAME');line=raw.rstrip(b'\r\n');size+=len(raw);need(size<=65536,'FRAME')
        if not line:
            if name and parts:yield name,json.loads(b'\n'.join(parts))
            name=None;parts=[];size=0
        elif line.startswith(b': ping '):yield 'ping',None
        elif line.startswith(b'event:'):name=line[6:].strip().decode('ascii')
        elif line.startswith(b'data:'):parts.append(line[5:].lstrip())

def choose(rows,anchor):
    if type(rows) is not list or not 1<=len(rows)<=200:return None
    seen=set();last=-1
    for r in rows:
        if not isinstance(r,dict) or not ident(r.get('id')) or r['id'] in seen or type(r.get('sequence')) is not int or r['sequence']<=last:return None
        seen.add(r['id']);last=r['sequence']
    if anchor is None:return rows[0] if len(rows)==1 else None
    if len(rows)>=2 and (rows[-2]['id'],rows[-2]['sequence'])==anchor:return rows[-1]
    return None

def installed(digest):
    need(IMAGE==IMAGE.resolve(strict=True) and os.statvfs(IMAGE).f_flag&os.ST_RDONLY and sha(IMAGE/'release.json')==digest,'RELEASE')
    b=json.loads((IMAGE/'release.json').read_bytes());need(b['target']['host']==socket.gethostname() and b['route']==b['target']['employee']+'/chat','RELEASE_TARGET')
    for kind,sub in [('runtime','active'),('employee','app')]:
        base=IMAGE/sub;manifest=base/'manifest.json';need(sha(manifest)==b[kind+'_manifest'],'MANIFEST');m=json.loads(manifest.read_bytes());need(m['files']==b[kind+'_files'] and m['target']==b['target'],'MANIFEST')
        if kind=='employee':need(set(p.name for p in base.iterdir())=={'employee.py','engine.py','manifest.json','manifest.sig'} and m['modelRef']==b['route'],'APP')
        for name,wanted in m['files'].items():
            p=base/name;need(p==p.resolve(strict=True) and base in p.parents and p.is_file() and sha(p)==wanted,'PAYLOAD')
    return b,json.loads((IMAGE/'active/manifest.json').read_bytes())['config']

class Worker:
    def __init__(self,boot,release,cfg,employee,engine):
        self.e=employee;self.engine=engine;self.t=release['target'];self.d=boot['release'];self.cfg=cfg;self.emp=self.t['employee'];self.org=self.t['tenant'];self.computer=boot['computer'];self.device=boot['device_token'];self.model=boot['model_base'];self.gen=secrets.token_hex(16);self.tick=0
        self.api=employee.Loopback(boot['im_base'],self.org);need(self.model.endswith('/v1') and employee.Loopback(self.model[:-3],self.org).port!=self.api.port,'MODEL_ROUTE')
        self.db=sqlite3.connect(STATE/'origins.sqlite');self.db.execute('PRAGMA synchronous=FULL');self.db.executescript('CREATE TABLE IF NOT EXISTS scope(value TEXT PRIMARY KEY);CREATE TABLE IF NOT EXISTS origin(room TEXT,id TEXT,PRIMARY KEY(room,id));CREATE TABLE IF NOT EXISTS anchor(room TEXT PRIMARY KEY,id TEXT,seq INTEGER);')
    def assigned(self):return self.api.open('/api/computers/me/agents',self.device)
    def cli(self,*args):
        r=self.api.open('/runtime/cli',self.jwt,{'argv':list(args)});need(r.get('ok') is True and r.get('exitCode')==0,'EMPLOYEE_CLI');return r
    def rows(self,*args):return json.loads(self.cli(*args,'--json')['text'])
    def authority(self):
        need([v['id'] for v in self.assigned()]==[self.emp],'ASSIGNMENT');who=self.rows('whoami');need(who.get('id')==self.emp and who.get('kind')=='agent','WHOAMI')
    def connect(self):
        self.tick=0;need([v['id'] for v in self.assigned()]==[self.emp],'ASSIGNMENT');self.jwt=self.api.open('/api/agents/'+self.emp+'/runtime-token',self.device,{})['token'];self.authority()
        # whoami just authenticated this exact JWT at Cumora. Compare its issuer-bound claims, not registration labels.
        chunk=self.jwt.split('.')[1];claims=json.loads(base64.urlsafe_b64decode(chunk+'='*(-len(chunk)%4)))
        need((claims['sub'],claims['companyId'],claims['computerId'],claims['scope'])==(self.emp,self.org,self.computer,'agent-runner') and ident(claims['assignmentId']),'DEVICE_BINDING');scope=json.dumps([self.t,self.computer,claims['assignmentId']],sort_keys=True)
        with self.db:
            rows=self.db.execute('SELECT value FROM scope').fetchall();need(not rows or rows==[(scope,)],'STATE_SCOPE');self.db.execute('INSERT OR IGNORE INTO scope VALUES(?)',(scope,))
        return self.api.open('/runtime/wake-stream',self.jwt,stream=True)
    def status(self):
        unknown={'release':self.d,'im_online':None};pulse=self.tick
        if not pulse or time.monotonic()-pulse>35:return unknown
        try:self.authority()
        except Exception:return unknown
        if not self.tick or time.monotonic()-self.tick>35:return unknown
        return dict(release=self.d,target=self.t,computer=self.computer,worker=self.gen,im_online=True)
    def candidate(self,room):
        anchor=self.db.execute('SELECT id,seq FROM anchor WHERE room=?',(room,)).fetchone();h=choose(self.rows('messages',room),anchor)
        if not h or h.get('author_id')==self.emp or h.get('kind')!='text' or h.get('attachments') or h.get('attachment'):return None
        matches=[x for x in self.api.open('/runtime/context',self.jwt,{'conversationIds':[room]})['rows'] if x.get('id')==h['id']];
        if len(matches)!=1 or matches[0].get('conversation_kind')!='direct' or matches[0].get('author_kind')!='human':return None
        item=self.e.origin(self.org,self.emp,room,matches,[h]);return item if self.e.recipient(self.emp,item[1],self.rows('members',room),self.rows('participants'),self.assigned()) else None
    def message(self,room):
        if not ident(room):return
        item=self.candidate(room)
        if not item:return
        mid,user,text=item
        # Irreversible claim before inference and POST. Ambiguous failures never trigger duplicate effects.
        with self.db:
            if not self.db.execute('INSERT OR IGNORE INTO origin VALUES(?,?)',(room,mid)).rowcount:return
        with tempfile.TemporaryDirectory(dir=STATE) as home:
            draft,proof=self.engine.answer(IMAGE/'active',Path(home),self.model,self.cfg['soul']+'\n'+self.cfg['rules'],self.org,self.emp,room,text)
        if not self.e.text_ok(draft) or self.candidate(room)!=item:return
        effects=self.cli('reply',room,draft,'--quote',mid)['sideEffects'];need(len(effects)==1,'POST_UNKNOWN');s=effects[0];need([s.get(k) for k in ('event','command','medium','companyId','conversationId','authorId','quotedMessageId')]==['message.posted','reply','chat',self.org,room,self.emp,mid] and ident(s.get('messageId')),'POST_UNKNOWN');rid=s['messageId']
        hits=[r for r in self.rows('messages',room) if r.get('id')==rid and r.get('author_id')==self.emp and r.get('body')==draft and r.get('quoted_message_id')==mid and type(r.get('sequence')) is int];need(len(hits)==1,'POST_UNKNOWN')
        with self.db:self.db.execute('INSERT OR REPLACE INTO anchor VALUES(?,?,?)',(room,rid,hits[0]['sequence']))
        emit('posted',room=room,origin=mid,reply=rid,sdk_exit=proof['sdk_exit'])
    def listen(self):
        sock,res=self.connect()
        try:
            stream=events(res);evt,ready=next(stream);need(evt=='ready' and ready['agentId']==self.emp,'STREAM_IDENTITY');self.tick=time.monotonic();emit('ready',computer=self.computer,worker=self.gen)
            for name,data in stream:
                self.tick=time.monotonic()
                if name=='ping':
                    self.authority();need(self.api.open('/api/computers/heartbeat',self.device,{'version':'weyai-de-resident/1'})['ok'] is True,'HEARTBEAT')
                elif name=='wake' and data.get('kind')=='wake' and data.get('reason')=='message.new':self.message(data.get('conversationId'))
        finally:self.tick=0;res.close();sock.close()

def run():
    import fcntl
    need(os.geteuid()!=0 and {n for _,n in socket.if_nameindex()}=={'lo'},'PILOT_NAMESPACE');os.umask(0o077)
    frame=sys.stdin.buffer.readline(8193);sys.stdin.close();need(len(frame)<=8192 and frame.endswith(b'\n'),'FRAME');b=json.loads(frame)
    need(type(b) is dict and set(b)=={'device_token','computer','release','im_base','model_base'} and ident(b['computer']) and isinstance(b['release'],str) and re.fullmatch('[0-9a-f]{64}',b['release']) and type(b['device_token']) is str and 1<=len(b['device_token'])<=2048,'ENROLLMENT')
    for p in (STATE,RUN):need(p==p.resolve(strict=True) and p.stat().st_uid==os.geteuid() and not p.stat().st_mode&0o022,'SERVICE_PATH')
    lock=(STATE/'resident.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);body,cfg=installed(b['release']);sys.path.insert(0,str(IMAGE/'app'));import employee,engine
    w=Worker(b,body,cfg,employee,engine);path=RUN/'employee.sock'
    if path.exists():need(stat.S_ISSOCK(path.lstat().st_mode) and path.lstat().st_uid==os.geteuid(),'STATUS_SOCKET');path.unlink()
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as srv:
        srv.bind(str(path));path.chmod(0o660);srv.listen(4)
        def serve():
            while True:
                conn,_=srv.accept()
                with conn:
                    try:conn.settimeout(3);conn.sendall(json.dumps(w.status()).encode()+b'\n')
                    except OSError:pass
        threading.Thread(target=serve,daemon=True).start();w.listen()
    raise Stop('STREAM_CLOSED')  # systemd restarts with the protected enrollment, not a new pairing
if __name__=='__main__':
    try:run()
    except Exception as ex:
        # Product-owned gates emit stable tags. OS/protocol errors must not expose paths or wire data.
        owned=(type(ex) is Stop or (type(ex).__module__,type(ex).__name__) in {('engine','EngineError'),('employee','Gate')})
        code=str(ex) if owned and re.fullmatch('[A-Z0-9_]{1,64}',str(ex)) else ('OS_'+str(ex.errno) if isinstance(ex,OSError) and type(ex.errno) is int else 'SERVICE_UNAVAILABLE')
        emit('stopped',code=code);sys.exit(2)
