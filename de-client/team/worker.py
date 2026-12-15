"""D4 employee: autonomous, bounded history reader and single-shot conditional writer."""
import base64,fcntl,hashlib,json,os,re,socket,sqlite3,stat,sys,tempfile,threading,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base_worker import Native,active_profile,employee,need,profile,runtime_files,safe_body,STATE,ACTIVE
from team_policy import AUDIENCE,ROLES,decide,render,CLARIFY
import weekly_engine


def error(e):
    return str(e) if re.fullmatch('[A-Z_0-9]{3,64}',str(e)) else type(e).__name__


class Team:
    def __init__(self,b,p,native,db):
        self.b,self.p,self.im,self.db=b,p,native,db
        self.emp=native.emp
        self.group,=p['groups']
        role=json.loads(Path('/svc/role.json').read_bytes())
        need(role==dict(employee=self.emp,metric=ROLES[self.emp][1],view='total'),'WRONG_ROLE')
        policy=json.loads(Path('/de-deployment/seat.json').read_bytes())
        need(policy==dict(target=b['target'],digest=b['digest'],revision=b['revision'],owner='A-backup',room=b['room'],
                         group=self.group,computer=b['computer']) and employee.handle(self.group) and p['owner']=='A-backup','SEAT_BINDING')
        raw=native.jwt.split('.')[1]
        self.assignment=json.loads(base64.urlsafe_b64decode(raw+'='*(-len(raw)%4)))['assignmentId']
        self.persona='你是'+p['name']+'。'+p['soul']+'。'+p['agent']+'。仅可查询本周'+ROLES[self.emp][2]+'总额。'
        with db:
            db.execute('CREATE TABLE trace(n INTEGER PRIMARY KEY,entry TEXT NOT NULL)')
            db.execute('CREATE TABLE claims(id TEXT PRIMARY KEY,room TEXT NOT NULL)')
        self.check()
        self.cursor=self.read('tail')['next']
        self.trace(stage='ready',cursor=self.cursor,group=self.group)

    def trace(self,**fields):
        with self.db as db:db.execute('INSERT INTO trace(entry) VALUES(?)',(json.dumps(fields,ensure_ascii=False),))

    def check(self):
        need(active_profile(self.b)==self.p,'CHANGED')
        self.im.check()
        rows=self.im.rows('members',self.group)
        need(len(rows)==len(AUDIENCE) and {m['id']:m['kind'] for m in rows}==AUDIENCE,'AUDIENCE_CHANGED')

    def read(self,cursor):
        r=self.im.api.open('/runtime/de-group-events-v2/'+self.group+'/'+str(cursor),self.im.jwt)
        need([r.get(k) for k in ('workspace','employee','computer','assignment','group')]==
             [self.im.workspace,self.emp,self.b['computer'],self.assignment,self.group] and type(r['next']) is int,'READ_SCOPE')
        return r

    def claim(self,mid,room):
        with self.db as db:return db.execute('INSERT OR IGNORE INTO claims VALUES(?,?)',(mid,room)).rowcount==1

    def run(self,mid,text,room):
        t=self.b['target']
        with tempfile.TemporaryDirectory(dir=STATE) as home:
            answer,proof=weekly_engine.answer(ACTIVE,Path(home),self.b['model_base'],self.persona,
                                            t['tenant'],self.emp,room,text,[])
        need(proof['finish']=='completed' and proof['sdk_exit']==0,'SDK_RESULT')
        self.trace(stage='turn',mid=mid,**proof)
        if room!=self.group:
            need(not proof['calls'] and safe_body(answer),'GREETING_ONLY')
            return answer
        call,=proof['calls']
        need(call['view']=='total' and not call['is_error'],'TOTAL_ONLY')
        return render(self.emp,call['result'])

    def direct(self):
        if self.emp!='A-sales':return
        v=self.im.rows('messages',self.im.room)
        if not v or v[-1].get('author_id')!=self.im.owner:return
        mid=v[-1]['id']
        if not self.claim(mid,self.im.room):return
        text=v[-1]['body']
        if not weekly_engine._GREETING.fullmatch(text) or v[-1].get('quoted_message_id'):return
        self.im.check()
        answer=self.run(mid,text,self.im.room)
        self.im.check()
        if self.im.rows('messages',self.im.room)[-1]!=v[-1]:return
        rid,_=self.im.post(mid,answer)
        self.trace(stage='direct',mid=mid,rid=rid)

    def contribute(self,msg,basis):
        mid=msg['id'];seq=msg['sequence']
        if msg.get('skip'):
            self.trace(stage='skip',mid=mid);return
        need(msg['author'] in ('A-backup','A-peer') and sorted(msg['agents'])==sorted(ROLES),'ORIGIN_SCOPE')
        action=decide(self.emp,msg['body'])
        self.trace(stage=action,mid=mid,tail=basis['tail'],sequence=seq)
        if action=='yield':return
        need(basis['clock'] and basis['roster'] and safe_body(msg['body']),'NO_BASIS')
        if basis['tail']!=seq:
            # Late pickup is allowed only after the other employee's independent answer.
            if basis['tail']!=seq+1:return
            last=self.im.rows('messages',self.group)[-1]
            if not (last['author_id'] in ROLES and last['author_id']!=self.emp and last.get('quoted_message_id')==mid):return
        self.check()
        answer=CLARIFY if action=='clarify' else self.run(mid,msg['body'],self.group)
        self.check()
        body=dict(room=self.group,root=mid,sequence=seq,messageVersion=basis['clock'],memberVersion=basis['roster'],text=answer)
        self.trace(stage='submit',mid=mid,clock=basis['clock'],roster=basis['roster'])
        r=self.im.api.open('/runtime/de-group-reply',self.im.jwt,body)
        if not r.get('ok'):
            need(not r.get('sideEffects') and r.get('text') in ('DE_GROUP_CHANGED','DE_GROUP_ROSTER_CHANGED','DE_GROUP_BASELINE_REQUIRED'),'UNKNOWN')
            self.trace(stage='rejected',mid=mid,code=r['text']);return
        effect,=r['sideEffects'];rid=effect['messageId']
        need(employee.handle(rid) and r['exitCode']==0 and [effect[k] for k in ('authorId','conversationId','companyId','quotedMessageId')]==
             [self.emp,self.group,self.im.workspace,mid],'POST_UNKNOWN')
        self.trace(stage='posted',mid=mid,rid=rid)

    def scan(self):
        for _ in range(10):
            value=self.read(self.cursor);msg=value['message']
            if not msg:return
            need(msg['sequence']==value['next']==self.cursor+1 and employee.handle(msg['id']),'CURSOR_GAP')
            if self.claim(msg['id'],self.group):
                try:self.contribute(msg,value['basis'])
                except Exception as exc:self.trace(stage='refused',mid=msg['id'],code=error(exc))
            self.cursor=value['next']


