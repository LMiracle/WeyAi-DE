"""Start ONE pre-enrolled local Linux group reader and its non-root admin console.
Private supervisor pipe mode only. No enrollment, runtime activation or model calls.
"""
import argparse,hashlib,json,os,pwd,re,signal,socket,stat,subprocess,sys,time
from contextlib import ExitStack,contextmanager
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from tenant_launch import safe_admin
from tenant_activation import canon,hexval,ident,need,present,private_leaf,seat_key,unique_object

REGISTRY=Path('/etc/weyai-de/tenant-runtime')
SVC=Path('/usr/lib/weyai-de/tenant-service')
CONSOLE=Path('/usr/lib/weyai-de/tenant-console/manage.py')
READER_FILES=('membership_channel.py','tenant_membership.py','tenant_worker.py','tenant_profile_receiver.py','employee.py','engine.py')
ENV={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','HOME':'/nonexistent'}
def sha(data):return hashlib.sha256(canon(data)).hexdigest()

def frames(org,emp,r,a,netns,boot_id):
    need(type(r) is dict and set(r)=={'target','revision','digest','public','computer','room','user','im_base','model_base'},'REGISTRATION')
    need(type(a) is dict and set(a)=={'format','registration_sha256','assignment','console_user','db','netns','boot_id'} and a['format']=='de-group-console-launch/1','LAUNCH_APPROVAL')
    t=r['target'];need(type(t) is dict and set(t)=={'tenant','workspace','employee','host','instance'} and all(ident(v) for v in t.values()) and (t['tenant'],t['employee'])==(org,emp),'TARGET')
    need(type(r['revision']) is int and 0<r['revision']<2**53 and hexval(r['public'],64) and hexval(r['digest'],64) and ident(r['computer']) and ident(r['room']) and ident(a['assignment']),'BINDING')
    need(a['registration_sha256']==sha(r) and a['netns']==netns and re.fullmatch(r'net:\[[1-9][0-9]*\]',netns) and a['boot_id']==boot_id and re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',boot_id),'STALE_APPROVAL')
    user=lambda s:type(s) is str and re.fullmatch('[a-z_][a-z0-9_-]{0,30}',s)
    need(user(a['console_user']) and user(r['user']) and a['console_user']!=r['user'] and 'root' not in (a['console_user'],r['user']),'ACCOUNT')
    need(type(a['db']) is str and Path(a['db']).is_absolute() and '..' not in Path(a['db']).parts,'CONTROL_STORE')
    m=re.fullmatch(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})',r['im_base']);need(m and int(m[1])<=65535,'LOCAL_IM')
    common={k:r[k] for k in ('target','digest','public','revision','computer')}
    return common|dict(im_base=r['im_base']),common|dict(assignment=a['assignment'])

def ready(link,public):
    link.settimeout(10);raw=bytearray()
    while len(raw)<192 and not raw.endswith(b'\n'):
        b=link.recv(1);need(b,'READER_NOT_READY');raw+=b
    need(raw.endswith(b'\n') and json.loads(raw,object_pairs_hook=unique_object)=={'format':'de-membership-ready/1','digest':public['digest']},'READER_NOT_READY')

@contextmanager
def owns_children():
    # Dedicated foreground supervisor only. Bubblewrap can reparent its intermediate
    # helper before its outer PID exits; a successful wrapper wait alone misses it.
    import ctypes
    libc=ctypes.CDLL(None,use_errno=True);prior=ctypes.c_int()
    need(not Path(f'/proc/self/task/{os.getpid()}/children').read_text().strip(),'UNRELATED_CHILDREN')
    need(libc.prctl(37,ctypes.byref(prior),0,0,0)==0 and libc.prctl(36,1,0,0,0)==0,'SUBREAPER')
    try:yield
    finally:
        try:
            end=time.monotonic()+5
            while True:
                try:pid,_=os.waitpid(-1,os.WNOHANG)
                except ChildProcessError:break
                if pid:continue
                need(time.monotonic()<end,'CHILD_NOT_REAPED');time.sleep(.025)
        finally:libc.prctl(36,prior.value,0,0,0)

def pin_slot(stack,home,key,uid):
    safe_admin(home.parent);parent=None
    for path in [home,'.weyai-de-profiles',key]:
        f=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=parent);stack.callback(os.close,f);s=os.fstat(f);need(s.st_uid==uid and not s.st_mode&0o077,'SEAT_DIRECTORY');parent=f
    return parent

def stop(p):
    if p.poll() is None:
        p.terminate()
        try:p.wait(4)
        except subprocess.TimeoutExpired:p.kill();p.wait(4)

def close_reader(link,p):
    # After stopping the console, close the supervisor's copy as well. Let the reader
    # see EOF, so bubblewrap can reap the inner process and exit normally.
    link.close()
    try:
        if p.wait(5)!=0:raise ValueError('READER_EXIT')
    except subprocess.TimeoutExpired:
        stop(p);raise ValueError('READER_SHUTDOWN_TIMEOUT')

