"""Receive a fixed pair of DE follow-up v1 snapshots. Data-only staging; never a restore."""
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
import ctypes,io,json,os,shutil,stat,struct,sys,tempfile,zipfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
import rollback_preflight as pre

H=lambda b:sha256(b).hexdigest()
need=pre.need
MAX_META=4096
MAX_ZIP=pre.LIMIT+2*MAX_META
ROLES=('before','current')

def keys(obj,names):return type(obj) is dict and set(obj)==set(names.split())
def uuid(v):return type(v) is str and pre.UUID.fullmatch(v) is not None
def hexd(v):return type(v) is str and pre.HEX.fullmatch(v) is not None

def registration(r):
    need(keys(r,'format handoff_id binding source_dev source_ino reader_sha256 before current') and r['format']=='de-followup-intake/1' and uuid(r['handoff_id']) and hexd(r['binding']),'REGISTRATION')
    need(type(r['source_dev']) is int and r['source_dev']>=0 and type(r['source_ino']) is int and r['source_ino']>0,'REGISTRATION');need(r['reader_sha256']==pre.READER_SHA,'READER_PIN')
    for k in ROLES:
        x=r[k];need(keys(x,'capture_id archive_sha256 manifest_sha256 image_sha256') and uuid(x['capture_id']) and all(hexd(x[n]) for n in ('archive_sha256','manifest_sha256','image_sha256')),'REGISTRATION')
    need(r['before']['capture_id']!=r['current']['capture_id'] and r['before']['archive_sha256']!=r['current']['archive_sha256'],'REGISTRATION')

def utc(v):
    try:t=datetime.fromisoformat(v) if type(v) is str and len(v)<=40 else None
    except ValueError:t=None
    need(t is not None and t.tzinfo is not None and t.utcoffset()==timezone.utc.utcoffset(None),'MANIFEST_FIELDS');return t

def read_leaf(path,limit):
    s=path.lstat();need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and not getattr(s,'st_file_attributes',0)&1024 and 0<s.st_size<=limit,'INPUT_FILE')
    with os.fdopen(os.open(path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0)|getattr(os,'O_BINARY',0)),'rb') as f:
        st=os.fstat(f.fileno());need(os.path.samestat(s,st) and st.st_nlink==1,'INPUT_FILE');data=f.read(limit+1);need(len(data)==st.st_size==s.st_size,'INPUT_FILE');return data

def pair_member(data,pin,r):
    need(H(data)==pin['archive_sha256'],'ARCHIVE_PIN')
    # The producer emits only a single-disk, two-entry stored ZIP, with no comment/ZIP64.
    # Bound central directory work before passing pinned bytes to the standard ZIP parser.
    need(len(data)>=22,'ARCHIVE_LAYOUT');sig,disk,start,n1,n2,size,off,comment=struct.unpack_from('<4s4H2IH',data,len(data)-22)
    need(sig==b'PK\x05\x06' and disk==start==comment==0 and n1==n2==2 and size<=1024 and off+size==len(data)-22,'ARCHIVE_LAYOUT')
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            items=z.infolist();need(len(items)==2 and [x.orig_filename for x in items]==['business.sqlite','source.json'] and items[0].header_offset==0,'ARCHIVE_LAYOUT')
            for i,bound in zip(items,(pre.LIMIT,MAX_META)):
                need(i.compress_type==zipfile.ZIP_STORED and i.compress_size==i.file_size and 0<i.file_size<=bound and not i.flag_bits and not i.extra and not i.comment and stat.S_IFMT(i.external_attr>>16) in (0,stat.S_IFREG),'ARCHIVE_LAYOUT')
            raw=z.read(items[1]);need(H(raw)==pin['manifest_sha256'],'MANIFEST_PIN');image=z.read(items[0]);need(H(image)==pin['image_sha256'],'IMAGE_PIN')
    except (zipfile.BadZipFile,RuntimeError,NotImplementedError):raise pre.Refused('ARCHIVE_LAYOUT') from None
    try:m=json.loads(raw.decode('utf-8'),object_pairs_hook=pre.unique)
    except (ValueError,UnicodeError):raise pre.Refused('MANIFEST_FIELDS') from None
    need(keys(m,'format capture_id binding reader_sha256 source selection cut_not_before cut_not_after rows image_sha256 image_bytes restore_allowed activation_allowed') and m['format']=='de-followup-snapshot/1' and m['restore_allowed'] is False and m['activation_allowed'] is False and m['selection']=='current committed followups in one SQLite read transaction','MANIFEST_FIELDS')
    s=m['source'];need(keys(s,'kind file device inode journal_mode') and s['journal_mode'] in ('wal','delete') and s['kind']=='employee-followups-v1' and s['file']=='business.sqlite','MANIFEST_FIELDS')
    need(type(s['device']) is int and type(s['inode']) is int and (s['device'],s['inode'])==(r['source_dev'],r['source_ino']) and (m['capture_id'],m['binding'],m['reader_sha256'])==(pin['capture_id'],r['binding'],pre.READER_SHA),'MANIFEST_SCOPE')
    need(m['image_sha256']==pin['image_sha256'] and type(m['image_bytes']) is int and m['image_bytes']==len(image),'IMAGE_PIN');need(type(m['rows']) is int and 0<=m['rows']<=pre.MAX_ROWS,'MANIFEST_FIELDS');lo,hi=utc(m['cut_not_before']),utc(m['cut_not_after']);need(lo<=hi,'MANIFEST_FIELDS');return image,m['rows'],lo,hi

