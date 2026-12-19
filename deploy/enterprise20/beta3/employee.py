"""One paused seat only. Input archives are authenticated externally before this codec runs."""
from pathlib import Path
import os,sys,json,hashlib,sqlite3,tarfile,io,stat,fcntl


def require(ok):
    if not ok:raise ValueError('EMPLOYEE_SCOPE_OR_STATE')


def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1<<20),b''):h.update(b)
    return h.hexdigest()


def binding(folder):
    control=folder/'control.json';ledger=folder/'employee/requests.sqlite'
    for path in (control,ledger):require(path.resolve()==path and path.is_file() and path.stat().st_nlink==1)
    config=json.loads(control.read_bytes());b=config['boot']
    require(config['status']=='paused' and b['tenant']==os.environ['TENANT'] and b['employee']==os.environ['EMPLOYEE'])
    with sqlite3.connect(ledger.as_uri()+'?mode=ro&immutable=1',uri=True) as db:
        require(db.execute('PRAGMA quick_check').fetchall()==[('ok',)])
        dm=db.execute('select room,seq from direct_cursor').fetchall();require(len(dm)==1 and dm[0][0]==b['direct'])
        used=db.execute('select count(*) from claims').fetchone()[0]
    return dict(scope=[b[k] for k in ('tenant','employee','owner','computer','assignment','workspace','direct')],
        project=os.environ['PROJECT'],role=os.environ['ROLE'],image=os.environ['WORKER_IMAGE'],wrap=digest(Path('/wrap/de_slot_wrap')),
        control=digest(control),ledger=digest(ledger),direct=dm[0][1],group=config['cursor'],used=used)


def inventory(folder):
    result={}
    for p in [folder,*sorted(folder.rglob('*'))]:
        st=p.lstat();name=p.relative_to(folder).as_posix()
        require(stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode) and st.st_nlink==1)
        require('\\' not in name and name not in ('employee/requests.sqlite-wal','employee/requests.sqlite-journal'))
        result[name]=[st.st_uid,st.st_gid,stat.S_IMODE(st.st_mode)&0o777,digest(p) if p.is_file() else None]
    return result


def main():
    base=Path('/original');target=Path('/restored');action=sys.argv[1]
    with (base/'.lease').open('rb') as lease:
        getattr(fcntl,'flock')(lease,getattr(fcntl,'LOCK_EX')|getattr(fcntl,'LOCK_NB'))
        scope=binding(base);entries=inventory(base)
        meta=dict(schema=1,scope=scope,entries=entries)
        if action=='pack':
            with tarfile.open(fileobj=sys.stdout.buffer,mode='w|') as tar:
                blob=json.dumps(meta,sort_keys=True).encode();head=tarfile.TarInfo('meta.json');head.size=len(blob);tar.addfile(head,io.BytesIO(blob))
                for name in entries:
                    if name!='.':tar.add(base/name,arcname='data/'+name,recursive=False)
            return
        require(action=='restore' and not any(target.iterdir()))
        with tarfile.open(fileobj=sys.stdin.buffer,mode='r|') as tar:
            first=tar.next()
            if first is None:raise ValueError('NO_METADATA')
            require(first.name=='meta.json' and first.isfile() and first.size<64<<20)
            data=tar.extractfile(first)
            if data is None:raise ValueError('NO_METADATA')
            # Do not roll back a newer cursor, claim ledger, grant or workspace.
            require(json.load(data)==meta)
            for name,(_,_,_,sha) in entries.items():
                if name=='.':continue
                item=tar.next()
                if item is None:raise ValueError('NO_CONTENT')
                require(item.name=='data/'+name)
                p=target/name
                if sha is None:require(item.isdir());p.mkdir()
                else:
                    require(item.isfile());stream=tar.extractfile(item)
                    if stream is None:raise ValueError('NO_CONTENT')
                    with stream,p.open('xb') as out:
                        for block in iter(lambda:stream.read(1<<20),b''):out.write(block)
                    require(digest(p)==sha)
            require(tar.next() is None)
        for name,(uid,gid,mode,_) in reversed(list(entries.items())):
            p=target/name;getattr(os,'chown')(p,uid,gid);p.chmod(mode)
        require(inventory(target)==entries and binding(target)==scope and inventory(base)==entries)
        print('PASS source/target hashes and placement; entries',len(entries),'cursor',scope['direct'],'claims',scope['used'])

if __name__=='__main__':
    os.umask(0o077);main()