def start(stack,cmd,frame,**kw):
    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,stderr=subprocess.DEVNULL,env=ENV,close_fds=True,**kw);stack.callback(stop,proc)
    proc.stdin.write(canon(frame)+b'\n');proc.stdin.close();return proc

def run(org,emp,port):
    need(sys.platform=='linux' and os.geteuid()==0 and ident(org) and ident(emp) and type(port) is int and 0<=port<=65535,'LOCAL_SUPERVISOR');need(stat.S_ISFIFO(os.fstat(1).st_mode),'PRIVATE_SESSION_PIPE')
    need({n for _,n in socket.if_nameindex()}=={'lo'},'PRIVATE_NETWORK');os.umask(0o077);safe_admin(REGISTRY);key=seat_key(org,emp)
    def enrolled(suffix):return json.loads(private_leaf(REGISTRY/(key+suffix),0o600,8192),object_pairs_hook=unique_object)
    r=enrolled('.json');a=enrolled('.group-console.json');boot,public=frames(org,emp,r,a,os.readlink('/proc/self/ns/net'),Path('/proc/sys/kernel/random/boot_id').read_text().strip());need(not present(REGISTRY/(key+'.retired')) and not present(REGISTRY/(key+'.retired-registration')),'RETIRED')
    worker=pwd.getpwnam(r['user']);admin=pwd.getpwnam(a['console_user']);need(worker.pw_uid>0 and admin.pw_uid>0 and worker.pw_uid!=admin.pw_uid and worker.pw_gid>0 and admin.pw_gid>0,'ACCOUNT')
    db=Path(a['db']);safe_admin(db.parent.parent);need(db==db.resolve(strict=True) and db.parent.stat().st_uid==admin.pw_uid and not db.parent.stat().st_mode&0o077,'CONTROL_DIRECTORY');ds=db.lstat();need(stat.S_ISREG(ds.st_mode) and ds.st_uid==admin.pw_uid and ds.st_nlink==1 and not ds.st_mode&0o077,'CONTROL_STORE')
    safe_admin(CONSOLE);safe_admin(SVC);mounts=[]
    for n in READER_FILES:
        leaf=SVC/n;safe_admin(leaf);need(leaf.is_file(),'READER_SOURCE');mounts+=['--ro-bind',str(leaf),'/svc/'+n]
    with owns_children(),ExitStack() as stack:
        slot=pin_slot(stack,Path(worker.pw_dir),key,worker.pw_uid)
        left,right=socket.socketpair();stack.callback(left.close);stack.callback(right.close)
        cmd=['/usr/bin/bwrap','--die-with-parent','--unshare-pid','--unshare-ipc','--new-session','--ro-bind','/usr','/usr',*[v for n in ('bin','lib','lib64','sbin') for v in ('--symlink','usr/'+n,'/'+n)],'--proc','/proc','--dev','/dev','--tmpfs','/tmp','--clearenv','--setenv','LANG','C.UTF-8','--ro-bind-fd',str(slot),'/profile-slot','--perms','0755','--dir','/svc',*mounts,'--','/usr/bin/setpriv',f'--reuid={worker.pw_uid}',f'--regid={worker.pw_gid}','--clear-groups','--bounding-set=-all','--inh-caps=-all','--ambient-caps=-all','--no-new-privs','--','/usr/bin/python3','-IB','/svc/membership_channel.py','--ready']
        token=private_leaf(REGISTRY/(key+'.device'),0o600,2050).rstrip(b'\r\n');need(re.fullmatch(rb'[!-~]{1,2048}',token),'DEVICE_CREDENTIAL')
        reader=start(stack,cmd,boot|dict(device_token=token.decode('ascii')),pass_fds=(slot,),stdout=right);del token;right.close();stack.callback(close_reader,left,reader);ready(left,public)
        need(enrolled('.json')==r and enrolled('.group-console.json')==a and not present(REGISTRY/(key+'.retired')),'STALE_APPROVAL')
        command=['/usr/bin/setpriv',f'--reuid={admin.pw_uid}',f'--regid={admin.pw_gid}','--clear-groups','--bounding-set=-all','--inh-caps=-all','--ambient-caps=-all','--no-new-privs','--','/usr/bin/python3','-IB',str(CONSOLE),'--db',str(db),'serve','--port',str(port),'--membership-binding-stdin','--membership-fd',str(left.fileno()),'--session-pipe']
        console=start(stack,command,public,pass_fds=(left.fileno(),));left.close()
        while console.poll() is None:
            need(reader.poll() is None,'READER_EXIT');time.sleep(.12)
        return console.returncode

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('tenant');ap.add_argument('employee');ap.add_argument('--port',type=int,default=0);a=ap.parse_args()
    def shutdown(*_):raise SystemExit(0)
    signal.signal(signal.SIGTERM,shutdown)
    try:sys.exit(run(a.tenant,a.employee,a.port))
    except Exception:print('GROUP_CONSOLE_LAUNCH_FAILED',file=sys.stderr);sys.exit(2)
