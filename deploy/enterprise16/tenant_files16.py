"""Cold employee files or native DSH sessions. Pause tenant first. Keep the printed digest separately."""
import argparse,base64,hashlib,json,os,re,sqlite3,subprocess,sys,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent

def require(condition,reason):
    if not condition:raise ValueError(reason)

def scan(tenant):
    db=Path('/stack/server/fleet.sqlite')
    require(db.is_file() and not db.is_symlink() and not any(db.parent.glob('fleet.sqlite-*')),'UNCLEAN_DB')
    with sqlite3.connect(db.as_uri()+'?mode=ro&immutable=1',uri=True) as conn:
        rows=conn.execute("SELECT url,id,status FROM slots WHERE tenant=? AND status!='retired' ORDER BY id",(tenant,)).fetchall()
    require(rows and all(s=='paused' for _,_,s in rows),'PAUSE_REQUIRED')
    result={}
    for url,key,_ in rows:
        require(url in ('http://worker1:8080','http://worker2:8080'),'UNKNOWN_SLOT')
        role=url.split('/')[2].split(':')[0];base=Path('/stack')/role
        control=base/'control.json';require(control.resolve(strict=True)==control,'CONTROL_LINK')
        meta=json.loads(control.read_bytes());boot=meta['boot'];folder=base/'employee/files'
        require(meta['status']=='paused' and boot['tenant']==tenant and boot['employee']==key and folder.resolve(strict=True)==folder and folder.is_dir(),'DEVICE_MISMATCH')
        require(not any(folder.parent.glob('.restore16-*')),'RECOVERY_PENDING')
        result[key]=role
    return result

def safe(name):
    require(name and all(x not in ('','.','..') for x in name.split('/')) and not any(c in name for c in ('\\',':','\0')),'INVALID_PATH')

def session_scope(bindings):
    result={}
    for key,role in bindings.items():
        root=Path('/stack')/role;state=root/'employee/dsh-state'
        require(state.is_dir() and state.resolve(strict=True)==state,'NO_DSH_STATE')
        boot=json.loads((root/'control.json').read_bytes())['boot']
        epoch=state/'bash-epoch'
        require(not epoch.is_symlink() and not (state/'bash-epoch.tmp').exists(),'INTERRUPTED_STATE')
        # Never reattach an interrupted command or a different security context.
        identity=[boot,epoch.read_text() if epoch.exists() else None]
        result[key]=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
    return result

def snapshot(bindings,tree):
    def entries(folder):
        for item in sorted(folder.iterdir()):
            yield item
            if not item.is_symlink() and item.is_dir():yield from entries(item)
    data={};total=0
    for key,role in bindings.items():
        base=Path('/stack')/role/'employee'/tree;files={};data[key]=files
        for p in entries(base):
            name=p.relative_to(base).as_posix();safe(name)
            require(not p.is_symlink() and (p.is_dir() or p.is_file() and p.stat().st_nlink==1),'UNSAFE_ENTRY')
            total+=p.stat().st_size;require(total<=64*1024*1024 and len(files)<10000,'LIMIT')
            files[name]=None if p.is_dir() else base64.b64encode(p.read_bytes()).decode()
    return data

