"""Trusted Linux supervisor for one operator-provisioned tenant seat. Foreground only.
Run inside a dedicated loopback-only network namespace with the registered local IM/model
peers. No host/network setup, automatic pairing, account creation or external dialing here.
"""
import argparse,json,os,pwd,re,socket,stat,sys
from pathlib import Path
from hashlib import sha256

def need(v,c):
    if not v:raise ValueError(c)
def canonical(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()
def safe_admin(p):
    need(p.is_absolute() and p==p.resolve(strict=True),'ADMIN_PATH')
    for q in (p,*p.parents):
        s=q.stat();need(s.st_uid==0 and not s.st_mode&0o022,'ADMIN_OWNER')

def run(org,emp,registration_sha256=None):
    need(sys.platform=='linux' and os.geteuid()==0 and {n for _,n in socket.if_nameindex()}=={'lo'} and os.readlink('/proc/self/ns/net')!=os.readlink('/proc/1/ns/net'),'PRIVATE_NETWORK_REQUIRED')
    os.umask(0o077);ident=lambda v:type(v) is str and bool(re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',v));need(ident(org) and ident(emp),'TARGET')
    key=sha256(canonical([org,emp])).hexdigest();cfg=Path('/etc/weyai-de/tenant-runtime')/(key+'.json');safe_admin(cfg);need(cfg.stat().st_size<=8192 and stat.S_IMODE(cfg.stat().st_mode)==0o600,'REGISTRATION')
    b=json.loads(cfg.read_bytes());need(type(b) is dict and set(b)=={'target','revision','digest','public','computer','room','im_base','model_base','user'},'REGISTRATION')
    need(registration_sha256 is None or sha256(canonical(b)).hexdigest()==registration_sha256,'REGISTRATION_CHANGED')
    t=b['target'];need(type(t) is dict and set(t)=={'tenant','workspace','employee','host','instance'} and all(ident(v) for v in t.values()) and (t['tenant'],t['employee'])==(org,emp),'TARGET');account=pwd.getpwnam(b.pop('user'));need(account.pw_uid>0,'NONROOT_REQUIRED')
    home=Path(account.pw_dir);base=home/'.weyai-de-profiles';slot=base/key
    for p in (base,slot):
        s=p.lstat();need(p==p.resolve(strict=True) and stat.S_ISDIR(s.st_mode) and s.st_uid==account.pw_uid and not s.st_mode&0o077,'PROFILE_DIRECTORY')
    # The seat user owns only application data. Never create/chown paths as root in its home.
    # Create state dirs as the account itself, and keep the runtime slot outside that subtree.
    state=base/'r'/key[:24];helper=os.fork()
    if helper==0:
        try:
            os.setgroups([]);os.setgid(account.pw_gid);os.setuid(account.pw_uid)
            for p in (base/'r',state):
                p.mkdir(mode=0o700,exist_ok=True);s=p.lstat();need(p==p.resolve() and stat.S_ISDIR(s.st_mode) and s.st_uid==os.getuid() and not s.st_mode&0o077,'STATE')
            os._exit(0)
        except BaseException:os._exit(2)
    _,rc=os.waitpid(helper,0);need(rc==0,'STATE')
    # Open/pin the user-controlled path components without following symlinks before passing
    # bind sources to privileged bubblewrap. The descriptors name the chosen inodes.
    owned=[]
    def pin_dir(parent,name):
        fd=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=parent);s=os.fstat(fd);need(s.st_uid==account.pw_uid and not s.st_mode&0o077,'PRIVATE_INODE');owned.append(fd);return fd
    hfd=os.open(home,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW);owned.append(hfd);bf=pin_dir(hfd,'.weyai-de-profiles');sf=pin_dir(bf,key);wf=pin_dir(pin_dir(bf,'r'),key[:24]);pid=os.getpid()
    # Root-owned code and vendor payload are provisioned out of band, not from a profile ZIP.
    svc=Path('/usr/lib/weyai-de/tenant-service');active=Path('/opt/weyai-de/tenant-runtime/active');safe_admin(svc);safe_admin(active)
    mods=('tenant_worker.py','retained_turn.py','tenant_profile_receiver.py','engine.py','employee.py');leaves=('deepseek-harness-sdk-runtime-linux-x64','immutable-native/node-addon-require-builtin-linux-x64-gnu/0.1.10/linux-x64-gnu/linux-x64-gnu-napi-v9.node','pkg/dfa6d5861f51ddb5112a7c92e560752d79c2a89362c0634c8d4f0fc888b21487/@deepseek-ai/node-addon-system-linux-x64/bin/glibc/system.node')
    mounts=[]
    for root,prefix,names in [(svc,'/svc/',mods),(active,'/opt/weyai-de/running/active/',leaves)]:
        for n in names:
            p=root/n;safe_admin(p);need(p.is_file(),'PAYLOAD');mounts.extend(['--ro-bind',str(p),prefix+n])
    # The parent survives while bwrap consumes its pinned FDs. stdin for the child is a pipe,
    # not the original credential file. No IM token in argv/environment or operator metadata.
    token=sys.stdin.buffer.read(2050).rstrip(b'\r\n');need(re.fullmatch(rb'[!-~]{1,2048}',token),'DEVICE_CREDENTIAL');b['device_token']=token.decode('ascii')
    import subprocess
    argv=['/usr/bin/bwrap','--die-with-parent','--unshare-pid','--unshare-ipc','--new-session','--ro-bind','/usr','/usr',*[v for n in ('bin','sbin','lib','lib64') for v in ('--symlink','usr/'+n,'/'+n)],'--proc','/proc','--dev','/dev','--tmpfs','/tmp','--clearenv','--setenv','PATH','/usr/bin:/bin','--setenv','LANG','C.UTF-8','--setenv','HOME','/state','--ro-bind-fd',str(sf),'/profile-slot','--bind-fd',str(wf),'/state',*[v for parent in sorted({str(p) for dest in mounts[2::3] for p in Path(dest).parents if str(p)!='/'},key=lambda x:(len(Path(x).parts),x)) for v in ('--perms','0755','--dir',parent)],*mounts,'--chdir','/state','--','/usr/bin/setpriv',f'--reuid={account.pw_uid}',f'--regid={account.pw_gid}','--clear-groups','--bounding-set=-all','--inh-caps=-all','--ambient-caps=-all','--no-new-privs','--','/usr/bin/python3','-IB','/svc/tenant_worker.py']
    # The network check above uses the outer PID 1 as a reference. Before
    # bubblewrap resolves paths and pinned descriptors through /proc, give it a
    # procfs for the launcher's own PID namespace. Never remount the broker's
    # or the host's /proc. No fork here: bwrap still has this launcher as parent.
    argv=['/usr/bin/unshare','--mount','--propagation','private','--mount-proc','--',*argv]
    try:
        with subprocess.Popen(argv,stdin=subprocess.PIPE,stderr=subprocess.DEVNULL,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'},close_fds=True,pass_fds=(sf,wf)) as proc:
            proc.communicate(canonical(b)+b'\n');return proc.returncode
    finally:
        for fd in owned:os.close(fd)
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('tenant');parser.add_argument('employee');parser.add_argument('--registration-sha256');a=parser.parse_args()
    try:sys.exit(run(a.tenant,a.employee,a.registration_sha256))
    except Exception as ex:
        c=str(ex);print(json.dumps(dict(event='stopped',code=c if re.fullmatch('[A-Z_]{3,40}',c) else 'LAUNCH_UNAVAILABLE')));sys.exit(2)
