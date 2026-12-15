"""Trusted host reader: ordinary member -> one original native room. No admin, writes or fallback."""
from hashlib import sha256
from http.client import HTTPConnection
from pathlib import Path
import json, os, re, socket, stat, struct, time
from store import Problem, need
from docker_departure_history_projection import checked_history_rows

CODE='DOCKER_HISTORY_MEMBER_READ'
SCOPE={'tenant','workspace','employee','owner','room','request_id','grant_id','snapshot_sha256'}
MAX_BYTES=8<<20

def check(ok):need(ok,409,CODE)
def ident(v):return type(v) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',v)
def hexid(v,n):return type(v) is str and re.fullmatch('[0-9a-f]{%d}'%n,v)
def body_hash(v):
    check(type(v) is str);return sha256(v.encode('utf-8')).hexdigest()
def unique(pairs):
    v=dict(pairs);check(len(v)==len(pairs));return v

def principal(me,scope):
    check(type(me) is dict and type(me.get('user')) is dict and me['user'].get('id')==scope['owner'] and me['user'].get('isAdmin') is False and me.get('activeCompanyId')==scope['workspace'])
    companies=me.get('companies');check(type(companies) is list and len(companies)==1 and type(companies[0]) is dict and companies[0].get('id')==scope['workspace'] and companies[0].get('role')=='member')

class MemberHistoryReader:
    def __init__(self,scope,get):
        check(type(scope) is dict and scope.keys()==SCOPE and all(ident(scope[k]) for k in ('tenant','workspace','employee','owner','room')) and scope['employee']!=scope['owner'] and hexid(scope['request_id'],32) and hexid(scope['grant_id'],32) and hexid(scope['snapshot_sha256'],64) and callable(get))
        self.scope=dict(scope);self._get=get
    def for_lease(self,*,lease_id,native_fence_sha256):
        check(hexid(lease_id,32) and hexid(native_fence_sha256,64));ctx=self.scope|dict(lease_id=lease_id,native_fence_sha256=native_fence_sha256)
        def read(source,context):
            check(source=='member' and type(context) is dict and context==ctx)
            try:rows=self._rows(ctx)
            except Exception:raise Problem(409,CODE) from None
            return ctx|dict(source='member',rows=rows)
        return read
    def _rows(self,scope):
        deadline=time.monotonic()+30
        def get(resource,before=None):
            check(time.monotonic()<deadline);v=self._get(scope['room'],scope['workspace'],resource,before,deadline);check(time.monotonic()<deadline);return v
        principal(get('principal'),scope);pages=[];cursor=None
        for _ in range(20):
            page=get('history',cursor);check(type(page) is list and len(page)<=100);last=0;out=[]
            for r in page:
                check(type(r) is dict and r.get('conversationId')==scope['room'] and type(r.get('sequence')) is int and last<r['sequence']<(cursor or 2**31));last=r['sequence']
                q=r['quoted'];qid=r['quotedMessageId'];check((q is None and qid is None) or (type(q) is dict and type(qid) is str and qid==q.get('id')))
                quote=None if q is None else [qid,q['sequence'],q['authorId'],q['kind'],body_hash(q['body'])]
                out.append([r['id'],last,r['authorId'],r['kind'],body_hash(r['body']),quote])
            pages.append(out)
            if len(out)<100:
                rows=[r for p in reversed(pages) for r in p];checked_history_rows(rows);principal(get('principal'),scope);return rows
            cursor=out[0][1]
        raise Problem(409,CODE)

class UnixMemberGET:
    """Linux single enrolled peer, member secret obtained only after verifying the server.
    The host owns socket path/ancestors and session supplier. Never install a transport
    directly from a request. Native member GET handlers may update session activity;
    the trusted listener/DB must enforce read-only operation independently.
    """
    def __init__(self,*,path,dir_pin,socket_pin,peer_uid,workspace,room,member_session):
        check(os.name=='posix' and hasattr(socket,'SO_PEERCRED') and ident(workspace) and ident(room) and
              type(peer_uid) is int and peer_uid>=0 and callable(member_session) and
              all(type(p) is tuple and len(p)==2 and all(type(x) is int and x>=0 for x in p) and p[1]>0 for p in (dir_pin,socket_pin)))
        self.path=Path(path);self.parent_pin=dir_pin;self.pin=socket_pin;self.uid=peer_uid;self.workspace=workspace;self.room=room;self.session=member_session
    def _pin(self):
        p=self.path;check(p.is_absolute() and p.resolve(strict=True)==p);d=p.parent.lstat();s=p.lstat()
        check(stat.S_ISDIR(d.st_mode) and not d.st_mode&0o022 and stat.S_ISSOCK(s.st_mode) and not s.st_mode&0o022 and s.st_uid==self.uid and (d.st_dev,d.st_ino)==self.parent_pin and (s.st_dev,s.st_ino)==self.pin)
    def __call__(self,room,workspace,resource,before,deadline):
        check(room==self.room and workspace==self.workspace and type(deadline) in (int,float))
        if resource=='principal' and before is None:path='/api/auth/me'
        elif resource=='history':
            check(before is None or (type(before) is int and 0<before<2**31));path='/api/conversations/'+self.room+'/messages?limit=100'+('' if before is None else '&before='+str(before))
        else:raise Problem(409,CODE)
        conn=HTTPConnection('localhost');sock=None
        try:
            self._pin();t=deadline-time.monotonic();check(t>0);sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);sock.settimeout(min(4,t));sock.connect(str(self.path));_,uid,_=struct.unpack('3i',sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize('3i')));check(uid==self.uid);self._pin()
            token=self.session();check(type(token) is str and re.fullmatch('[A-Za-z0-9_-]{43}',token));conn.sock=sock
            conn.request('GET',path,headers={'Authorization':'Bearer '+token,'X-Company-Id':workspace,'Accept':'application/json','Cache-Control':'no-store','Connection':'close'})
            with conn.getresponse() as response:
                check(response.status==200 and response.headers.get_content_type()=='application/json' and not response.getheader('Content-Encoding'));length=response.length;check(length is None or 0<length<=MAX_BYTES)
                chunks=[];size=0
                while True:
                    t=deadline-time.monotonic();check(t>0);sock.settimeout(min(4,t)) if sock.fileno()!=-1 else None
                    chunk=response.read1(min(65536,MAX_BYTES+1-size));size+=len(chunk);check(size<=MAX_BYTES)
                    if not chunk:break
                    chunks.append(chunk)
                check(size and (length is None or length==size));data=json.loads(b''.join(chunks).decode('utf8'),object_pairs_hook=unique,parse_constant=lambda _:check(False))
            self._pin();check(time.monotonic()<deadline);return data
        except Exception:raise Problem(409,CODE) from None
        finally:
            conn.close()
            if sock is not None:sock.close()

class HistoryReaders:
    """Bind the two separate sources to the same request's lease; no fallback/merging."""
    def __init__(self,member,sql,*,lease_id,native_fence_sha256):
        tags=dict(lease_id=lease_id,native_fence_sha256=native_fence_sha256)
        self._member=member.for_lease(**tags);self._sql=sql.for_lease(**tags)
    def read_history(self,source,context):
        if source=='member':return self._member(source,context)
        if source=='sql':return self._sql(source,context)
        raise Problem(409,CODE)
