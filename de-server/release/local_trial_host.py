"""Supervisor-owned AF_UNIX channel for an offline Linux release. No public listener or shell."""
from contextlib import closing
from hashlib import sha256,file_digest
from pathlib import Path
import json,os,re,socket,sqlite3,stat,struct,subprocess,sys,tempfile,threading
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'lifecycle'))
import lifecycle,program_trial
sys.path.insert(0,str(HERE))
from ledger import canon,key,need,Refused
import target_scope_guard as guard
EXE='deepseek-harness-sdk-runtime-linux-x64'
NATIVE='immutable-native/node-addon-require-builtin-linux-x64-gnu/0.1.10/linux-x64-gnu/linux-x64-gnu-napi-v9.node'
SYSTEM='pkg/dfa6d5861f51ddb5112a7c92e560752d79c2a89362c0634c8d4f0fc888b21487/@deepseek-ai/node-addon-system-linux-x64/bin/glibc/system.node'
FIELDS='format binding base decision target profile memory programs baseline room executable_files uid generation slot_public revision'
SUPPORT={'engine.py':'de-client/employee/engine.py','tenant_profile_receiver.py':'de-client/distribution/tenant_profile_receiver.py','dsh_slot_probe.py':'de-server/lifecycle/dsh_slot_probe.py','local_trial_child.py':'de-server/lifecycle/local_trial_child.py','local_trial_sdk.py':'de-server/lifecycle/local_trial_sdk.py','local_trial_files.mjs':'de-server/lifecycle/local_trial_files.mjs'}

def check(ok):need(ok,'LOCAL_OBSERVER_REFUSED')
def keys(o,n):return type(o) is dict and set(o)==set(n.split())
def hex64(s):return type(s) is str and re.fullmatch('[0-9a-f]{64}',s) is not None
def ident(s):return type(s) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}',s) is not None
def unique(xs):check(len(xs)==len(dict(xs)));return dict(xs)
def item(v):return keys(v,'session message log file bytes row') and isinstance(v['session'],str) and re.fullmatch('de-[a-f0-9]{24}',v['session']) and all(ident(v[x]) for x in ('message','row')) and all(hex64(v[x]) for x in ('log','file')) and type(v['bytes']) is int and 0<v['bytes']<=1048576

def registration(r):
    v2=type(r) is dict and r.get('format')=='de-local-observer/2'
    if v2:
        proof=r.get('install_proof');check(keys(proof,'intent_sha256 receipt_sha256 approver_sha256 issued expires') and all(hex64(proof[k]) for k in ('intent_sha256','receipt_sha256','approver_sha256')) and type(proof['issued']) is int and type(proof['expires']) is int and 0<proof['expires']-proof['issued']<=300)
    check(keys(r,FIELDS+(' install_proof' if v2 else '')) and (v2 or r['format']=='de-local-observer/1') and keys(r['target'],'tenant workspace employee instance host') and all(ident(x) for x in r['target'].values()) and all(ident(r[k]) for k in ('room','decision')) and all(hex64(r[k]) for k in ('base','profile','memory','slot_public')) and isinstance(r['binding'],str) and re.fullmatch(r'(?:docker-local|ssh-ed25519):[a-f0-9]{64}',r['binding']))
    check(type(r['uid']) is int and 1000<=r['uid']<=65533 and all(type(r[k]) is int and 1<=r[k]<=2147483647 for k in ('generation','revision')) and item(r['baseline']) and all(keys(r[k],'candidate previous') for k in ('programs','executable_files')))
    for k,p in r['programs'].items():
        f=r['executable_files'][k];check(keys(p,'version sha256') and hex64(p['sha256']) and isinstance(p['version'],str) and re.fullmatch(r'[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}(?:-[a-z]{1,10}\.[0-9]{1,5})?',p['version']) and type(f) is dict and set(f) in ({EXE},{EXE,NATIVE,SYSTEM}) and f[EXE]==p['sha256'] and all(hex64(x) for x in f.values()))
    check(all(r['programs']['previous'][k]!=r['programs']['candidate'][k] for k in ('version','sha256')));return r