def inside(action,tenant,expected,bindings,sessions):
    if not hasattr(os,'chown'):raise RuntimeError('LINUX_REQUIRED')
    os.umask(0o077);require(scan(tenant)==bindings,'BINDING_CHANGED')
    scope=dict(version='v1.6-files-1',tenant=tenant,bindings=bindings)
    tree='dsh-state' if sessions else 'files'
    if sessions:scope.update(version='v1.6-sessions-1',identity=session_scope(bindings))
    old=snapshot(bindings,tree);archive=Path('/archive/files.json')
    if action=='restore':
        require(archive.is_file() and not archive.is_symlink() and archive.stat().st_size<=128*1024*1024,'BAD_DIGEST')
        raw=archive.read_bytes();require(hashlib.sha256(raw).hexdigest()==expected,'BAD_DIGEST')
        doc=json.loads(raw);target=doc.pop('files');require(doc==scope and set(target)==set(bindings),'BACKUP_SCOPE')
    raw=json.dumps(dict(scope,files=old),sort_keys=True,separators=(',',':')).encode()
    require(len(raw)<=128*1024*1024,'LIMIT')
    with Path('/out/files.json').open('xb') as f:
        f.write(raw);f.flush();os.fsync(f.fileno())
    if action=='restore':
        staged=[];moved=[]
        try:
            for key,role in bindings.items():
                dest=Path('/stack')/role/'employee'/tree;stage=Path(tempfile.mkdtemp(dir=dest.parent,prefix='.restore16-'));staged.append((dest,stage))
                fresh=stage/'new';fresh.mkdir()
                for name,value in sorted(target[key].items()):
                    safe(name);p=fresh/name
                    if value is None:p.mkdir()
                    else:
                        with p.open('xb') as f:f.write(base64.b64decode(value,validate=True))
                    os.chown(p,10001,10001)
                os.chown(fresh,10001,10001)
            for dest,stage in staged:
                dest.rename(stage/'old');moved.append((dest,stage));(stage/'new').rename(dest)
            require(snapshot(bindings,tree)==target,'VERIFY_FAILED')
        except Exception:
            for dest,stage in reversed(moved):
                if dest.exists():dest.rename(stage/'failed')
                (stage/'old').rename(dest)
            raise
        import shutil
        for _,stage in staged:shutil.rmtree(stage)
    print(hashlib.sha256(raw).hexdigest())

def directory_snapshot(db,tenant):
    require(db.execute('SELECT 1 FROM tenants WHERE org=?',(tenant,)).fetchone(),'UNKNOWN_TENANT')
    departments=[list(row) for row in db.execute('SELECT id,name,parent FROM org16_departments WHERE org=? ORDER BY id',(tenant,))]
    members=[list(row) for row in db.execute("SELECT id,name,department FROM org16_people WHERE org=? AND role='member' ORDER BY id",(tenant,))]
    return dict(version='v1.6-directory-1',tenant=tenant,departments=departments,members=members)

def directory_inside(action,tenant,pin):
    from contextlib import closing
    os.umask(0o077)
    dbfile=Path('/stack/server/org.sqlite')
    require(dbfile.is_file() and not dbfile.is_symlink() and not any(dbfile.parent.glob('org.sqlite-*')),'UNCLEAN_DB')
    restore=action=='restore'
    uri=dbfile.as_uri()+('?mode=rw' if restore else '?mode=ro&immutable=1')
    with closing(sqlite3.connect(uri,uri=True)) as db,db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE' if restore else 'BEGIN')
        current=directory_snapshot(db,tenant)
        raw=json.dumps(current,sort_keys=True,separators=(',',':')).encode()
        require(len(raw)<=128*1024*1024,'LIMIT')
        if restore:
            src=Path('/archive/files.json');require(not src.is_symlink() and src.stat().st_size<=128*1024*1024,'INVALID_ARCHIVE')
            incoming=src.read_bytes();require(hashlib.sha256(incoming).hexdigest()==pin,'BAD_DIGEST')
            doc=json.loads(incoming)
            require(set(doc)==set(current) and doc['tenant']==tenant and doc['version']==current['version'],'BACKUP_SCOPE')
            # No identity recreation, permission writes, or deletion of post-backup rows.
            for kind in ('departments','members'):
                keys=[row[0] for row in doc[kind]]
                require(len(keys)==len(set(keys)) and set(keys)<={row[0] for row in current[kind]},'DIRECTORY_DRIFT')
            parents={k:p for k,_,p in doc['departments']}
            done=set()
            for k in parents:
                seen=set()
                while k is not None and k not in done:
                    require(k in parents and k not in seen,'INVALID_PARENT');seen.add(k);k=parents[k]
                done.update(seen)
            for k,name,dept in doc['members']:require(dept in parents,'INVALID_DEPARTMENT')
        with Path('/out/files.json').open('xb') as f:
            f.write(raw);f.flush();os.fsync(f.fileno())
        if restore:
            db.executemany('UPDATE org16_departments SET name=?,parent=? WHERE org=? AND id=?',
                           [(name,parent,tenant,k) for k,name,parent in doc['departments']])
            db.executemany("UPDATE org16_people SET name=?,department=? WHERE org=? AND id=? AND role='member'",
                           [(name,dept,tenant,k) for k,name,dept in doc['members']])
            db.execute('DELETE FROM im16_ack WHERE org=?',(tenant,))
            actual=directory_snapshot(db,tenant)
            for kind in ('departments','members'):
                merged={row[0]:row for row in current[kind]+doc[kind]}
                require(list(merged.values())==actual[kind],'VERIFY_FAILED')
    print(hashlib.sha256(raw).hexdigest())

