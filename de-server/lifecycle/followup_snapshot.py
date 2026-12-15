"""Acquire only committed follow-up v1 rows from a single SQLite read transaction.
The CLI expects fixed, separately provisioned mounts. No source checkpoint, restore or employee activation.
"""
from contextlib import closing
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
import json,os,sqlite3,stat,sys,tempfile,time,zipfile
# Resolve the fixed sibling module from the trusted program tree even under python -I.
sys.path.insert(0,str(Path(__file__).resolve().parent))
import rollback_preflight as pre

H=lambda b:sha256(b).hexdigest()
need=pre.need
SOURCE='business.sqlite'
MAX_WAL=64*1024*1024

def _check_request(r):
    need(type(r) is dict and set(r)=={'format','capture_id','binding','source_dev','source_ino','reader_sha256'} and r['format']=='de-followup-capture/1','CAPTURE_REQUEST')
    need(type(r['capture_id']) is str and pre.UUID.fullmatch(r['capture_id']) and type(r['binding']) is str and pre.HEX.fullmatch(r['binding']),'CAPTURE_REQUEST')
    need(type(r['source_dev']) is int and r['source_dev']>=0 and type(r['source_ino']) is int and r['source_ino']>0,'CAPTURE_REQUEST');need(r['reader_sha256']==pre.READER_SHA,'READER_PIN')

def _layout(source,r):
    names=set(os.listdir(source));need(SOURCE in names and names<={SOURCE,SOURCE+'-wal',SOURCE+'-shm'},'SOURCE_SET')
    for name in names:
        s=(source/name).lstat();need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and not getattr(s,'st_file_attributes',0)&1024,'SOURCE_FILE');need(s.st_size<=(pre.LIMIT if name==SOURCE else MAX_WAL),'SOURCE_LIMIT')
        if name==SOURCE:need((s.st_dev,s.st_ino)==(r['source_dev'],r['source_ino']),'SOURCE_IDENTITY')

def _project(conn,binding):
    return pre.validated_rows(conn,binding)

def _read(source,r):
    # mode=ro (NOT immutable=1) is essential for a live WAL database. Do not checkpoint it.
    with closing(sqlite3.connect((source/SOURCE).as_uri()+'?mode=ro',uri=True,isolation_level=None,timeout=3)) as db:
        db.execute('PRAGMA trusted_schema=OFF');db.execute('PRAGMA query_only=ON');db.execute('PRAGMA temp_store=MEMORY');db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED,0);db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH,1024*1024)
        end=time.monotonic()+10;db.set_progress_handler(lambda: int(time.monotonic()>end),10000);db.execute('BEGIN');start=datetime.now(timezone.utc).isoformat()
        # First B-tree read fixes visibility for all subsequent queries (including validation).
        db.execute('SELECT rootpage FROM main.sqlite_schema LIMIT 1').fetchone();fixed=datetime.now(timezone.utc).isoformat()
        size=db.execute('PRAGMA page_count').fetchone()[0]*db.execute('PRAGMA page_size').fetchone()[0];need(0<size<=pre.LIMIT,'SOURCE_LIMIT');mode=db.execute('PRAGMA journal_mode').fetchone()[0];need(mode in ('delete','wal'),'JOURNAL_MODE')
        rows=_project(db,r['binding']);db.execute('ROLLBACK');return rows,mode,start,fixed

def _image(rows,binding):
    # Rebuild the allowlisted projection; do not copy old free pages, private tables, or WAL frames.
    with closing(sqlite3.connect(':memory:')) as clean:
        clean.execute(pre.DDL);clean.executemany('INSERT INTO followups VALUES(?,?,?,?,?,?,?,?)',(rows[k] for k in sorted(rows)));clean.commit();image=clean.serialize()
    need(pre.records(image,binding)==rows,'REBUILD_MISMATCH');return image

def collect(source,out,request):
    r=dict(request) if type(request) is dict else request;_check_request(r);source,out=Path(source),Path(out)
    need(all(p.is_absolute() and p.resolve(strict=True)==p and p.is_dir() and not p.is_symlink() for p in (source,out)) and not(source.is_relative_to(out) or out.is_relative_to(source)),'DIRECTORIES')
    need(not os.path.samestat(source.stat(),out.stat()),'DIRECTORIES')
    name=r['capture_id']+'.zip';final=out/name;need(not os.path.lexists(final),'CAPTURE_EXISTS');_layout(source,r)
    try:rows,mode,start,fixed=_read(source,r);image=_image(rows,r['binding'])
    except sqlite3.Error:raise pre.Refused('SOURCE_UNAVAILABLE') from None
    _layout(source,r)
    manifest=dict(format='de-followup-snapshot/1',capture_id=r['capture_id'],binding=r['binding'],reader_sha256=pre.READER_SHA,source=dict(kind='employee-followups-v1',file=SOURCE,device=r['source_dev'],inode=r['source_ino'],journal_mode=mode),selection='current committed followups in one SQLite read transaction',cut_not_before=start,cut_not_after=fixed,rows=len(rows),image_sha256=H(image),image_bytes=len(image),restore_allowed=False,activation_allowed=False)
    content=json.dumps(manifest,sort_keys=True,ensure_ascii=True,separators=(',',':')).encode()+b'\n';fd,tmp=tempfile.mkstemp(dir=out,prefix='.capture-',suffix='.tmp')
    try:
        with os.fdopen(fd,'w+b') as stream:
            with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_STORED) as archive:archive.writestr('business.sqlite',image);archive.writestr('source.json',content)
            stream.flush();os.fsync(stream.fileno());stream.seek(0);archive_hash=H(stream.read())
        try:os.link(tmp,final)  # publication never replaces the original, including concurrent collisions
        except FileExistsError:raise pre.Refused('CAPTURE_EXISTS') from None
    finally:os.unlink(tmp)
    if os.name=='posix':
        d=os.open(out,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(d)
        finally:os.close(d)
    return dict(capture_id=r['capture_id'],archive=name,archive_sha256=archive_hash,manifest_sha256=H(content),rows=len(rows),image_sha256=H(image),restore_allowed=False,activation_allowed=False)

def main():
    need(sys.platform=='linux' and os.geteuid()!=0 and len(sys.argv)==1,'PRIVATE_READER');source=Path('/followup-work');out=Path('/snapshot-output');need(os.statvfs(source).f_flag&os.ST_RDONLY,'READ_ONLY_REQUIRED');s=out.stat();need(s.st_uid==os.geteuid() and s.st_mode&0o777==0o700,'PRIVATE_OUTPUT');os.umask(0o077)
    raw=sys.stdin.buffer.read(4097);need(0<len(raw)<=4096,'CAPTURE_REQUEST');return collect(source,out,json.loads(raw.decode('utf-8'),object_pairs_hook=pre.unique))
if __name__=='__main__':
    try:v=main();rc=0
    except pre.Refused as e:v={'error':e.code};rc=2
    except (OSError,ValueError,TypeError,UnicodeError,RecursionError):v={'error':'CAPTURE_UNAVAILABLE'};rc=2
    print(json.dumps(v,sort_keys=True));sys.exit(rc)
