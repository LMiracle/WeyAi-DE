"""One root-provisioned lifecycle broker for a private Linux IM seat.
Only fixed actions signed for the exact seat are accepted. No command, endpoint,
credential or filename is accepted from the caller.
"""
import fcntl,hashlib,json,os,pwd,re,signal,socket,stat,struct,subprocess,sys,tempfile,threading,time
from contextlib import contextmanager
from pathlib import Path
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

ACTIVATE='de-activate/1'
RETIRE='de-retire/1'
STATUS='de-retire-status/1'
IM_CHECKS=('device_revoked','employee_departed','history_preserved')
LOCAL_CHECKS=('workspace_removed','install_removed')
CHECKS=('agent_stopped',*IM_CHECKS,*LOCAL_CHECKS)

def canon(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def need(v,c):
    if not v:raise ValueError(c)
def ident(v):return type(v) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',v)
def hexval(v,digits):return type(v) is str and re.fullmatch('[a-f0-9]{%d}'%digits,v)
def seat_key(tenant,employee):return hashlib.sha256(canon([tenant,employee])).hexdigest()
def valid_binding(b):
    return (type(b) is dict and set(b)=={'target','revision','digest','computer','room'}
            and type(b['target']) is dict and set(b['target'])=={'tenant','workspace','employee','host','instance'}
            and all(ident(x) for x in b['target'].values()) and type(b['revision']) is int
            and 0<b['revision']<2**53 and hexval(b['digest'],64) and ident(b['computer']) and ident(b['room']))

def private_fd(path,mode,limit):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        s=os.fstat(fd)
        need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==mode
             and 0<s.st_size<=limit,'REGISTRATION')
        return fd
    except BaseException:
        os.close(fd)
        raise

def private_leaf(path,mode,limit):
    with os.fdopen(private_fd(path,mode,limit),'rb') as f:data=f.read(limit+1)
    need(0<len(data)<=limit,'REGISTRATION')
    return data

def syncdir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)

def admin_directory(path):
    need(path.is_absolute() and path==path.resolve(strict=True),'BROKER_DIRECTORY')
    for p in (path,*path.parents):
        s=p.lstat()
        # A sticky root-owned fixture ancestor (/tmp) cannot replace a root-owned child.
        need(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and
             (not s.st_mode&0o022 or (p!=path and s.st_mode&stat.S_ISVTX)),'BROKER_DIRECTORY')

def present(path):
    try:path.lstat()
    except FileNotFoundError:return False
    return True

def unique_object(items):
    result=dict(items)
    need(len(result)==len(items),'ACTIVATION_FORMAT')
    return result

