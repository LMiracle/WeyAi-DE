"""One private employee. Only the frozen owner seat has a weekly dataset grant."""
import fcntl, hashlib, json, os, re, socket, sqlite3, stat, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base_worker import Native,active_profile,employee,frames,need,profile,runtime_files,safe_body,STATE,ACTIVE
import discussion,weekly_engine,pilot_policy

ASK='同事想了解本周销售净额。是否按退款日扣除？请引用本条消息回复「按退款日扣除」。'
ACK='已按确认的退款口径将净额回复给原提问人。'
CLARIFY='未匹配到有效确认。请引用我提出的那条口径问题，回复「按退款日扣除」。'
QUERY='汇总本周销售，按退款日扣除'

SERVICE_VERSION='1.0.0'

class Sales:
    def __init__(self,b,p,native,db):
        self.b,self.p,self.im,self.db=b,p,native,db
        t=b['target'];self.owner=p['owner'];self.room=b['room']
        policy=json.loads(Path('/de-deployment/seat.json').read_bytes())
        need(policy==dict(target=t,digest=b['digest'],revision=b['revision'],owner=self.owner,room=self.room,peer='A-peer',other=policy['other'],computer=b['computer']),'SEAT_BINDING')
        self.other=policy['other'];need(employee.handle(self.other) and self.owner=='A-backup' and t['employee']=='A-sales','TRIAL_BINDING')
        binding=profile.enc([t,b['computer'],self.room,self.owner]).decode()
        self.history=pilot_policy.open_progress(db,binding)
        self.desk=pilot_policy.Desk(db,t['tenant'],t['employee'],self.owner,self.room,'A-peer',self.other)
        self.persona='你是'+p['name']+'。'+p['soul']+'。'+p['agent']+'。'+p['rules']+'。只有本周销售只读汇总工具；无数据时禁止编造业绩。可以自由交流、写作、总结、翻译。不得声称已执行不可用的外部操作。'
        for room in self.desk.roles:self.check(room)

    def trace(self,**fields):
        with self.db as db:db.execute('INSERT INTO trace(entry) VALUES(?)',(json.dumps(fields,ensure_ascii=False),))

    def check(self,room):
        need(active_profile(self.b)==self.p,'CHANGED')
        self.im.check()
        need(room in self.desk.roles and any(r['id']==room and r['kind']=='direct' for r in self.im.rows('conversations')) and
             employee.recipient(self.im.emp,self.desk.roles[room],self.im.rows('members',room),self.im.rows('participants'),self.im.assigned()),'RECIPIENT_CHANGED')

    def lookup(self,room,mid):
        self.check(room)
        row,=[r for r in self.im.rows('messages',room) if r['id']==mid]
        need(row.get('kind')=='text' and not row.get('attachments') and not row.get('attachment') and safe_body(row['body']),'NOT_TEXT')
        fact,=[x for x in self.im.api.open('/runtime/context',self.im.jwt,{'conversationIds':[room]})['rows'] if x.get('id')==mid]
        need([fact.get(k) for k in ('company_id','conversation_id','conversation_kind','author_id','author_kind','kind','body')]==[self.im.workspace,room,'direct',self.desk.roles[room],'human','text',row['body']],'ORIGIN_SCOPE')
        return row['body'],row.get('quoted_message_id')

    def post(self,room,quote,text):
        self.check(room);need(safe_body(text),'BAD_TEXT')
        args=['reply',room]+(['--quote',quote] if quote else [])+['--',text]
        effect,=self.im.cli(*args)['sideEffects'];rid=effect.get('messageId')
        need(employee.handle(rid) and [effect.get(k) for k in ('event','companyId','conversationId','authorId','quotedMessageId')]==['message.posted',self.im.workspace,room,self.im.emp,quote],'POST_UNKNOWN')
        r,=[x for x in self.im.rows('messages',room) if x.get('id')==rid]
        need((r['author_id'],r['body'],r.get('quoted_message_id'))==(self.im.emp,text,quote),'POST_UNKNOWN')
        self.trace(stage='posted',room=room,quote=quote,rid=rid,sha=hashlib.sha256(text.encode()).hexdigest())
        return rid

    def run_tool(self,mid,text,restricted):
        t=self.b['target'];self.check(self.room)
        with tempfile.TemporaryDirectory(dir='/tmp') as home:
            answer,proof=weekly_engine.answer(ACTIVE,Path(home),self.b['model_base'],self.persona,t['tenant'],t['employee'],self.room,text,[] if restricted else self.history[-4:])
        need(proof['finish']=='completed' and proof['sdk_exit']==0,'SDK_RESULT')
        self.trace(stage='turn',mid=mid,**proof)
        if proof['calls']:
            call,=proof['calls'];return discussion.render(call,restricted)
        need(not restricted and not re.search('销售额|净额|退款额|销售数据|销售汇总|周报|本周销售|这周销售|按区域|按地区',text) and not re.search(r'\d+\s*元',answer),'REPORT_NOT_READ')
        return answer

    def receive(self,room,mid):
        text,quote=self.lookup(room,mid)
        action=self.desk.receive(room,self.desk.roles[room],mid,text,quote)
        if action in ('duplicate','ignore'):return
        self.trace(stage='receive',mid=mid,action=action)
        if action=='ask':
            self.desk.asked(mid,self.post(self.room,None,ASK+'（'+mid[-6:]+'）'))
            return
        if action=='clarify':self.post(room,mid,CLARIFY);return
        if action=='restricted':self.post(room,mid,'同事试用入口仅可询问本周销售净额，需由负责人确认口径。');return
        restricted=action!='talk'
        if restricted:
            _,origin=action
            source=self.lookup(self.other,origin)
            expected=self.db.execute('SELECT original_sha FROM origin_hash WHERE mid=?',(origin,)).fetchone()
            need(expected==(hashlib.sha256(source[0].encode()).hexdigest(),) and not source[1],'ORIGINAL_CHANGED')
            ask,=[r for r in self.im.rows('messages',room) if r['id']==quote]
            need(ask['author_id']==self.im.emp and ask['body']==ASK+'（'+origin[-6:]+'）','ASK_CHANGED')
        try:
            answer=self.run_tool(mid,QUERY if restricted else text,restricted)
        except Exception as e:
            code=str(e) if re.fullmatch('[A-Z_]{3,60}',str(e)) else 'WEEKLY_UNAVAILABLE'
            self.trace(stage='failed',mid=mid,code=code,kind=type(e).__name__)
            self.post(room,mid,'本次未能核实结果（'+code+'），请检查模型或任务授权。');return
        need(self.lookup(room,mid)==(text,quote),'CHANGED')
        if restricted:
            need(self.lookup(self.other,origin)==source,'ORIGINAL_CHANGED')
            rid=self.post(self.other,origin,answer);self.desk.delivered(origin,rid);self.post(room,mid,ACK)
        else:
            rid=self.post(room,mid,answer)
            pilot_policy.remember(self.db,mid,text,rid,answer)
            self.history.append(dict(user=text,assistant=answer));self.history=self.history[-4:]

    def scan(self,room):
        if room not in self.desk.roles:return
        self.check(room)
        for row in self.im.rows('messages',room):
            mid=row['id']
            if row['author_id']!=self.desk.roles[room] or self.db.execute('SELECT 1 FROM claims WHERE id=?',(mid,)).fetchone():continue
            if not employee.handle(mid) or not safe_body(row.get('body')):continue
            with self.db as db:db.execute('INSERT OR IGNORE INTO origin_hash VALUES(?,?)',(mid,hashlib.sha256(row['body'].encode()).hexdigest()))
            try:
                self.receive(room,mid)
                self.trace(stage='settled',mid=mid)
            except Exception as e:
                self.trace(stage='refused',mid=mid,code=str(e) if re.fullmatch('[A-Z_]{3,60}',str(e)) else type(e).__name__)
                raise

