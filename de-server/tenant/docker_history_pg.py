"""Host-only PostgreSQL reader: one enrolled identity, original room and request.
No endpoint, credentials, SQL or arbitrary EXEC supplied by a message or action.
The host owns enrollment and transport pins. A successful SELECT is not a writer fence.
"""
import json,os,re,secrets,stat,subprocess
from pathlib import Path
from store import Problem,need
from docker_departure_history_projection import checked_history_rows

CODE='DOCKER_HISTORY_DB_READ'
SCOPE=('tenant','workspace','employee','room','owner','grant_id','request_id','snapshot_sha256')
ORIGIN=('realm','role','database','database_oid')
ROOM=('workspace','employee','room','owner')
PGNAME=re.compile('[a-z][a-z0-9_]{0,62}').fullmatch
IDENT=re.compile('[A-Za-z0-9][A-Za-z0-9_.-]{0,79}').fullmatch

def check(ok):need(ok,409,CODE)
def match(p,v):return type(v) is str and bool(p(v))
def hx(v,n):return type(v) is str and bool(re.fullmatch('[0-9a-f]{%d}'%n,v))

class LocalPgTransport:
    """Fixed local PG16 psql. Trusted owner pins the socket directory, socket inode and OS peer.
    No TCP, password prompts, startup scripts, ambient PG variables or dynamic queries.
    """
    def __init__(self,*,socket_dir,dir_pin,socket_pin,server_os_user,role,database,port):
        check(os.name=='posix' and match(PGNAME,role) and match(PGNAME,database) and match(PGNAME,server_os_user) and
              type(port) is int and 0<port<65536 and all(type(pin) is tuple and len(pin)==2 and all(type(x) is int for x in pin) for pin in (dir_pin,socket_pin)))
        self.path=Path(socket_dir);self.dir_pin=dir_pin;self.socket_pin=socket_pin;self.peer=server_os_user;self.db=database;self.role=role;self.port=port
    def _check_socket(self):
        p=self.path;check(p.is_absolute() and p.resolve(strict=True)==p);d=p.lstat();s=(p/('.s.PGSQL.'+str(self.port))).lstat()
        check(stat.S_ISDIR(d.st_mode) and d.st_mode&0o022==0 and stat.S_ISSOCK(s.st_mode) and
              (d.st_dev,d.st_ino)==self.dir_pin and (s.st_dev,s.st_ino)==self.socket_pin)
    def __call__(self,nonce):
        check(hx(nonce,64));self._check_socket()
        args=['/usr/lib/postgresql/16/bin/psql','-XqAtw','-v','ON_ERROR_STOP=1','-h',str(self.path),'-p',str(self.port),'-U',self.role,'-d',self.db]
        query="BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; SET LOCAL search_path=pg_catalog; SET LOCAL statement_timeout='4s'; SELECT de_history.read_summary('"+nonce+"'); COMMIT;"
        env={'LC_ALL':'C.UTF-8','PGREQUIREPEER':self.peer,'PGREQUIREAUTH':'none','PGCLIENTENCODING':'UTF8','PGCONNECT_TIMEOUT':'3','PGPASSFILE':'/proc/self/fd/-1','HOME':'/nonexistent'}
        p=subprocess.run(args,input=query.encode(),capture_output=True,env=env,timeout=8)
        self._check_socket();check(p.returncode==0 and not p.stderr and 0<len(p.stdout)<=2**21)
        return json.loads(p.stdout)

class HistoryReader:
    def __init__(self,scope,origin,transport):
        check(type(scope) is dict and scope.keys()==set(SCOPE) and type(origin) is dict and origin.keys()==set(ORIGIN) and callable(transport))
        check(all(match(IDENT,scope[k]) for k in SCOPE[:5]) and scope['employee']!=scope['owner'] and hx(scope['grant_id'],32) and hx(scope['request_id'],32) and hx(scope['snapshot_sha256'],64))
        check(hx(origin['realm'],64) and all(match(PGNAME,origin[k]) for k in ('role','database')) and type(origin['database_oid']) is str and re.fullmatch('[1-9][0-9]{0,9}',origin['database_oid']))
        self._scope=dict(scope);self._origin=dict(origin);self._query=transport
    def _read(self):
        nonce=secrets.token_hex(32);expected=self._scope|self._origin|{'challenge':nonce}
        try:
            data=self._query(nonce);check(type(data) is dict and data.keys()==set(expected)|{'rows'} and all(data[k]==v for k,v in expected.items()))
            checked_history_rows(data['rows']);return data['rows']
        except Exception:raise Problem(409,CODE) from None
    def before(self):return {k:self._scope[k] for k in ROOM}|{'rows':self._read()}
    def for_lease(self,*,lease_id,native_fence_sha256):
        check(hx(lease_id,32) and hx(native_fence_sha256,64));ctx=self._scope|dict(lease_id=lease_id,native_fence_sha256=native_fence_sha256)
        def read(source,context):
            check(source=='sql' and type(context) is dict and context==ctx)
            return ctx|{'source':'sql','rows':self._read()}
        return read