def action(req,pin,decision):
    if type(req) is dict and req.get('format')=='de-local-refusal-query/1':
        check(keys(req,'format action role decision registration scope_sha256') and req['action']=='lookup-refusal' and req['role'] in ('candidate','previous') and req['decision']==decision and req['registration']==pin and hex64(req['scope_sha256']));return 'lookup-refusal'
    if type(req) is dict and req.get('format')=='de-local-scoped-launch/1':
        check(guard.request_ok(req) and req['registration']==pin and req['decision']==decision);return req['action']
    check(keys(req,'format action registration decision') and req['format']=='de-local-observe/1' and req['registration']==pin and req['decision']==decision and req['action'] in ('describe','candidate','previous','readback','retained-scope'));return req['action']

def confirm_failure(out):
    w=out['witness'];check(w['slot']=='candidate' and w['ready'] is False and w['started'] is True and type(w['exit_code']) is int and w['exit_code']>0 and out['reason']=='missing_profile')

def frame(sock):
    def take(n):
        buf=bytearray()
        while len(buf)<n:
            chunk=sock.recv(n-len(buf))
            if not chunk:raise EOFError()
            buf.extend(chunk)
        return bytes(buf)
    n=int.from_bytes(take(4),'big');check(0<n<=16384);return json.loads(take(n),object_pairs_hook=unique)
def send(sock,o):
    raw=canon(o).encode();check(0<len(raw)<=16384);sock.sendall(len(raw).to_bytes(4,'big')+raw)
def peer_uid(sock):
    check(sys.platform=='linux' and sock.family==socket.AF_UNIX and sock.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)==socket.SOCK_STREAM);return struct.unpack('3i',sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]

class LocalObserver:
    def __init__(self,sock,pin,decision):
        check(peer_uid(sock)==0 and hex64(pin) and ident(decision));self.sock=sock;self.sock.settimeout(85);self.lock=threading.Lock();self.registration_pin=pin;self.decision=decision;self.r=registration(self.request('describe'));check(key(self.r)==pin and self.r['decision']==decision)
    def request(self,verb,scope=None):
        q=dict(format='de-local-observe/1',action=verb,registration=self.registration_pin,decision=self.decision)
        if scope is not None:q.update(format='de-local-scoped-launch/1',scope_sha256=scope);check(guard.request_ok(q))
        with self.lock:
            try:
                send(self.sock,q);res=frame(self.sock);check(keys(res,'ok value') and res['ok'] is True)
                if scope is not None and guard.denial(res['value'],q):raise program_trial.TargetScopeDeclined(res['value'])
                return res['value']
            except (OSError,EOFError,ValueError):raise Refused('LOCAL_OBSERVER_UNCONFIRMED') from None
    def lookup_refusal(self,role,scope):
        q=dict(format='de-local-refusal-query/1',action='lookup-refusal',role=role,scope_sha256=scope,registration=self.registration_pin,decision=self.decision)
        check(action(q,self.registration_pin,self.decision)=='lookup-refusal' and self.r['format']=='de-local-observer/2')
        with self.lock:
            send(self.sock,q);r=frame(self.sock);check(keys(r,'ok value') and r['ok'] is True);return r['value']
    def read_scope_pin(self):
        r=self.request('retained-scope');check(keys(r,'format registration_sha256 scope_sha256 count activation_allowed') and r['format']=='de-retained-scope/1' and r['registration_sha256']==self.registration_pin and hex64(r['scope_sha256']) and type(r['count']) is int and r['count']==2 and r['activation_allowed'] is False);return r['scope_sha256']
    def verify_current_install(self):
        check(self.r['format']=='de-local-observer/2' and key(self.request('describe'))==self.registration_pin)
    def probe(self,role,pin):
        check(role in ('candidate','previous') and pin==self.r['programs'][role]);scope=getattr(self,'approved_scope',None)
        check(self.r['format']!='de-local-observer/2' or hex64(scope));return self.request(role,scope)
    def readback(self,decision):
        check(decision==self.decision);r=self.request('readback');check(keys(r,'items witness'));return r['items'],r['witness']

# Root supervisor pre-provisions and protects this PRIVATE tree. Writable data producers must
# be quiesced before snapshot handoff. No target directory is derived from an HTTP frame.
def protected(p,leaf=False):
    check(p.is_absolute() and p.resolve(strict=True)==p);s=p.lstat();check(s.st_uid==0 and not s.st_mode&0o022 and (stat.S_ISREG(s.st_mode) and s.st_nlink==1 if leaf else stat.S_ISDIR(s.st_mode)));return s

