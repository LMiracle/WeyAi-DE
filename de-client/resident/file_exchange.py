"""Attachment ledger in the employee-bound DB; no automatic retry after an ambiguous POST."""
import base64,hashlib,re,sqlite3
from contextlib import contextmanager,closing
from model_bridge import require

MAX=2*1024*1024

def digest(data):return hashlib.sha256(data).hexdigest()

class Exchange:
    def __init__(self,host):
        self.h=host;self.w=host.workspace
        with self.tx() as db:
            db.execute('CREATE TABLE IF NOT EXISTS inbox(aid TEXT PRIMARY KEY,mid TEXT,path TEXT UNIQUE,sha TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS outbox(mid TEXT PRIMARY KEY,path TEXT UNIQUE,sha TEXT,rid TEXT UNIQUE)')

    @contextmanager
    def tx(self):
        with closing(sqlite3.connect(self.h.bridge.db.as_uri()+'?mode=rw',uri=True)) as db,db:
            db.execute('BEGIN IMMEDIATE');self.h.bridge._check(db)
            yield db

    def receive(self,mid,items):
        staged=[];total=0
        for item in items:
            aid,name=item['id'],item['name']
            require(type(aid)==str and 0<len(aid)<=256 and type(name)==str and 0<len(name)<=96 and '/' not in name,'FILE_NAME')
            self.w.path(name)
            data=base64.b64decode(item['data'],validate=True);total+=len(data)
            require(total<=MAX and len(staged)<8,'FILE_SIZE')
            path='in_'+digest((mid+'|'+aid).encode())[:14]+'_'+name
            staged.append((aid,path,data))
        with self.tx() as db:
            for aid,path,data in staged:
                prior=db.execute('SELECT mid,path,sha FROM inbox WHERE aid=?',(aid,)).fetchone()
                if prior:
                    require(prior==(mid,path,digest(data)) and self.w.read(path)==data,'ATTACHMENT_CHANGED')
                else:
                    if self.w.path(path).exists():require(self.w.read(path)==data,'FILE_CONFLICT')
                    else:self.w.write(path,data)
                    require(self.w.read(path)==data,'SAVE_FAILED')
                    db.execute('INSERT INTO inbox VALUES(?,?,?,?)',(aid,mid,path,digest(data)))
        return [path for aid,path,data in staged]

    def context(self,quote):
        with self.tx() as db:
            names=[r[0] for r in db.execute('SELECT path FROM inbox ORDER BY rowid')]
            names.extend(r[0] for r in db.execute('SELECT path FROM outbox WHERE rid IS NOT NULL ORDER BY rowid'))
            if quote:
                chosen=[r[0] for r in db.execute('SELECT path FROM inbox WHERE mid=? UNION ALL SELECT path FROM outbox WHERE rid=? OR (mid=? AND rid IS NOT NULL)',(quote,quote,quote))]
                if chosen:return chosen
        return [n for n in names if self.w.path(n).exists()]

    def reserve(self,mid,path):
        p=self.w.check(self.w.path(path));require(p.is_file() and 0<p.stat().st_size<=MAX,'OUTPUT_SIZE')
        data=self.w.read(path)
        with self.tx() as db:
            require(not db.execute('SELECT 1 FROM inbox WHERE path=? COLLATE NOCASE',(path,)).fetchone(),'NOT_OUTPUT')
            require(db.execute('INSERT OR IGNORE INTO outbox VALUES(?,?,?,NULL)',(mid,path,digest(data))).rowcount,'ALREADY_SENT_OR_UNKNOWN')
        return dict(name=p.name,data=base64.b64encode(data).decode('ascii'))

    def confirm(self,mid,rid):
        require(type(rid)==str and re.fullmatch('m-[A-Za-z0-9_-]{1,126}',rid),'DELIVERY_UNKNOWN')
        with self.tx() as db:
            require(db.execute('UPDATE outbox SET rid=? WHERE mid=? AND rid IS NULL',(rid,mid)).rowcount,'DELIVERY_UNKNOWN')

    def turn(self,epoch,job):
        h=self.h;mid=job['origin'];items=job.get('files',[])
        with h.lock:
            h._check(epoch)
            if items:
                paths=self.receive(mid,items);h.bridge.audit(mid,-2,'收取附件','ok')
            else:paths=self.context(job.get('quote'))
        if not paths:return None
        if items and job['messages'][-1]['content']=='[附件]':return '已保存附件，可以继续告诉我需要如何处理。','receive'
        # A prior workbook must not permanently capture unrelated workstation tasks.
        if not items and not job.get('quote') and hasattr(h,'web'):
            question=job['messages'][-1]['content']
            if not re.search(r'表格|工作表|报表|附件|汇总|排名|排序|分组|求和|excel|xlsx|列名|上一个文件',question,re.I):return None
        import file_tasks
        before=set(self.w.names())
        answer,tool,path=file_tasks.run(h,epoch,mid,job['messages'],paths)
        if path:
            with h.lock:
                h._check(epoch);require(path not in before,'NOT_NEW_OUTPUT')
                transfer=self.reserve(mid,path);h.bridge.audit(mid,-1,'发送附件','started')
                try:
                    response=h.peer.request(dict(op='deliver_file',id=job['id'],origin=mid,**transfer),timeout=18)
                    self.confirm(mid,response.get('rid'))
                except Exception:
                    h.bridge.audit(mid,-1,'发送附件','failed')
                    return '附件发送未确认，请先核对聊天记录，未自动重发。','delivery'
                h.bridge.audit(mid,-1,'发送附件','ok')
        return answer,tool
