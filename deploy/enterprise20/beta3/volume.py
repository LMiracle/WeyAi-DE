"""Cold snapshot codec. Runs in the pinned, network-disabled DE server image."""
import hashlib,io,json,os,re,stat,sys,tarfile,shutil
from pathlib import Path,PurePosixPath

ROLES=('server','im','worker1','worker2','wrap')
base=Path('/stack')

def check(ok):
    if not ok:raise ValueError('invalid volume set')

def checksum(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(1<<20),b''):h.update(chunk)
    return h.hexdigest()

def pack():
    index={}
    with tarfile.open(fileobj=sys.stdout.buffer,mode='w|') as tar:
        for role in ROLES:
            folder=base/role
            check(folder.is_dir() and any(folder.iterdir()))
            for p in [folder,*sorted(folder.rglob('*'))]:
                name=p.relative_to(base).as_posix();s=p.lstat()
                check(stat.S_ISDIR(s.st_mode) or stat.S_ISREG(s.st_mode) and s.st_nlink==1)
                check(name!='im/pg/postmaster.pid' and '\\' not in name)
                if name=='wrap/de_slot_wrap':check(s.st_size==32)
                info=tar.gettarinfo(str(p),arcname=name);info.uname=info.gname=''
                index[name]=[info.uid,info.gid,info.mode&0o777,checksum(p) if info.isfile() else None]
                if info.isfile():
                    with p.open('rb') as f:tar.addfile(info,f)
                else:tar.addfile(info)
        check('wrap/de_slot_wrap' in index and 'server/org.sqlite' in index)
        meta=json.dumps(dict(schema=1,release=os.environ['RELEASE'],source=os.environ['SOURCE'],entries=index),sort_keys=True).encode()
        info=tarfile.TarInfo('complete.json');info.size=len(meta);tar.addfile(info,io.BytesIO(meta))

def stream(tar,item):
    f=tar.extractfile(item)
    if f is None:raise ValueError('missing file data')
    return f

def restore(write):
    index:dict[str,list]={};complete=False
    if write:
        for role in ROLES:check(not any((base/role).iterdir()))
    with tarfile.open(fileobj=sys.stdin.buffer,mode='r|') as tar:
        for item in tar:
            check(not complete)
            if item.name=='complete.json':
                check(item.isfile() and item.size<=64*1024*1024)
                meta=json.load(stream(tar,item))
                check(meta['schema']==1 and meta['release']==os.environ['RELEASE'] and meta['entries']==index)
                prefix={'4c71dadc7565f08f4c4adb0845efc3fc92b4ccd8d158db812c7ffd56595be06c':'derc2','0e4d47864053effb90e2916c0bf0f44ebdcab3cc401dbff0b60e815f40c399ff':'derc3'}.get(meta['release'],'debeta2')
                check(meta['source']!=os.environ['TARGET'] and re.fullmatch(prefix+'[a-z0-9]{2,24}',meta['source']))
                check(all(r in index for r in ROLES) and 'wrap/de_slot_wrap' in index and 'server/org.sqlite' in index)
                complete=True;continue
            name=item.name;parts=PurePosixPath(name).parts
            check(parts and parts[0] in ROLES and '..' not in parts and '/'.join(parts)==name and '\\' not in name)
            check(name not in index and (item.isfile() or item.isdir()) and 0<=item.uid<2**31 and 0<=item.gid<2**31)
            check((len(parts)>1 and '/'.join(parts[:-1]) in index) or (len(parts)==1 and item.isdir()))
            target=base/name;value=None
            if item.isdir():
                if write and len(parts)>1:target.mkdir()
            else:
                if name=='wrap/de_slot_wrap':check(item.size==32)
                h=hashlib.sha256()
                with stream(tar,item) as src, (target.open('xb') if write else open(os.devnull,'wb')) as out:
                    for chunk in iter(lambda:src.read(1<<20),b''):h.update(chunk);out.write(chunk)
                value=h.hexdigest()
                if write:check(checksum(target)==value)
            index[name]=[item.uid,item.gid,item.mode&0o777,value]
    check(complete)
    if write:
        for name,(uid,gid,mode,_) in reversed(list(index.items())):
            path=base/name;getattr(os,"chown")(path,uid,gid);path.chmod(mode)
    print('verified entries:',len(index),file=sys.stderr)

if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1]=='pack':pack()
    elif sys.argv[1] in ('check','restore'):restore(sys.argv[1]=='restore')
    else:raise ValueError('invalid operation')
