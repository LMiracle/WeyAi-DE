from contextlib import closing,contextmanager
from hashlib import sha256
from pathlib import Path
import io,json,os,re,socket,sqlite3,stat,struct,subprocess as sp,tarfile,time
import scenario as rt
need=rt.need;H=lambda b:sha256(b).hexdigest();w=rt.w
EXE=rt.seats.EXE;NAME='weyai-de-group-console';PREFIX='usr/lib/weyai-de/tenant-service';ROOT=rt.ROOT

def tool(*args):
    result=sp.run([str(x) for x in args],stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.PIPE,env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C','SYSTEMD_OFFLINE':'1','DEBIAN_FRONTEND':'noninteractive'},timeout=30)
    if result.returncode:
        # Dedicated dpkg root, no tokens or employee material. Keep bounded diagnostic text.
        rt.emit('observation',dict(package_failure=dict(command=str(args[0]),stage=str(args[2]) if args[0]=='dpkg' else 'read',exit=result.returncode,diagnostic=result.stderr.decode(errors='replace')[-1200:])))
        raise ValueError('PACKAGE_COMMAND')
    return result.stdout

def install(base,package):
    archive=ROOT/package['archive'];meta=json.loads((ROOT/package['artifact']).read_bytes());need(w.file_sha(archive)==package['sha256']==meta['sha256'] and archive.stat().st_size==meta['size'],'ARCHIVE');need(tool('stat','-f','-c','%T',base).strip()==b'tmpfs','PRIVATE_ROOT');adb=base/'var/lib/dpkg'
    if not adb.exists():adb.mkdir(parents=True);(adb/'status').write_bytes(Path('/tmp/workspace-pilot-dependencies').read_bytes())
    with tarfile.open(fileobj=io.BytesIO(tool('dpkg-deb','--ctrl-tarfile',archive))) as t:need({x.name for x in t if not x.isdir()}=={'./control','./md5sums'},'PACKAGE_SCRIPTS')
    tool('dpkg','--root='+str(base),'--no-triggers','-i',archive);status=tool('dpkg-query','--admindir='+str(adb),'-W','-f=${Status}|${Version}|${Architecture}',NAME).decode();need(status=='install ok installed|'+package['version']+'|amd64' and not tool('dpkg','--root='+str(base),'--verify',NAME),'INSTALL_STATUS');svc=base/PREFIX
    pins={k.split('/')[-1]:h for k,h in meta['payload'].items() if k.startswith(PREFIX+'/')};need(pins and all(w.file_sha(svc/n)==h for n,h in pins.items()),'INSTALLED_PAYLOAD');return svc,dict(status=status,archive=package['sha256'],worker=pins['tenant_worker.py'],retention=pins['retained_turn.py'],reader=pins['prior_turn.py'])

def identity(p):
    st=p.stat();return [st.st_dev,st.st_ino]

def records(state):
    p=state/'progress.sqlite'
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('BEGIN');q=lambda s:db.execute(s).fetchall();rows=q('SELECT origin,reply,seq,digest,body,binding,profile FROM kept_turns');need(len(rows)==1,'ARCHIVE_COUNT');origin,reply,seq,digest,body,binding,profile=rows[0];need(digest==H(body) and q('SELECT id FROM claims')==[(origin,)] and q('SELECT id,seq FROM anchor')==[(reply,seq)] and q('SELECT origin,reply,state FROM retention_status')==[(origin,reply,'retained')],'ARCHIVE_JOIN');need(q('SELECT binding FROM scope')==[(binding,)],'SCOPE_JOIN');boot=q('SELECT state,digest FROM retention_boot') if q("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='retention_boot'") else [];return dict(state=identity(state),db=identity(p),origin=origin,reply=reply,seq=seq,archive=digest,binding=H(binding.encode()),profile=profile,claims=1,boot=boot)

def peer(state,svc):
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(4);conn.connect(str(state/'online.sock'));pid,uid,_=struct.unpack('3i',conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12));data=json.loads(conn.makefile('rb').readline(4097))
    path=Path('/proc')/str(pid);work=path/'root/svc/tenant_worker.py';need(uid==w.UID and work.samefile(svc/'tenant_worker.py') and (path/'root/state').samefile(state) and (path/'cwd').samefile(state) and (path/'cmdline').read_bytes()==b'/usr/bin/python3\0-IB\0/svc/tenant_worker.py\0','WORKER_SOURCE');return dict(pid=pid,start=(path/'stat').read_text().rpartition(') ')[2].split()[19],uid=uid,worker=w.file_sha(work),state=identity(path/'root/state'),db=identity(path/'root/state/progress.sqlite'),online=data)

@contextmanager
def worker(state,active,svc,slot,boot,label):
    cmd=w.kernel_root()+['--setenv','HOME','/state','--bind',str(state),'/state','--chdir','/state','--ro-bind',str(slot),'/profile-slot','--ro-bind',str(svc),'/svc',*[v for p in ('/opt','/opt/weyai-de','/opt/weyai-de/running') for v in ('--perms','0755','--dir',p)],'--ro-bind',str(active),'/opt/weyai-de/running/active','--',*w.DROP,'/usr/bin/python3','-IB','/svc/tenant_worker.py'];p=sp.Popen(cmd,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,bufsize=0,env=w.ENV,umask=0o077);seen=None
    try:
        p.stdin.write(rt.encode(boot)+b'\n');p.stdin.close();events=rt.Events(p);ready=events.read(35);want=dict(event='ready',tenant=boot['target']['tenant'],workspace=boot['target']['workspace'],employee=boot['target']['employee'],computer=boot['computer'],room=boot['room'],revision=boot['revision'],digest=boot['digest'],heartbeat=True);need(ready==want,'READY');seen=peer(state,svc);need(seen['online']=={k:v for k,v in want.items() if k!='event'},'ONLINE_SOURCE');rt.emit('observation',{label+'_live':seen});yield events
    finally:
        if p.poll() is None:p.terminate()
        try:p.wait(8)
        except sp.TimeoutExpired:p.kill();p.wait(5)
        p.stdout.close();p.stdin.close()
        if seen:
            proc=Path('/proc')/str(seen['pid']);deadline=time.monotonic()+4
            while proc.exists() and time.monotonic()<deadline:
                try:
                    f=(proc/'stat').read_text().rpartition(') ')[2].split()
                    if f[19]!=seen['start'] or f[0]=='Z':break
                except FileNotFoundError:break
                time.sleep(.05)
            try:
                f=(proc/'stat').read_text().rpartition(') ')[2].split();gone=f[19]!=seen['start'] or f[0]=='Z'
            except FileNotFoundError:gone=True
            need(gone,'OLD_WORKER_STILL_RUNNING');rt.emit('observation',{label+'_stop':dict(exited=True,at=time.monotonic_ns(),wrapper_exit=p.returncode)})