def serve(b):
    t=b['target'];emp=t['employee'];room=b['room'];need(employee.handle(emp) and employee.handle(t['workspace']) and employee.handle(room) and employee.handle(b['computer']) and profile.hex64(b['public']) and profile.hex64(b['digest']) and type(b['revision']) is int and b['revision']>0 and type(b['device_token']) is str and 0<len(b['device_token'])<=2048,'BOOT')
    need({n for _,n in socket.if_nameindex()}=={'lo'} and not Path('/mnt').exists() and STATE==STATE.resolve(strict=True) and STATE.stat().st_uid==os.geteuid() and not STATE.stat().st_mode&0o077,'PRIVATE_SEAT_REQUIRED')
    p=active_profile(b);need(not any(p[k] for k in ('skills','plugins','groups')),'PROFILE');runtime_files();need(employee.handle(p['owner']) and p['owner']!=emp,'OWNER_SCOPE')
    lock=(STATE/'worker.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    path=STATE/'progress.sqlite'
    if os.path.lexists(path):
        s=path.lstat()
        need(stat.S_ISREG(s.st_mode) and s.st_uid==os.geteuid() and s.st_nlink==1 and not s.st_mode&0o077 and s.st_size>0,'WORKSPACE_FILE')
    db=sqlite3.connect(path);db.execute('PRAGMA synchronous=FULL')
    native=Native(b,p['owner']);sales=Sales(b,p,native,db)
    facts=dict(tenant=t['tenant'],workspace=t['workspace'],employee=emp,computer=b['computer'],revision=b['revision'],digest=b['digest'],room=room,heartbeat=True)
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
            threading.Thread(target=observe,daemon=True).start()
            for kind,data in stream:
                if kind=='ping':active_profile(b);native.pulse();last_pulse[0]=time.monotonic();continue
                if kind=='wake' and data.get('reason')=='message.new' and data.get('kind')=='wake':
                    sales.scan(data.get('conversationId'))
                    native.pulse();last_pulse[0]=time.monotonic()
    finally:
        stop.set();last_pulse[0]=0;res.close();conn.close();db.close();lock.close()

if __name__=='__main__':
    try:
        os.umask(0o077);line=sys.stdin.buffer.readline(8193);need(0<len(line)<=8192 and line.endswith(b'\n') and not sys.stdin.buffer.read(1),'BOOT');b=json.loads(line);sys.stdin.close();need(type(b) is dict and set(b)=={'target','revision','digest','public','computer','room','im_base','model_base','device_token'},'BOOT');serve(b)
    except Exception:sys.exit(2)