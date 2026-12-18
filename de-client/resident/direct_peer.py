"""Private Cumora reader/writer in the same process as GroupTurn."""
import json,sqlite3,re,socket,subprocess,os,time
from contextlib import closing
from pathlib import Path
from model_bridge import require
from employee_runtime import Runtime, PREFIX,INSTALL,ROOT
from turn_host import code

class LocalRuntime(Runtime):
    # A private mount namespace, not the system /var/lib runtime tree.
    def call(self,script,arg='',data=b''):
        prefix=PREFIX.replace('/var/lib/weyai-runtime','/run/team-kits')
        result=subprocess.run(['/bin/bash','-c',prefix+script,'runtime',self.nonce,self.pin,arg],cwd=ROOT,input=data,capture_output=True,timeout=60)
        require(result.returncode==0,'RUNTIME_INSTALL' if script==INSTALL else 'RUNTIME_FAILED')
        return result.stdout

def rpc(**packet):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(190);sock.connect('/run/model.sock')
        sock.sendall(json.dumps(packet).encode()+b'\n')
        with sock.makefile('rb') as f:result=json.loads(f.readline(4*1024*1024))
        if 'error' in result:raise ValueError(result['error'])
        return result['answer']

class Direct:
    def __init__(self,host,peer,boot):
        self.host=host;self.peer=peer;self.room=boot['direct'];self.worker=peer.turn.binding['employee'];self.owner=host.profile['owner']
        self.cap=boot['filecap'];self.runtime=LocalRuntime(boot['kit']);host.workspace.runtime=self.runtime
        self.runtime.ensure();self.next_poll=0
        host.peer=self
        self.cursor=0
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS direct_inbox(room TEXT,mid TEXT PRIMARY KEY)')
            db.execute('CREATE TABLE IF NOT EXISTS direct_cursor(room TEXT PRIMARY KEY,seq INTEGER)')
            x=db.execute('SELECT room,seq FROM direct_cursor').fetchall()
            if x:
                require(len(x)==1 and x[0][0]==self.room,'DM_BINDING');self.cursor=x[0][1]
            else:self.skip()
    from contextlib import contextmanager
    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.host.bridge.db.as_uri()+'?mode=rw',uri=True)) as db,db:
            self.host.bridge._check(db);yield db
    def request(self,q,timeout):
        if q['op']=='model_take':return {'work':None}
        require(q['op']=='deliver_file','DM_REQUEST')
        return dict(rid=self.files('deliver',q['origin'],name=q['name'],data=q['data']))
    def files(self,op,mid,**kwargs):
        return rpc(files=op,worker=self.worker,cap=self.cap,mid=mid,**kwargs)
    def cli(self,*args):
        r=self.peer._api('cli',json.dumps(dict(argv=list(args))).encode())
        require(r.get('ok') is True and r['exitCode']==0,'DM_CLI');return r
    def rows(self):
        rows=json.loads(self.cli('messages',self.room,'--json')['text'])
        require(isinstance(rows,list) and all(r['author_id'] in (self.owner,self.worker) for r in rows),'DM_SCOPE')
        return rows
    def advance(self,seq):
        with self.db() as db:db.execute('INSERT OR REPLACE INTO direct_cursor VALUES(?,?)',(self.room,seq))
        self.cursor=seq
    def skip(self):
        rows=self.rows();self.advance(rows[-1]['sequence'] if rows else 0)
    def work_state(self,mid,state,reply=None):
        # Legacy transports do not implement the native progress channel.
        pass

    def poll(self):
        now=time.monotonic()
        if now<self.next_poll:return
        self.next_poll=now+.8
        rows=self.rows()
        for i,r in enumerate(rows):
            seq=r['sequence'];mid=r['id']
            if seq<=self.cursor:continue
            require(seq==self.cursor+1,'DM_GAP')
            if r['author_id']!=self.owner or r.get('kind')!='text':self.advance(seq);continue
            require(re.fullmatch('m-[A-Za-z0-9_-]{1,126}',mid),'DM_ORIGIN')
            with self.db() as db:claimed=db.execute('INSERT OR IGNORE INTO direct_inbox VALUES(?,?)',(self.room,mid)).rowcount
            if claimed:
                h=self.host;epoch=h.generation;h._check(epoch)
                self.work_state(mid,'running')
                pairs=[];by_id={m['id']:m for m in rows[:i] if m['author_id']==self.owner}
                for prev in rows[:i]:
                    user=by_id.get(prev.get('quoted_message_id'))
                    if user and prev['author_id']==self.worker and prev.get('body') and not prev.get('attachments'):
                        pairs.extend([dict(role='user',content=user['body'] or '[附件]'),dict(role='assistant',content=prev['body'])])
                messages=[dict(role='system',content='负责人私聊'),*pairs[-4:],dict(role='user',content=r['body'] or '[附件]')]
                job=dict(origin=mid,id=mid,messages=messages,quote=r.get('quoted_message_id'))
                try:
                    if r.get('attachment') or r.get('attachments') or r['body']=='[附件]':job['files']=self.files('incoming',mid)
                    answer=h.respond(job)['text'].strip();h.last_error=None
                except Exception as exc:
                    h.last_error=code(exc);answer='本次处理未完成：'+h.last_error
                h._check(epoch)
                require(answer and not answer.startswith('--as') and not re.search(r'</?(tool_call|function_call)>',answer,re.I),'DM_BODY')
                effect,=self.cli('reply',self.room,'--quote',mid,'--',answer)['sideEffects']
                require(effect['authorId']==self.worker and effect['conversationId']==self.room and effect['quotedMessageId']==mid,'DM_SEND')
                require(any(x['id']==effect['messageId'] and x['body']==answer and x['quoted_message_id']==mid and x['author_id']==self.worker for x in self.rows()),'DM_READBACK')
                self.work_state(mid,'failed' if h.last_error else 'completed',effect['messageId'])
            self.advance(seq);return