class Broker:
    """retire(binding, checkpoint) is trusted code, called only after proved stop.

    Use tenant_retire.make_retirement(...) to exercise the production cleanup via
    a synthetic IM callback. In production, state_directory must be persistent.
    """
    def __init__(self,directory,binding,uid,launch,*,public,retire=None,state_directory=None,
                 launch_namespace=False,disable_registration=None,worker_argv=None):
        need(valid_binding(binding) and type(uid) is int and uid>0 and hexval(public,64),'ACTIVATION_BINDING')
        self.directory=Path(directory)
        self.state_directory=Path(state_directory) if state_directory is not None else self.directory
        self.binding=json.loads(canon(binding));self.uid=uid;self.launch=launch
        self.public_hex=public;self.public=Ed25519PublicKey.from_public_bytes(bytes.fromhex(public))
        self.retire=retire;self.launch_namespace=launch_namespace;self.disable_registration=disable_registration
        self.worker_argv=tuple(worker_argv) if worker_argv is not None else None
        self.proc=self.worker=None;self.guard=threading.Lock()
        t=binding['target'];self.key=seat_key(t['tenant'],t['employee']);self.path=self.directory/(self.key+'.sock')
        self.fence=self.state_directory/(self.key+'.retired');self.proof=self.state_directory/(self.key+'.retire-proof')
        self.receiver_fence=self.directory/(self.key+'-retired')

    def _publish_receiver_fence(self):
        # A credential-free, presence-only gate for the non-root receiver. The
        # durable receipt/fence remains separate and private.
        if not present(self.receiver_fence):
            fd=os.open(self.receiver_fence,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644)
            try:os.fchmod(fd,0o644);os.fsync(fd)
            finally:os.close(fd)
            syncdir(self.directory)

    def _ticket(self,req):
        need(type(req) is dict and set(req)=={'ticket','signature'},'ACTIVATION_FORMAT')
        ticket,sig=req['ticket'],req['signature']
        need(type(ticket) is dict and set(ticket)==set(self.binding)|{'format','request_id','expires'}
             and all(canon(ticket[k])==canon(v) for k,v in self.binding.items()),'ACTIVATION_BINDING')
        need(ticket['format'] in (ACTIVATE,RETIRE,STATUS) and hexval(ticket['request_id'],32),'ACTIVATION_FORMAT')
        now=time.time()
        need(type(ticket['expires']) is int and now<ticket['expires']<=now+90,'ACTIVATION_EXPIRED')
        need(hexval(sig,128),'ACTIVATION_SIGNATURE')
        try:self.public.verify(bytes.fromhex(sig),canon(ticket))
        except InvalidSignature:raise ValueError('ACTIVATION_SIGNATURE') from None
        return ticket

    @contextmanager
    def _lock(self,suffix,code):
        path=self.state_directory/(self.key+suffix)
        fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
        try:
            st=os.fstat(fd)
            need(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_nlink==1
                 and stat.S_IMODE(st.st_mode)==0o600,code)
            need((st.st_ino,st.st_dev)==(path.lstat().st_ino,path.lstat().st_dev),code)
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            yield
        finally:os.close(fd)

    def _bind_socket(self,s):
        try:s.bind(str(self.path))
        except OSError as exc:
            import errno
            if self.retire is None or exc.errno!=errno.EADDRINUSE:raise
            # The persistent listener lock is already held. A crashed broker may
            # leave its socket inode; don't unlink a live/legacy listener or any
            # non-socket. No request or credentials are sent during this probe.
            old=self.path.lstat()
            need(stat.S_ISSOCK(old.st_mode) and old.st_uid in (self.uid,0) and old.st_nlink==1,'BROKER_SOCKET')
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as probe:
                probe.settimeout(.2)
                try:probe.connect(str(self.path))
                except ConnectionRefusedError:pass
                else:raise ValueError('BROKER_SOCKET')
            current=self.path.lstat()
            need((old.st_dev,old.st_ino)==(current.st_dev,current.st_ino),'BROKER_SOCKET')
            self.path.unlink();s.bind(str(self.path))

    def _activate(self,ticket):
        need(not any(map(present,(self.fence,self.proof,self.receiver_fence))),'ACTIVATION_RETIRED')
        ack=dict(state='start_requested',digest=ticket['digest'])
        name=self.key+'-'+ticket['digest']+'.request';mark=self.state_directory/name
        # Preserve the historical /run one-shot marker during upgrades.
        for p in (mark,self.directory/name):
            if present(p):
                need(private_leaf(p,0o600,64)==ticket['request_id'].encode()
                     and self.proc is not None and self.proc.poll() is None,'ACTIVATION_RECONCILE')
                return ack
        with mark.open('xb') as f:
            os.fchmod(f.fileno(),0o600);f.write(ticket['request_id'].encode());f.flush();os.fsync(f.fileno())
        syncdir(mark.parent)
        self.proc=self.launch();need(self.proc is not None,'ACTIVATION_RECONCILE')
        if self.retire is not None:
            from tenant_retire import OwnedWorker
            try:self.worker=OwnedWorker(self.proc,self.uid,self.launch_namespace,expected_argv=self.worker_argv)
            except (OSError,ValueError,AttributeError,KeyError,IndexError):self.worker=None
        return ack

    def _identity(self,rid):
        return dict(format='de-retire-proof/1',binding=self.binding,uid=self.uid,public=self.public_hex,request_id=rid)

    def _receipt(self,rid,checks):
        return dict(state='departed' if all(checks.values()) else 'pending_reconcile',
                    digest=self.binding['digest'],request_id=rid,checks=checks)

    def _status(self,rid):
        identity=self._identity(rid)
        try:
            need(private_leaf(self.fence,0o600,4096)==canon(identity),'RETIRE_RECONCILE')
            try:raw=private_leaf(self.proof,0o600,4096)
            except FileNotFoundError:return self._receipt(rid,dict.fromkeys(CHECKS,False))
            checks=json.loads(raw)['checks']
            need(type(checks) is dict and set(checks)==set(CHECKS) and all(type(v) is bool for v in checks.values())
                 and raw==canon(dict(identity,checks=checks)),'RETIRE_RECONCILE')
            need((checks['agent_stopped'] or not any(checks[k] for k in (*IM_CHECKS,*LOCAL_CHECKS)))
                 and (not checks['workspace_removed'] or all(checks[k] for k in IM_CHECKS))
                 and (not checks['install_removed'] or checks['workspace_removed']),'RETIRE_RECONCILE')
            return self._receipt(rid,checks)
        except (OSError,ValueError,KeyError,TypeError):raise ValueError('RETIRE_RECONCILE') from None

    def _retire(self,rid):
        if any(map(present,(self.fence,self.proof,self.receiver_fence))):return self._status(rid)
        admin_directory(self.directory)
        with self.fence.open('xb') as f:
            os.fchmod(f.fileno(),0o600);f.write(canon(self._identity(rid)));f.flush();os.fsync(f.fileno())
        syncdir(self.state_directory)
        synced=True
        try:self._publish_receiver_fence()
        except OSError:synced=False
        checks=dict.fromkeys(CHECKS,False)

        def checkpoint(values,allowed):
            need(type(values) is dict and set(values)<=set(allowed)
                 and all(type(v) is bool for v in values.values()),'RETIRE_RECONCILE')
            checks.update({k:v for k,v in values.items() if v})
            with tempfile.NamedTemporaryFile(dir=self.state_directory,prefix='.'+self.key+'.proof-',delete=False) as f:
                try:
                    f.write(canon(dict(self._identity(rid),checks=checks)));f.flush();os.fsync(f.fileno())
                    os.replace(f.name,self.proof);syncdir(self.state_directory)
                finally:Path(f.name).unlink(missing_ok=True)

        disabled=synced
        if self.disable_registration is not None:
            try:self.disable_registration()
            except Exception:disabled=False
        if self.worker is not None and self.worker.stop():
            checkpoint({'agent_stopped':True},('agent_stopped',))
            if disabled:
                try:self.retire(json.loads(canon(self.binding)),checkpoint)
                except Exception:pass  # partial/uncertain operation is status-only
        return self._status(rid)

    def accept(self,req):
        """Internal dispatch. The public socket also requires exact SO_PEERCRED UID."""
        ticket=self._ticket(req);admin_directory(self.state_directory)
        fmt,rid=ticket['format'],ticket['request_id']
        if fmt==STATUS:return self._status(rid)  # No lock creation, adapter call or cleanup.
        admin_directory(self.directory)
        need(fmt==ACTIVATE or self.retire is not None,'RETIRE_RECONCILE')
        # Keep the legacy activation-only fixture layout (exclusive marker/socket).
        if self.retire is None and self.state_directory==self.directory:
            with self.guard:return self._activate(ticket)
        with self.guard,self._lock('.lifecycle-lock','ACTIVATION_RECONCILE'):
            need(time.time()<ticket['expires'],'ACTIVATION_EXPIRED')
            return self._activate(ticket) if fmt==ACTIVATE else self._retire(rid)

    def serve(self,stop):
        need(os.geteuid()==0,'BROKER_DIRECTORY')
        admin_directory(self.directory);admin_directory(self.state_directory)
        if self.retire is None:self._serve(stop)
        else:
            with self._lock('.listener-lock','BROKER_SOCKET'):
                if present(self.fence) or present(self.proof):self._publish_receiver_fence()
                self._serve(stop)

    def _serve(self,stop):
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
            self._bind_socket(s);inode=self.path.lstat().st_ino
            try:
                os.chmod(self.path,0o600);os.chown(self.path,self.uid,-1);s.listen(3);s.settimeout(.4)
                while not stop.is_set():
                    try:c,_=s.accept()
                    except TimeoutError:continue
                    with c:
                        try:
                            c.settimeout(3);_,uid,_=struct.unpack('3i',c.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12));need(uid==self.uid,'ACTIVATION_PEER')
                            with c.makefile('rb') as f:line=f.readline(4097)
                            need(0<len(line)<=4096 and line.endswith(b'\n'),'ACTIVATION_FORMAT');req=json.loads(line,object_pairs_hook=unique_object)
                            result=self.accept(req)
                        except Exception as e:
                            code=str(e);result={'error':code if code in (
                                'ACTIVATION_BINDING','ACTIVATION_SIGNATURE','ACTIVATION_EXPIRED','ACTIVATION_RECONCILE',
                                'ACTIVATION_PEER','ACTIVATION_FORMAT','ACTIVATION_RETIRED','RETIRE_RECONCILE',
                            ) else 'ACTIVATION_RECONCILE'}
                        try:c.sendall(canon(result)+b'\n')
                        except OSError:pass  # ambiguous ACK; never repeat a side effect
            finally:
                try:
                    if self.path.lstat().st_ino==inode:self.path.unlink()
                finally:
                    if self.worker is not None:self.worker.close()
                    # Shutdown may reap its own child without producing retirement proof.
                    if self.proc is not None and self.proc.poll() is None:
                        self.proc.terminate()
                        try:self.proc.wait(timeout=8)
                        except subprocess.TimeoutExpired:self.proc.kill();self.proc.wait(timeout=5)


