"""Isolated pilot supervisor. The caller owns an exclusive seat root and quiesces incoming work.
No public command, host PID, system service, or credentials are selected by management requests.
"""
from contextlib import closing
from hashlib import file_digest,sha256
from pathlib import Path
import json,os,select,socket,sqlite3,stat,struct,subprocess,time,threading
from ledger import need,key,canon
from dedicated_upgrade import PINS,SERVICE,ident,admin

class OwnedPilotWorker:
    def __init__(self,home,state,slot,active,boot,uid,gid,process,anchor,seat_binding):
        self.home=Path(home);self.pkg=self.home/'packages';self.svc=(self.pkg/SERVICE).parent;self.state=Path(state);self.slot=Path(slot);self.active=Path(active);self.boot=dict(boot);self.uid=uid;self.gid=gid;self.p=process;self.anchor=dict(anchor);self.binding=seat_binding
        need(type(uid) is int and uid>=1000 and type(gid) is int and gid>0 and isinstance(process,subprocess.Popen) and process.poll() is None,'UPGRADE_OWNER');admin(self.home,True);admin(self.pkg,True);admin(self.active,True);self.paths=[self.state,self.state/'progress.sqlite',self.pkg,self.slot,self.active];self.inodes=[ident(p) for p in self.paths];self._paths()
        self.snapshot_id=key(self.inodes);need(self.boot['target']['instance'] and all(type(anchor.get(k)) is str for k in ('origin','reply','archive')),'UPGRADE_OWNER')
    def _paths(self):
        for p,i in zip(self.paths,self.inodes):need(p.is_relative_to(self.home) and p.resolve(strict=True)==p and ident(p)==i,'UPGRADE_OWNER')
        for p in (self.state,self.slot,self.state/'progress.sqlite'):
            st=p.lstat();need(st.st_uid==self.uid and not st.st_mode&0o077 and (stat.S_ISDIR(st.st_mode) or (stat.S_ISREG(st.st_mode) and st.st_nlink==1)),'UPGRADE_OWNER')
    def exclusive_package_root(self):
        # Dedicated sandbox, never the host package database. The parent provisions this root for one seat only.
        self._paths();return self.pkg
    def retain(self):
        b=self.boot;dbfile=self.state/'progress.sqlite';a=self.anchor
        with closing(sqlite3.connect(dbfile.as_uri()+'?mode=ro',uri=True)) as c:
            c.execute('PRAGMA trusted_schema=OFF');c.execute('PRAGMA query_only=ON');c.execute('BEGIN');row=c.execute("SELECT r.digest,r.body,r.binding,r.seq FROM kept_turns r JOIN scope s ON s.binding=r.binding AND s.k=1 JOIN claims q ON q.id=r.origin JOIN retention_status z ON z.k=1 AND z.origin=r.origin AND z.reply=r.reply AND z.state='retained' JOIN anchor n ON n.k=1 AND n.id=r.reply AND n.seq=r.seq WHERE r.origin=? AND r.reply=? AND r.profile=? AND length(r.body) BETWEEN 1 AND 1048576",(a['origin'],a['reply'],b['digest'])).fetchone();need(row and row[0]==a['archive']==sha256(row[1]).hexdigest(),'UPGRADE_ANCHOR');t,computer,room,owner=json.loads(row[2]);need(t==b['target'] and computer==b['computer'] and room==b['room'],'UPGRADE_ANCHOR');pin=key([a,row[2],row[3]]);ok=c.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='retention_boot'").fetchone() and c.execute('SELECT state,digest FROM retention_boot WHERE k=1').fetchall()==[('readable',a['archive'])];return pin,bool(ok)
    def peer(self):
        uid=self.uid;addr=self.state/'online.sock';s=addr.lstat();need(stat.S_ISSOCK(s.st_mode) and s.st_uid==uid and stat.S_IMODE(s.st_mode)==0o600,'UPGRADE_PEER')
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(4);sock.connect(str(addr));pid,peer,_=struct.unpack('3i',sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12));
            with sock.makefile('rb') as f:raw=f.readline(4097);need(len(raw)<=4096 and raw.endswith(b'\n') and not f.read(1),'UPGRADE_PEER')
        path=Path('/proc')/str(pid);b=self.boot;t=b['target'];want=dict(tenant=t['tenant'],workspace=t['workspace'],employee=t['employee'],computer=b['computer'],room=b['room'],digest=b['digest'],revision=b['revision'],heartbeat=True);need(canon(json.loads(raw))==canon(want) and peer==uid and (path/'root/state').samefile(self.state) and (path/'root/profile-slot').samefile(self.slot) and (path/'root/svc/tenant_worker.py').samefile(self.svc/'tenant_worker.py'),'UPGRADE_PEER');need(self.p is not None and self.p.poll() is None,'UPGRADE_OWNER');parent=pid
        for _ in range(12):
            if parent==self.p.pid:break
            need(parent>1,'UPGRADE_OWNER');parent=int((Path('/proc')/str(parent)/'stat').read_text().rpartition(') ')[2].split()[1])
        need(parent==self.p.pid,'UPGRADE_OWNER');start=(path/'stat').read_text().rpartition(') ')[2].split()[19]
        with (path/'root/svc/tenant_worker.py').open('rb') as f:worker=file_digest(f,'sha256').hexdigest()
        return str(pid)+':'+start,worker
    def observe(self):
        self._paths();b=self.boot;t=b['target'];anchor,readable=self.retain();proc,worker=self.peer() if self.p is not None else (None,None);return dict(target={k:t[k] for k in ('tenant','employee','instance','host')}|dict(im=b['room']),binding=self.binding,workspace=t['workspace'],computer=b['computer'],profile=b['digest'],storage=self.snapshot_id,anchor=anchor,process=proc,worker=worker,online=proc is not None,readable=readable)
    def stop_owned(self,expected):
        proc,worker=self.peer();need(proc==expected and worker==PINS['old']['worker'],'UPGRADE_OWNER');pid,start=proc.split(':');fd=os.pidfd_open(int(pid));
        try:
            need(self.peer()[0]==expected,'UPGRADE_OWNER');poll=select.poll();poll.register(fd,select.POLLIN);self.p.terminate();self.p.wait(timeout=12);need(bool(poll.poll(5000)),'UPGRADE_STOP');self.p=None
        finally:os.close(fd)
    def start_owned(self):
        # Linux PDeathSig is tied to the *launching thread*. Never make a worker
        # the child of the ephemeral HTTP request thread. A supervisor owns its lifetime.
        need(not hasattr(self,'launcher'),'UPGRADE_OWNER');self.shutdown=threading.Event();ready=threading.Event();errors=[]
        def supervise():
            try:self._start()
            except Exception:errors.append(True)
            finally:ready.set()
            self.shutdown.wait()
        self.launcher=threading.Thread(target=supervise,name='employee-upgrade-owner',daemon=True);self.launcher.start();need(ready.wait(30) and not errors,'UPGRADE_START_UNCONFIRMED')
    def shutdown_owned_candidate(self):
        if not hasattr(self,'launcher'):return
        self.shutdown.set();self.launcher.join(35)
        if self.p is not None:self.p.wait(timeout=12)
    def _start(self):
        self._paths();need(self.p is None and {n for _,n in socket.if_nameindex()}=={'lo'} and not Path('/mnt/c').exists(),'UPGRADE_OWNER');admin(self.svc,True);dirs=[]
        try:
            for p in (self.state,self.slot):dirs.append(os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW))
            need(all(os.path.samestat(os.fstat(fd),p.lstat()) for fd,p in zip(dirs,(self.state,self.slot))),'UPGRADE_OWNER');cmd=['/usr/bin/bwrap','--die-with-parent','--unshare-pid','--unshare-ipc','--new-session','--ro-bind','/usr','/usr',*[v for n in ('bin','sbin','lib','lib64') for v in ('--symlink','usr/'+n,'/'+n)],'--proc','/proc','--dev','/dev','--tmpfs','/tmp','--clearenv','--setenv','PATH','/usr/bin:/bin','--setenv','LANG','C.UTF-8','--setenv','HOME','/state','--bind-fd',str(dirs[0]),'/state','--ro-bind-fd',str(dirs[1]),'/profile-slot','--ro-bind',str(self.svc),'/svc',*[v for p in ('/opt','/opt/weyai-de','/opt/weyai-de/running') for v in ('--perms','0755','--dir',p)],'--ro-bind',str(self.active),'/opt/weyai-de/running/active','--chdir','/state','--','/usr/bin/setpriv','--reuid='+str(self.uid),'--regid='+str(self.gid),'--clear-groups','--bounding-set=-all','--inh-caps=-all','--ambient-caps=-all','--no-new-privs','--','/usr/bin/python3','-IB','/svc/tenant_worker.py'];self.p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,pass_fds=dirs,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'},umask=0o077);self.p.stdin.write(canon(self.boot).encode()+b'\n');self.p.stdin.close()
        finally:
            for fd in dirs:os.close(fd)
        end=time.monotonic()+22
        while self.p.poll() is None and time.monotonic()<end:
            try:self.peer();return
            except (ValueError,FileNotFoundError,ConnectionRefusedError,TimeoutError):time.sleep(.1)
        raise ValueError('UPGRADE_START_UNCONFIRMED')
