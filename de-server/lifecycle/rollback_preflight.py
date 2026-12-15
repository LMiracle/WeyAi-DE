"""T13 local feasibility check, not a deployment/restore command. Trust pins come from the operator.
Supported consumer contract: followup-work.mjs v1. Only standalone closed SQLite images; no WAL replay.
"""
from contextlib import closing
from datetime import date
from hashlib import sha256
import json,os,re,sqlite3,stat,sys

READER_SHA='68981b5f51e0b5b27aa7b3c1a1bf48b8d49a92a5bba42093dae34401b190780b'
LIMIT=16*1024*1024
MAX_ROWS=50000
NAMES=('before.sqlite','current.sqlite','followup-work.mjs')
DDL="""CREATE TABLE followups(
    recordId TEXT PRIMARY KEY,ticket TEXT NOT NULL UNIQUE,attempt TEXT NOT NULL UNIQUE,binding TEXT NOT NULL,messageId TEXT NOT NULL,due TEXT NOT NULL,action TEXT NOT NULL CHECK(action='sales.followup.register'),status TEXT NOT NULL CHECK(status='needs_review'))"""
HEX=re.compile('[0-9a-f]{64}'); UUID=re.compile('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'); ID=re.compile('[A-Za-z0-9][A-Za-z0-9_.-]{0,79}')
class Refused(ValueError):
    def __init__(self,code):super().__init__(code);self.code=code

def need(ok,code):
    if not ok:raise Refused(code)

def pins(m):
    fields={'binding','before_sha256','current_sha256','reader_sha256'}
    need(type(m) is dict and set(m)==fields|{'format'} and m['format']=='de-followup-preflight/1' and all(isinstance(m[k],str) and HEX.fullmatch(m[k]) for k in fields),'MANIFEST')
    need(m['reader_sha256']==READER_SHA,'READER_PIN')

def validated_rows(db,binding):
    # No views, triggers, virtual tables, auxiliary ledgers or ad-hoc schema transformations.
    objects=db.execute('SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name LIMIT 5').fetchall();expected=[('index',f'sqlite_autoindex_followups_{n}','followups',None) for n in (1,2,3)]
    need(len(objects)==4 and objects[:3]==expected and objects[3][:3]==('table','followups','followups') and ' '.join(objects[3][3].split())==' '.join(DDL.split()),'DATA_SCHEMA')
    need(db.execute('PRAGMA user_version').fetchone()==(0,) and db.execute('PRAGMA application_id').fetchone()==(0,),'DATA_SCHEMA');need(db.execute('PRAGMA integrity_check(1)').fetchone()==('ok',),'SQLITE_IMAGE')
    result={}
    for x in db.execute('SELECT recordId,ticket,attempt,binding,messageId,due,action,status FROM followups LIMIT ?', (MAX_ROWS+1,)):
        need(len(result)<MAX_ROWS,'ROW_LIMIT');need(all(type(v) is str for v in x) and all(UUID.fullmatch(v) for v in x[:3]) and ID.fullmatch(x[4]) and re.fullmatch('20[0-9]{2}-[0-9]{2}-[0-9]{2}',x[5]) and x[6:]==('sales.followup.register','needs_review'),'ROW_FORMAT')
        try:date.fromisoformat(x[5])
        except ValueError:raise Refused('ROW_FORMAT') from None
        need(x[3]==binding,'ROW_SCOPE');need(x[0] not in result,'ROW_FORMAT');result[x[0]]=x
    return result

def records(img,binding):
    need(type(img) is bytes and 100<=len(img)<=LIMIT and img[:16]==b'SQLite format 3\0' and img[18:20]==bytes((1,1)),'SQLITE_IMAGE')
    try:
        with closing(sqlite3.connect(':memory:')) as db:
            db.deserialize(img);db.execute('PRAGMA trusted_schema=OFF');db.execute('PRAGMA query_only=ON');db.execute('PRAGMA temp_store=MEMORY');db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED,0);db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH,1024*1024)
            return validated_rows(db,binding)
    except sqlite3.Error:raise Refused('SQLITE_IMAGE') from None

def compare(manifest,before,current,reader):
    pins(manifest);need(type(reader) is bytes and len(reader)<=65536 and sha256(reader).hexdigest()==READER_SHA,'READER_PIN');need(all(type(x) is bytes and len(x)<=LIMIT and sha256(x).hexdigest()==manifest[k] for x,k in [(before,'before_sha256'),(current,'current_sha256')]),'IMAGE_PIN')
    old=records(before,manifest['binding']);new=records(current,manifest['binding']);need(not(old.keys()-new.keys()),'HISTORICAL_ROWS_MISSING');need(all(new[k]==v for k,v in old.items()),'HISTORICAL_ROWS_CHANGED');added=len(new)-len(old)
    return dict(format='de-followup-preflight-result/1',comparison='retain_current' if added else 'equivalent',snapshot_rows=len(old),current_rows=len(new),current_only=added,reader_sha256=READER_SHA,before_sha256=manifest['before_sha256'],current_sha256=manifest['current_sha256'],restore_allowed=False,activation_allowed=False)

def unique(pairs):
    need(len(dict(pairs))==len(pairs),'MANIFEST');return dict(pairs)

def inspect_directory(directory,m):
    pins(m);need(sys.platform=='linux' and os.geteuid()!=0,'PRIVATE_READER');need(os.path.isabs(directory) and os.path.realpath(directory)==directory,'COPY_DIRECTORY');d=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        need(os.fstatvfs(d).f_flag & os.ST_RDONLY,'READ_ONLY_REQUIRED');need(set(os.listdir(d))==set(NAMES),'INPUT_SET');parts=[]
        for n in NAMES:
            fd=os.open(n,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=d)
            with os.fdopen(fd,'rb') as f:
                s=os.fstat(f.fileno());cap=65536 if n.endswith('.mjs') else LIMIT
                need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and 0<s.st_size<=cap,'COPY_FILE');b=f.read(cap+1);need(len(b)==s.st_size,'COPY_FILE');parts.append(b)
        return compare(m,*parts)
    finally:os.close(d)

def main(argv):
    need(len(argv)==2,'USAGE');data=sys.stdin.buffer.read(4097);need(0<len(data)<=4096,'MANIFEST');m=json.loads(data.decode('utf-8'),object_pairs_hook=unique);return inspect_directory(argv[1],m)
if __name__=='__main__':
    try:out=main(sys.argv);rc=0
    except Refused as e:out={'error':e.code,'restore_allowed':False,'activation_allowed':False};rc=2
    except (OSError,ValueError,TypeError,RecursionError,sqlite3.Error):out={'error':'INPUT_UNAVAILABLE','restore_allowed':False,'activation_allowed':False};rc=2
    print(json.dumps(out,sort_keys=True));sys.exit(rc)