def main(org,employee):
    from tenant_launch import safe_admin
    need(os.geteuid()==0 and {n for _,n in socket.if_nameindex()}=={'lo'} and os.readlink('/proc/self/ns/net')!=os.readlink('/proc/1/ns/net'),'PRIVATE_NETWORK_REQUIRED');os.umask(0o077)
    need(ident(org) and ident(employee),'TARGET')
    directory=Path('/run/weyai-de/activate');base=Path('/etc/weyai-de/tenant-runtime')
    safe_admin(directory);safe_admin(base);key=seat_key(org,employee)
    path=base/(key+'.json');archive=base/(key+'.retired-registration')
    # Archived metadata contains no credentials. Keep it so the same peer and key
    # can authenticate read-only status after the user install has been removed.
    source=archive if present(base/(key+'.retired')) and present(archive) else path
    cfg=json.loads(private_leaf(source,0o600,8192),object_pairs_hook=unique_object)
    fields=('target','revision','digest','computer','room')
    need(type(cfg) is dict and set(cfg)==set(fields)|{'public','im_base','model_base','user'},'REGISTRATION')
    binding={k:cfg[k] for k in fields}
    need(valid_binding(binding) and (cfg['target']['tenant'],cfg['target']['employee'])==(org,employee),'TARGET')
    account=pwd.getpwnam(cfg['user']);uid=account.pw_uid;credential=base/(key+'.device')
    launcher=Path('/usr/lib/weyai-de/tenant-service/tenant_launch.py')
    for p in (launcher,launcher.with_name('tenant_retire.py'),launcher.with_name('tenant_profile_receiver.py'),Path('/usr/bin/unshare')):safe_admin(p)
    from tenant_retire import make_retirement,move_registration

    def disable_registration():
        move_registration(path,archive,cfg)

    def depart(expected):
        # Lazy: missing credentials or adapter cannot authorize cleanup, but do not
        # disable activation of a never-retired target or prevent read-only status.
        safe_admin(launcher.with_name('tenant_im_departure.py'))
        from tenant_im_departure import make_im_departure
        return make_im_departure(cfg,base,key)(expected)

    worker_argv=['/usr/bin/python3','-IB',str(launcher),org,employee,
                 '--registration-sha256',hashlib.sha256(canon(cfg)).hexdigest()]

    def launch():
        need(not present(archive) and json.loads(private_leaf(path,0o600,8192))==cfg,'REGISTRATION')
        # The fixed PID-namespace init contains even bwrap/model descendants that
        # create another session. Its pidfd exit is stronger than a PGID kill.
        # Tie the wrapper's lifetime to this broker even on SIGKILL. Check the
        # parent after arming the signal so death before prctl cannot be missed.
        arm=('import ctypes,os,signal,sys; '
             'rc=ctypes.CDLL(None).prctl(1,signal.SIGKILL,0,0,0); '
             'sys.exit(2) if rc or os.getppid()!=int(sys.argv[1]) else os.execv(sys.argv[2],sys.argv[2:])')
        args=['/usr/bin/python3','-IBc',arm,str(os.getpid()),'/usr/bin/unshare','--pid','--fork',
              '--kill-child=SIGKILL','--',*worker_argv]
        with os.fdopen(private_fd(credential,0o600,2050),'rb') as fd:
            return subprocess.Popen(args,stdin=fd,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                    close_fds=True,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'})

    stop=threading.Event();signal.signal(signal.SIGTERM,lambda *_:stop.set());signal.signal(signal.SIGINT,lambda *_:stop.set())
    retire=make_retirement(cfg,base,key,Path(account.pw_dir),uid,account.pw_gid,depart)
    Broker(directory,binding,uid,launch,public=cfg['public'],retire=retire,state_directory=base,
           launch_namespace=True,disable_registration=disable_registration,worker_argv=worker_argv).serve(stop)
if __name__=='__main__':
    try:
        sys.path.insert(0,str(Path(__file__).resolve().parent));need(len(sys.argv)==3,'TARGET');main(*sys.argv[1:])
    except Exception:print('ACTIVATION_BROKER_UNAVAILABLE',file=sys.stderr);sys.exit(2)