def read_leaf(p,limit):
    s=p.lstat();check(p.resolve(strict=True)==p and stat.S_ISREG(s.st_mode) and 0<s.st_size<=limit);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:check(os.path.samestat(s,os.fstat(fd)));b=f.read(limit+1);check(len(b)==s.st_size);return b

def admin_json(p):protected(p,True);return json.loads(read_leaf(p,16384),object_pairs_hook=unique)
def sql(p,statement,args=()):
    protected(p,True)
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.execute('PRAGMA trusted_schema=OFF');db.execute('PRAGMA query_only=ON');return db.execute(statement,args).fetchall()

def profile_template():
    # Generated here, never execute a profile supplied by a release or a caller.
    return [dict(insert=[dict(id='offline-readiness',name='@deepseek-ai/dsh-llm-pi-ai',config=dict(providers={'de-probe':dict(displayName='Offline readiness',api='openai-completions',baseURL='http://127.0.0.1:1/v1',models=[dict(id='offline',input=['text'],contextWindow=16384,maxTokens=512)])}))])]

class Host:
    def __init__(self,root,pin):
        check(sys.platform=='linux' and os.geteuid()==0 and hex64(pin));self.root=Path(root);st=protected(self.root);check(st.st_mode&0o077==0)
        for p in self.root.parents:
            s=p.lstat();check(s.st_uid==0 and (not s.st_mode&0o022 or bool(s.st_mode&stat.S_ISVTX)))
        self.pin=pin;self.r=registration(admin_json(self.root/'registration.json'));check(key(self.r)==pin);self.history=self.root/'observations.sqlite';self.verify_installed();self.program('previous');self.program('candidate')
    def verify_installed(self):
        if self.r['format']=='de-local-observer/2':
            from installed_baseline import derive
            check(key(derive(self.root,self.r['install_proof']['intent_sha256']))==self.pin)
    def program(self,role):
        base=self.root/'installed-release/current/active' if role=='previous' and self.r['format']=='de-local-observer/2' else self.root/role;protected(base);out={}
        for n,d in self.r['executable_files'][role].items():
            p=base/n;s=protected(p,True);check(s.st_size<300*1024*1024 and (s.st_mode&0o111 if n==EXE else True));
            for parent in p.parents:
                if parent==base:break
                protected(parent)
            with p.open('rb') as f:check(file_digest(f,'sha256').hexdigest()==d)
            out[n]=p
        return out
    def history_db(self):
        if self.history.exists():protected(self.history,True)
        db=sqlite3.connect(self.history,isolation_level=None,timeout=4);db.execute('PRAGMA trusted_schema=OFF');db.execute('CREATE TABLE IF NOT EXISTS claims(role TEXT PRIMARY KEY, decision TEXT NOT NULL, pin TEXT NOT NULL, proof TEXT)');return db
    def invoke(self,cmd,frame=None):
        p=subprocess.run(cmd,input=canon(frame or {}).encode(),capture_output=True,timeout=60,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'},close_fds=True);check(p.returncode==0 and 0<len(p.stdout)<=16384);return json.loads(p.stdout,object_pairs_hook=unique)
    def sandbox(self):
        return ['/usr/bin/bwrap','--die-with-parent','--new-session','--unshare-net','--unshare-pid','--unshare-ipc','--unshare-uts','--ro-bind','/usr','/usr',*[x for n in ('bin','sbin','lib','lib64') for x in ('--symlink','usr/'+n,'/'+n)],'--proc','/proc','--dev','/dev','--clearenv','--setenv','LANG','C.UTF-8','--setenv','PATH','/usr/bin:/bin','--perms','0755','--dir','/svc']
    def drop(self):return ['--','/usr/bin/setpriv','--reuid='+str(self.r['uid']),'--regid=65534','--clear-groups','--bounding-set=-all','--inh-caps=-all','--ambient-caps=-all','--no-new-privs','--','/usr/bin/python3','-IB']
    def helper(self,n):
        # Installed code and dependencies are trusted independently from the user-owned workspace.
        p=HERE.parents[1]/SUPPORT[n];protected(p,True)
        for parent in p.parents:
            s=parent.stat();check(s.st_uid==0 and (not s.st_mode&0o022 or bool(s.st_mode&stat.S_ISVTX)))
        return str(p)
    def retained(self):
        v=admin_json(self.root/'retained.json');r=self.r
        check(keys(v,'decision target items') and v['decision']==r['decision'] and v['target']==r['target'] and type(v['items']) is list and len(v['items'])==2 and all(item(i) for i in v['items']) and canon(v['items'][0])==canon(r['baseline']));check(all(v['items'][0][k]!=v['items'][1][k] for k in ('session','message','log','file','row')));return v['items']
    def launch(self,role,request=None):
        files=self.program(role);r=self.r;pin=r['programs'][role]
        with closing(self.history_db()) as db:
            db.execute('BEGIN IMMEDIATE');
            if role=='previous':
                row=db.execute("SELECT proof FROM claims WHERE role='candidate' AND decision=? AND pin=?",(r['decision'],self.pin)).fetchone();check(row and row[0]);v=json.loads(row[0])['witness'];check(v['ready'] is False and type(v['exit_code']) is int and v['exit_code']>0)
            check(not db.execute('SELECT 1 FROM claims WHERE role=?',(role,)).fetchone())
            if request is not None:
                # Run under both the writer fences and this host transaction. A denial and
                # a launch claim for this role are mutually exclusive, even across connections.
                from local_trial_readback import scope_seal
                db.execute('CREATE TABLE IF NOT EXISTS scope_refusals(role TEXT PRIMARY KEY, decision TEXT NOT NULL, pin TEXT NOT NULL, proof TEXT NOT NULL)')
                old=db.execute('SELECT proof FROM scope_refusals WHERE role=?',(role,)).fetchone()
                if old:
                    p=json.loads(old[0]);check(guard.denial(p,request));db.rollback();return p
                p=guard.compare(request,scope_seal(self))
                if p is not None:
                    db.execute('INSERT INTO scope_refusals VALUES(?,?,?,?)',(role,self.r['decision'],self.pin,canon(p)));db.commit();return p
                self.verify_installed()  # recheck the registration deadline after bounded reads
            db.execute('INSERT INTO claims VALUES(?,?,?,NULL)',(role,r['decision'],self.pin));db.commit()
        with tempfile.TemporaryDirectory(dir=self.root,prefix='.scratch-') as tmp:
            tmp=Path(tmp);tmp.chmod(0o700);os.chown(tmp,r['uid'],65534);base='/programs/'+role;cmd=self.sandbox()+['--bind',str(tmp),'/tmp','--perms','0755','--dir','/programs','--perms','0755','--dir',base];dirs=sorted({str(p) for n in files for p in Path(n).parents if str(p)!='.'},key=lambda x:(len(Path(x).parts),x))
            for path in dirs:cmd+=['--perms','0755','--dir',base+'/'+path]
            for n,p in files.items():cmd+=['--ro-bind',str(p),base+'/'+n]
            # A missing staged profile is observed as a real candidate startup failure. Arbitrary
            # staged code/config is never loaded; nonmatching or mutable profiles fail closed.
            profile=self.root/role/'probe-profile.json'
            if os.path.lexists(profile):check(admin_json(profile)==profile_template());cmd+=['--ro-bind',str(profile),base+'/probe-profile.json']
            else:check(role=='candidate' or self.r['format']=='de-local-observer/2')
            if role=='previous':
                items=self.retained();frozen=self.root/'frozen';protected(frozen);(tmp/'dsh').mkdir();os.chown(tmp/'dsh',r['uid'],65534);(tmp/'dsh/sessions').mkdir();cmd+=['--bind',str(tmp),'/work','--ro-bind',str(frozen),'/copy','--ro-bind',str(frozen/'dsh/sessions'),'/work/dsh/sessions']
                for n in ('engine.py','local_trial_sdk.py','local_trial_files.mjs'):cmd+=['--ro-bind',self.helper(n),'/svc/'+n]
                out=self.invoke(cmd+self.drop()+['/svc/local_trial_sdk.py'],dict(pin=pin,items=items));check(out['observed_items']==items and out['methods']==['initialize','shutdown'])
            else:
                for n in ('engine.py','dsh_slot_probe.py'):cmd+=['--ro-bind',self.helper(n),'/svc/'+n]
                out=self.invoke(cmd+self.drop()+['/svc/dsh_slot_probe.py',role,pin['sha256']])
            w=out['witness'];st=files[EXE].stat();check(w['slot']==role and w['started'] is True and w['version']==pin['version'] and w['sha256']==pin['sha256'] and (out['device'],out['inode'])==(st.st_dev,st.st_ino) and out['live']==base+'/'+EXE and out['uid']==r['uid']);check((w['ready'] is True and w['exit_code']==0 and out['sdk']['name']=='deepseek-harness-sdk-runtime') or (w['ready'] is False and type(w['exit_code']) is int and w['exit_code']>0));
        if not w['ready']:confirm_failure(out)
        with closing(self.history_db()) as db:
            c=db.execute('UPDATE claims SET proof=? WHERE role=? AND decision=? AND pin=? AND proof IS NULL',(canon(out),role,r['decision'],self.pin));check(c.rowcount==1)
        return w
    def lookup_refusal(self,q):
        # One read transaction, no DDL or create-on-open. A contradictory claim for
        # this role, even one from another decision, rules out a definitive answer.
        protected(self.history,True)
        with closing(sqlite3.connect(self.history.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
            db.execute('PRAGMA trusted_schema=OFF');db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
            check(not db.execute('SELECT 1 FROM claims WHERE role=? LIMIT 1',(q['action'],)).fetchone())
            rows=db.execute('SELECT decision,pin,proof FROM scope_refusals WHERE role=? LIMIT 2',(q['action'],)).fetchall()
            check(len(rows)==1 and rows[0][:2]==(q['decision'],q['registration']));p=json.loads(rows[0][2],object_pairs_hook=unique);check(guard.denial(p,q));return p
    def inspect(self):
        from local_trial_readback import observe
        protected(self.history,True);row=sql(self.history,"SELECT proof FROM claims WHERE decision=? AND pin=? AND role='previous'",(self.r['decision'],self.pin));check(len(row)==1 and row[0][0]);out=json.loads(row[0][0]);check(canon(out['observed_items'])==canon(self.retained()));w=out['witness'];check(w==self.r['programs']['previous']|dict(slot='previous',started=True,ready=True,exit_code=0));return observe(self)
    def dispatch(self,req):
        check(key(admin_json(self.root/'registration.json'))==self.pin);op=action(req,self.pin,self.r['decision']);
        self.verify_installed()
        if op=='lookup-refusal':
            check(self.r['format']=='de-local-observer/2');return self.lookup_refusal(dict(format='de-local-scoped-launch/1',action=req['role'],decision=req['decision'],registration=req['registration'],scope_sha256=req['scope_sha256']))
        if op=='describe':return self.r
        if op=='retained-scope':
            from local_trial_readback import scope_seal
            check(self.r['format']=='de-local-observer/2');return scope_seal(self)
        if op=='readback':self.program('previous');return self.inspect()
        if op=='candidate':self.program('previous')  # baseline can drift after discovery/approval
        if self.r['format']=='de-local-observer/2':
            check(guard.request_ok(req));paths=[self.root/x for x in ('authority/anchor.sqlite','seat/anchor.sqlite','business/business.sqlite')]
            for path in paths:protected(path,True)
            with guard.writer_fence(paths):return self.launch(op,req)
        check(req.get('format')=='de-local-observe/1');return self.launch(op)

def serve(root,pin,sock,caller_uid):
    check(peer_uid(sock)==caller_uid);host=Host(root,pin);sock.settimeout(180)
    while True:
        try:req=frame(sock)
        except EOFError:return
        try:send(sock,dict(ok=True,value=host.dispatch(req)))
        except Exception:send(sock,dict(ok=False)) # deliberately no paths, credentials or output diagnostics

if __name__=='__main__':
    try:
        check(len(sys.argv)==5);os.umask(0o077)
        with socket.socket(fileno=int(sys.argv[1])) as sock:serve(sys.argv[2],sys.argv[3],sock,int(sys.argv[4]))
    except Exception:sys.exit(2)
