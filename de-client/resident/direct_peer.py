"""Private Cumora reader/writer in the same process as GroupTurn."""
import json,sqlite3,re,socket,subprocess,os,time
from contextlib import closing
from pathlib import Path
from model_bridge import require
from employee_runtime import Runtime, PREFIX,INSTALL,ROOT
from turn_host import code
from chat_voice import bubbles,SEP,deliverable,burst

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
        with self.db() as db:
            db.execute('INSERT OR REPLACE INTO direct_cursor VALUES(?,?)',(self.room,seq))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='direct_pending'").fetchone():
                db.execute('DELETE FROM direct_pending WHERE room=? AND seq<=?',(self.room,seq))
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
            group=[r]
            if getattr(self,'native_bursts',False):
                group=burst(rows[i:i+4],self.owner)
                # Yield the worker lock between polls so group messages still progress.
                if len(group)<4 and i+len(group)==len(rows) and group[-1].get('created_at'):
                    from datetime import datetime
                    try:age=time.time()-datetime.fromisoformat(group[-1]['created_at'].replace('Z','+00:00')).timestamp()
                    except (TypeError,ValueError,AttributeError):age=None
                    if age is not None and 0<=age<1.4:
                        self.next_poll=now+1.4-age;return
            with self.db() as db:
                db.execute('CREATE TABLE IF NOT EXISTS direct_bursts(room TEXT,first TEXT,last TEXT,PRIMARY KEY(room,first),UNIQUE(room,last))')
                saved=db.execute('SELECT last FROM direct_bursts WHERE room=? AND first=?',(self.room,mid)).fetchone()
                if saved:
                    end=next((j for j,x in enumerate(rows[i:i+4]) if x['id']==saved[0]),None)
                    require(end is not None,'DM_GAP');group=rows[i:i+end+1]
                    require(all(x['author_id']==self.owner and x['sequence']==seq+j for j,x in enumerate(group)),'DM_SCOPE')
                elif db.execute('SELECT 1 FROM direct_inbox WHERE mid=?',(mid,)).fetchone():group=[r]
                elif len(group)>1:
                    db.execute('INSERT INTO direct_bursts VALUES(?,?,?)',(self.room,mid,group[-1]['id']))
                if len(group)>1:
                    r=dict(group[-1],body='\n'.join(x['body'] for x in group));seq=r['sequence'];mid=r['id']
                    require(re.fullmatch('m-[A-Za-z0-9_-]{1,126}',mid),'DM_ORIGIN')
                db.execute('CREATE TABLE IF NOT EXISTS direct_pending(room TEXT,mid TEXT,seq INTEGER,answer TEXT,state TEXT,PRIMARY KEY(room,mid))')
                claimed=db.execute('INSERT OR IGNORE INTO direct_inbox VALUES(?,?)',(self.room,mid)).rowcount
                pending=db.execute('SELECT answer,state FROM direct_pending WHERE room=? AND mid=? AND seq=?',(self.room,mid,seq)).fetchone()
            h=self.host;epoch=h.generation;h._check(epoch)
            # The cursor may lag a successful IM commit. Never repeat an uncertain model/tool call.
            prior=next((x for x in rows if x['author_id']==self.worker and x.get('quoted_message_id')==mid),None)
            if prior:
                self.work_state(mid,pending[1] if pending else 'completed',prior['id'])
                self.advance(seq);return
            if claimed:
                self.work_state(mid,'running')
                pairs=[];previous_root=None;by_id={m['id']:m for m in rows[:i] if m['author_id']==self.owner}
                for prev in rows[:i]:
                    user=by_id.get(prev.get('quoted_message_id'))
                    if user and re.match(r'^\s*(?:知识库操作|(?:查知识库|知识库检索)[:：\s])',user.get('body') or ''):continue
                    if user and prev['author_id']==self.worker and prev.get('body') and not prev.get('attachments'):
                        if pairs and previous_root==user['id']:pairs[-1]['content']+='\n'+prev['body']
                        else:pairs.extend([dict(role='user',content=user['body'] or '[附件]'),dict(role='assistant',content=prev['body'])])
                        previous_root=user['id']
                messages=[dict(role='system',content='负责人私聊'),*pairs[-4:],dict(role='user',content=r['body'] or '[附件]')]
                job=dict(origin=mid,id=mid,messages=messages,quote=r.get('quoted_message_id'),burst=len(group)>1)
                try:
                    if r.get('attachment') or r.get('attachments') or r['body']=='[附件]':job['files']=self.files('incoming',mid)
                    answer=h.respond(job)['text'].strip();h.last_error=None
                except Exception as exc:
                    h.last_error=code(exc)
                    answer={
                        'ATTACHMENT_UNSUPPORTED':'已收到附件，但我目前无法读取这种格式。请转换为 DOCX、XLSX、PPTX、文本型 PDF 或 UTF-8 文本后重发。',
                        'ATTACHMENT_INVALID':'已收到附件，但文件损坏、加密或格式与扩展名不符，无法读取。请检查后重发。',
                        'ATTACHMENT_LOCKED':'已收到附件，但文件受密码保护。请提供允许读取的未加密副本。',
                        'ATTACHMENT_NO_TEXT':'已收到附件，但没有提取到可读文字。扫描件请先做文字识别。',
                        'ATTACHMENT_COMPLEX':'已收到附件，但展开后内容过大或解析超时，请拆分后重发。',
                        'ATTACHMENT_SIZE':'附件原件已完整保存到工作区，但文件过大，无法直接解析。请拆分后重发需要分析的部分。',
                        'ATTACHMENT_TRANSFER':'附件传输不完整或校验失败，未保存。请重新发送。',
                        'LOCAL_ATTACHMENTS_ONLY':'已收到附件，但我还没有处理工作区文件的权限。',
                    }.get(h.last_error,'本次处理未完成：'+h.last_error)
                h._check(epoch)
                require(answer and not answer.startswith('--as') and not re.search(r'</?(tool_call|function_call)>',answer,re.I),'DM_BODY')
                state='failed' if h.last_error else 'completed'
                if not h.last_error and not job.get('files') and not deliverable(r['body'] or ''):
                    answer=SEP.join(bubbles(r['body'] or '',answer))
            elif pending:
                answer,state=pending
            else:
                answer='本次处理期间服务中断，未能确认任务结果。请先核对已有操作，再决定是否重发。'
                state='failed'
            if not pending:
                with self.db() as db:
                    db.execute('INSERT INTO direct_pending VALUES(?,?,?,?,?)',(self.room,mid,seq,answer,state))
            h._check(epoch)
            effect,=self.cli('reply',self.room,'--quote',mid,'--',answer)['sideEffects']
            require(effect['authorId']==self.worker and effect['conversationId']==self.room and effect['quotedMessageId']==mid,'DM_SEND')
            sent=[x for x in self.rows() if x.get('quoted_message_id')==mid and x['author_id']==self.worker and not x.get('attachments')]
            require(any(x['id']==effect['messageId'] for x in sent) and (any(x['body']==answer for x in sent) or [x['body'] for x in sent]==answer.split(SEP)),'DM_READBACK')
            self.work_state(mid,state,effect['messageId'])
            self.advance(seq);return