def transfer(action,project,tenant,backup,pin='',sessions=False,directory=False):
    require(not (sessions and directory),'AMBIGUOUS_SCOPE')
    kind='directory' if directory else 'sessions' if sessions else 'files'
    def docker(*args):
        return subprocess.check_output(['docker',*args],text=True,timeout=180,stderr=subprocess.PIPE).strip()
    require(docker('context','show')=='desktop-linux' and not os.getenv('DOCKER_HOST'),'LOCAL_ONLY')
    require(re.fullmatch('[a-z0-9][a-z0-9_-]{2,60}',project) and re.fullmatch('[a-f0-9]{32}',tenant) and re.fullmatch('de16files-[a-f0-9]{20}(-undo)*',backup),'INVALID_SCOPE')
    require(action=='pack' or action=='restore' and re.fullmatch('[0-9a-f]{64}',pin),'INVALID_ACTION')
    def labels(v):return json.loads(docker('volume','inspect',v))[0]['Labels'] or {}
    def idle(v):require(not docker('ps','-q','--filter','volume='+v),'ACTIVE_VOLUME')
    def mount(role,write=False):
        v=project+'_'+role;meta=labels(v);idle(v)
        require(meta.get('com.docker.compose.project')==project and meta.get('com.docker.compose.volume')==role,'VOLUME_SCOPE')
        return ['-v',v+':/stack/'+role+('' if write else ':ro')]
    server=mount('server',directory and action=='restore');out=backup
    if directory:mount('im')
    if action=='restore':
        meta=labels(backup);idle(backup);require(meta.get('de16.source')==project and meta.get('de16.tenant')==tenant and meta.get('de16.kind','files')==kind,'BACKUP_SCOPE');out+='-undo'
    cid=docker('ps','-aq','--filter','label=com.docker.compose.project='+project,'--filter','label=com.docker.compose.service=server')
    require(re.fullmatch('[a-f0-9]{12,64}',cid),'CREATE_STACK_FIRST');image=docker('inspect','-f','{{.Image}}',cid)
    def run(code,*mounts):
        try:return docker('run','--rm','--pull=never','--network','none','--user','0:0','--entrypoint','python3','-v',str(HERE)+':/tools:ro',*server,*mounts,image,'-IB','-c',"import sys,json;sys.path.insert(0,'/tools');import tenant_files16 as t;"+code)
        except subprocess.CalledProcessError as e:raise ValueError(e.stderr.strip().splitlines()[-1].removeprefix('ValueError: ')) from None
    mounts=mount('worker1')+mount('worker2')
    bindings={} if directory else json.loads(run(f'print(json.dumps(t.scan({tenant!r})))',*mounts))
    mounts=[]
    for role in bindings.values():mounts.extend(mount(role,action=='restore'))
    if action=='restore':
        mounts.extend(['-v',backup+':/archive:ro'])
        run(f"p=t.Path('/archive/files.json');t.require(not p.is_symlink() and p.is_file() and p.stat().st_size<=128*1024*1024 and t.hashlib.sha256(p.read_bytes()).hexdigest()=={pin!r},'BAD_DIGEST')",*mounts)
    require(not docker('volume','ls','-q','--filter','name=^'+out+'$'),'BACKUP_EXISTS')
    docker('volume','create','--label','de16.source='+project,'--label','de16.tenant='+tenant,'--label','de16.kind='+kind,out)
    if directory:return run(f't.directory_inside({action!r},{tenant!r},{pin!r})',*mounts,'-v',out+':/out')
    return run(f't.inside({action!r},{tenant!r},{pin!r},{bindings!r},{sessions!r})',*mounts,'-v',out+':/out')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('action','project','tenant','backup'):parser.add_argument(arg)
    parser.add_argument('--directory',action='store_true',help='Department tree and member placement only, never credentials or enablement')
    parser.add_argument('--sessions',action='store_true',help='DSH session state instead of workspace files')
    parser.add_argument('--pin',default='');print(transfer(**vars(parser.parse_args())))