def syncdir(p):
    if os.name=='posix':
        d=os.open(p,os.O_DIRECTORY|os.O_RDONLY)
        try:os.fsync(d)
        finally:os.close(d)

def publish(stage,final):
    # No plain POSIX rename: it can silently replace a pre-existing empty directory.
    try:
        if os.name=='nt':os.rename(stage,final);return
        need(sys.platform=='linux','PUBLICATION_UNSUPPORTED');fn=getattr(ctypes.CDLL(None,use_errno=True),'renameat2',None);need(fn is not None,'PUBLICATION_UNSUPPORTED');fn.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];fn.restype=ctypes.c_int
        if fn(-100,os.fsencode(stage),-100,os.fsencode(final),1)!=0:
            e=ctypes.get_errno();raise OSError(e,os.strerror(e))
    except FileExistsError:raise pre.Refused('HANDOFF_EXISTS') from None

def receive(r,incoming,parent,reader):
    registration(r);need(type(reader) is bytes and len(reader)<=65536 and H(reader)==pre.READER_SHA,'READER_PIN');incoming,parent=Path(incoming),Path(parent)
    need(all(p.is_absolute() and p.resolve(strict=True)==p and p.is_dir() for p in (incoming,parent)) and not (incoming.is_relative_to(parent) or parent.is_relative_to(incoming) or os.path.samestat(incoming.stat(),parent.stat())),'DIRECTORIES');final=parent/r['handoff_id'];need(not os.path.lexists(final),'HANDOFF_EXISTS')
    names=[r[k]['capture_id']+'.zip' for k in ROLES];need(set(os.listdir(incoming))==set(names),'INPUT_SET');parts=[pair_member(read_leaf(incoming/name,MAX_ZIP),r[k],r) for k,name in zip(ROLES,names)];a,b=parts;need(a[3]<=b[2],'CAPTURE_ORDER');pins=dict(format='de-followup-preflight/1',binding=r['binding'],reader_sha256=pre.READER_SHA,before_sha256=r['before']['image_sha256'],current_sha256=r['current']['image_sha256']);result=pre.compare(pins,a[0],b[0],reader);need((a[1],b[1])==(result['snapshot_rows'],result['current_rows']),'ROW_COUNT')
    receipt=dict(format='de-followup-handoff/1',handoff_id=r['handoff_id'],captures={k:dict(r[k]) for k in ROLES},pins=pins,preflight=result,restore_allowed=False,activation_allowed=False)
    stage=Path(tempfile.mkdtemp(prefix='.pending-',dir=parent))
    try:
        for name,body in zip(pre.NAMES,(a[0],b[0],reader)):
            with (stage/name).open('xb') as f:f.write(body);f.flush();os.fsync(f.fileno())
        syncdir(stage);publish(stage,final);syncdir(parent)
    finally:
        if stage.exists():shutil.rmtree(stage)
    return receipt

def main():
    need(sys.platform=='linux' and os.getuid()==os.geteuid()!=0 and len(sys.argv)==1,'PRIVATE_READER');os.umask(0o077);src=Path('/incoming');out=Path('/handoff-output');trust=Path('/intake-trust');reader=Path('/intake-reader/followup-work.mjs');need(all(os.statvfs(p).f_flag&os.ST_RDONLY for p in (src,trust,reader)),'READ_ONLY_REQUIRED');need(trust.resolve()==trust and trust.stat().st_uid==0 and trust.stat().st_mode&0o022==0,'TRUST_ROOT');f=trust/'registration.json';st=f.lstat();need(st.st_uid==0 and st.st_mode&0o022==0,'TRUST_ROOT');need(out.stat().st_uid==os.getuid() and out.stat().st_mode&0o777==0o700,'PRIVATE_OUTPUT');reg=json.loads(read_leaf(f,MAX_META).decode('utf-8'),object_pairs_hook=pre.unique);return receive(reg,src,out,read_leaf(reader,65536))
if __name__=='__main__':
    try:result=main();rc=0
    except pre.Refused as e:result=dict(error=e.code,restore_allowed=False,activation_allowed=False);rc=2
    except (ValueError,TypeError,RecursionError,UnicodeError,OSError,struct.error):result=dict(error='INTAKE_UNAVAILABLE',restore_allowed=False,activation_allowed=False);rc=2
    print(json.dumps(result,sort_keys=True));sys.exit(rc)