def serve(b):
    t=b['target'];emp=t['employee'];room=b['room'];need(employee.handle(emp) and employee.handle(t['workspace']) and employee.handle(room) and employee.handle(b['computer']) and profile.hex64(b['public']) and profile.hex64(b['digest']) and type(b['revision']) is int and b['revision']>0 and type(b['device_token']) is str and 0<len(b['device_token'])<=2048,'BOOT')
    need({n for _,n in socket.if_nameindex()}=={'lo'} and not Path('/mnt').exists() and STATE==STATE.resolve(strict=True) and STATE.stat().st_uid==os.geteuid() and not STATE.stat().st_mode&0o077,'PRIVATE_SEAT_REQUIRED')
    p=active_profile(b);need(len(p['groups'])==1 and not p['skills'] and not p['plugins'],'PROFILE');runtime_files();need(employee.handle(p['owner']) and p['owner']!=emp,'OWNER_SCOPE')
    lock=(STATE/'worker.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    path=STATE/'progress.sqlite';need(not os.path.lexists(path),'FRESH_TRIAL_REQUIRED')
    db=sqlite3.connect(path);db.execute('PRAGMA synchronous=FULL')
    native=Native(b,p['owner']);team=Team(b,p,native,db)
    facts=dict(tenant=t['tenant'],workspace=t['workspace'],employee=emp,computer=b['computer'],revision=b['revision'],digest=b['digest'],room=room,heartbeat=True)
    last_pulse=[0.0];stop=threading.Event();spath=STATE/'online.sock'
    try:
        native.pulse();last_pulse[0]=time.monotonic()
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
                            client.settimeout(2);need(time.monotonic()-last_pulse[0]<35,'STALE');team.check();need(not stop.is_set() and time.monotonic()-last_pulse[0]<35,'STALE');client.sendall(profile.enc(facts)+b'\n')
                        except Exception:pass
            threading.Thread(target=observe,daemon=True).start()
            # Fetch by authenticated cursor, not by message ID supplied by a browser or controller.
            # After a disconnect resume exactly here; never recreate a consumed claim.
            last_error=None
            while not stop.wait(.45):
                try:
                    if time.monotonic()-last_pulse[0]>8:
                        native.pulse();last_pulse[0]=time.monotonic()
                    team.direct()
                    team.scan()
                    last_error=None
                except Exception as exc:
                    why=error(exc)
                    if why!=last_error:team.trace(stage='unavailable',code=why)
                    last_error=why
                    stop.wait(1)
    finally:
        stop.set();last_pulse[0]=0;db.close();lock.close()

if __name__=='__main__':
    try:
        os.umask(0o077);line=sys.stdin.buffer.readline(8193);need(0<len(line)<=8192 and line.endswith(b'\n') and not sys.stdin.buffer.read(1),'BOOT');b=json.loads(line);sys.stdin.close();need(type(b) is dict and set(b)=={'target','revision','digest','public','computer','room','im_base','model_base','device_token'},'BOOT');serve(b)
    except Exception:sys.exit(2)