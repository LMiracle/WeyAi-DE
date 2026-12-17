"""Single-use cold handoff. Only a quiesced seat can publish its private home."""
import hashlib,json,os,shutil,stat
from pathlib import Path

STATE=Path('/run/resident')
SLOT=STATE/'employee'

def check(ok):
    if not ok:raise ValueError('RESIDENT_SNAPSHOT_DRIFT')

def manifest(root,uid):
    rows=[]
    for path in sorted(root.rglob('*')):
        s=path.lstat()
        check(s.st_uid==uid and not s.st_mode&0o022)
        if stat.S_ISSOCK(s.st_mode) and path.name=='online.sock':continue
        digest=None
        if not stat.S_ISDIR(s.st_mode):
            check(stat.S_ISREG(s.st_mode) and s.st_nlink==1)
            digest=hashlib.sha256(path.read_bytes()).hexdigest()
        rows.append([str(path.relative_to(root)),s.st_mode,digest])
    check(rows)
    return rows

def copy(src,dst,seat):
    rows=manifest(src,seat.uid)
    for name,mode,_ in rows:
        leaf=dst/name
        if stat.S_ISDIR(mode):leaf.mkdir(mode=0o700)
        else:
            with (src/name).open('rb') as inp,leaf.open('xb') as out:
                shutil.copyfileobj(inp,out)
                out.flush();os.fsync(out.fileno())
        os.chown(leaf,seat.uid,seat.home.stat().st_gid)
        leaf.chmod(stat.S_IMODE(mode))
    check(manifest(dst,seat.uid)==rows)
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()

def save(seat,ops):
    check(ops.state=='paused' and ops.paused and ops.f.worker_gone(ops.worker))
    status=ops.status()
    stage=STATE/'saving'
    stage.mkdir(mode=0o700)
    home=stage/'home';home.mkdir(mode=0o700)
    meta=dict(approval=seat.approval,device=seat.computer,room=seat.room,anchor=status['anchor'],sha=copy(seat.home,home,seat))
    data=json.dumps(meta,sort_keys=True).encode()
    with (stage/'binding').open('xb') as f:
        f.write(data);f.flush();os.fsync(f.fileno())
    check(not SLOT.exists());stage.rename(SLOT)
    return hashlib.sha256(data).hexdigest()

def restore(seat,device,room):
    # Consume first: a crash is a reconciliation case, never an automatic replay.
    stage=STATE/'restoring'
    check(not stage.exists() and SLOT.resolve(strict=True)==SLOT)
    SLOT.rename(stage)
    raw=(stage/'binding').read_bytes();meta=json.loads(raw)
    check(meta['device']==device and meta['room']==room)
    check(copy(stage/'home',seat.home,seat)==meta['sha'])
    seat.approval=meta['approval']
    seat.restored_anchor=meta['anchor']
    receipt=hashlib.sha256(raw).hexdigest()
    shutil.rmtree(stage)
    a=seat.approval
    return (a['target'],a['revision'],a['authorized']),receipt
