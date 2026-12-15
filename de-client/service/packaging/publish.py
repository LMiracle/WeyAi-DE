"""Prepare one approved Linux pilot installation for a system service. No service control or network.
The approved digest + binding come independently from root provisioning, never from the SSH seat.
Root only copies bounded, named regular files into a private new tree; it never executes source bytes.
"""
from contextlib import contextmanager
import hashlib, json, os, re, socket, stat, subprocess, sys, tempfile
from pathlib import Path

SOURCE = Path('/var/lib/weyai-de/seat/current')
STORE = Path('/var/lib/weyai-de-host')
APPROVAL = Path('/etc/weyai-de/approval.json')
TRUST = Path('/opt/weyai-de/trusted')
EXE = 'deepseek-harness-sdk-runtime-linux-x64'
NATIVE = 'immutable-native/node-addon-require-builtin-linux-x64-gnu/0.1.10/linux-x64-gnu/linux-x64-gnu-napi-v9.node'
ADDON = 'pkg/dfa6d5861f51ddb5112a7c92e560752d79c2a89362c0634c8d4f0fc888b21487/@deepseek-ai/node-addon-system-linux-x64/bin/glibc/system.node'

class Refused(Exception): pass

def need(ok, tag):
    if not ok: raise Refused(tag)

def digest(s): return hashlib.sha256(s).hexdigest()

def hexhash(s): return isinstance(s,str) and re.fullmatch('[a-f0-9]{64}',s)

def expected_leaves(b):
    result = {}
    for k,sub,names in [('runtime','active',{EXE,NATIVE,ADDON}), ('employee','app',{'engine.py','employee.py'})]:
        files = b[k+'_files']
        need(type(files) is dict and set(files)==names and all(hexhash(v) for v in files.values()),'MEMBERS')
        need(hexhash(b[k+'_manifest']),'MANIFEST')
        result.update({sub+'/'+n:v for n,v in files.items()})
        result[sub+'/manifest.json']=b[k+'_manifest']
    return result

def protected(p, directory):
    for component in reversed((p,*p.parents)):
        s=component.lstat()
        need(s.st_uid==0 and not s.st_mode & 0o022 and (stat.S_ISDIR(s.st_mode) if component!=p or directory else stat.S_ISREG(s.st_mode)),'PROVISIONING_PERMISSIONS')

def authority():
    protected(APPROVAL,False);need(APPROVAL.stat().st_size<=4096,'APPROVAL');a=json.loads(APPROVAL.read_bytes())
    need(type(a) is dict and set(a)=={'release','binding','target'} and hexhash(a['release']) and isinstance(a['binding'],str) and re.fullmatch('ssh-ed25519:[a-f0-9]{64}',a['binding']),'APPROVAL')
    t=a['target'];need(type(t) is dict and set(t)=={'tenant','employee','instance','im','host'} and all(isinstance(v,str) and re.fullmatch('[a-zA-Z0-9._:-]{1,96}',v) for v in t.values()) and t['host']==socket.gethostname(),'TARGET')
    return a

@contextmanager
def directory_fd(p):
    flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
    fd=os.open('/',flags)
    try:
        for part in p.parts[1:]:
            new=os.open(part,flags,dir_fd=fd);os.close(fd);fd=new
        yield fd
    finally:os.close(fd)

@contextmanager
def regular_at(parent,name,limit):
    # Pin the inode first, so neither a rename nor symlinks can redirect a privileged open.
    parts=name.split('/');fd=os.dup(parent)
    try:
        for part in parts[:-1]:
            new=os.open(part,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY,dir_fd=fd);os.close(fd);fd=new
        obj=os.open(parts[-1],os.O_PATH|os.O_NOFOLLOW,dir_fd=fd)
        try:
            s=os.fstat(obj);need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and 0<s.st_size<=limit,'SOURCE_FILE')
            with open('/proc/self/fd/'+str(obj),'rb') as f:yield f
        finally:os.close(obj)
    finally:os.close(fd)

def small(fd,name,limit):
    with regular_at(fd,name,limit) as f:raw=f.read(limit+1)
    need(0<len(raw)<=limit,'SIZE');return raw

def body(fd,a):
    raw=small(fd,'release.json',16384);need(digest(raw)==a['release'],'RELEASE_DIGEST');b=json.loads(raw)
    need(b['format']=='de-release/1' and b['target']==a['target'] and b['binding']==a['binding'] and b['route']==a['target']['employee']+'/chat','BINDING');return raw,b

def signatures(location,b):
    for k,sub in [('runtime','active'),('employee','app')]:
        pub=TRUST/(k+'.der');protected(pub,False)
        need(pub.stat().st_size==44 and digest(pub.read_bytes())==b[k+'_root'],'KEY_PIN')
        m=location/sub/'manifest.json';sig=m.with_name('manifest.sig');need(sig.stat().st_size==64,'SIGNATURE')
        v=json.loads(m.read_bytes());need(v['files']==b[k+'_files'] and v['target']==b['target'],'MANIFEST')
        r=subprocess.run(['/usr/bin/openssl','pkeyutl','-verify','-rawin','-pubin','-keyform','DER','-inkey',str(pub),'-in',str(m),'-sigfile',str(sig)],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env={'PATH':'/usr/bin:/bin','OPENSSL_CONF':'/dev/null'},timeout=10)
        need(r.returncode==0,'SIGNATURE')

def directories(leaves):return {p.as_posix() for n in leaves for p in Path(n).parents if p!=Path('.')}

def syncdir(p):
    with directory_fd(p) as fd:os.fsync(fd)

def verify(p,a):
    protected(p,True)
    with directory_fd(p) as fd:_,b=body(fd,a)
    leaves=expected_leaves(b);names=set(leaves)|{'release.json','app/manifest.sig','active/manifest.sig'};dirs=directories(names)
    need({x.relative_to(p).as_posix() for x in p.rglob('*')}==names|dirs,'PUBLISHED_MEMBERS')
    for n in ['.',*dirs,*names]:
        f=p/n;s=f.lstat();mode=0o555 if n in {'.','active/'+EXE}|dirs else 0o444
        need(s.st_uid==0 and stat.S_IMODE(s.st_mode)==mode and (stat.S_ISDIR(s.st_mode) if n=='.' or n in dirs else stat.S_ISREG(s.st_mode) and s.st_nlink==1),'PUBLISHED_PERMISSIONS')
        if n in leaves:
            with f.open('rb') as stream:need(hashlib.file_digest(stream,'sha256').hexdigest()==leaves[n],'PUBLISHED_BYTES')
    signatures(p,b)

def prepare(check_only):
    import fcntl
    a=authority();protected(STORE,True);current=STORE/'current'
    with directory_fd(STORE) as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if os.path.lexists(current):verify(current,a);return 'VERIFIED_EXISTING',a['release']
        need(not check_only,'NOT_PUBLISHED')
        with directory_fd(SOURCE) as src,tempfile.TemporaryDirectory(prefix='.verified-',dir=STORE) as tmp:
            raw,b=body(src,a);leaves=expected_leaves(b);p=Path(tmp)/'image';p.mkdir(mode=0o700)
            for n,expected in {**leaves,'app/manifest.sig':None,'active/manifest.sig':None,'release.json':a['release']}.items():
                dest=p/n;dest.parent.mkdir(parents=True,exist_ok=True);limit=(256<<20 if n=='active/'+EXE else 4<<20) if expected else 64
                with regular_at(src,n,limit) as source,dest.open('xb') as out:
                    h=hashlib.sha256();total=0
                    for block in iter(lambda:source.read(1<<20),b''):
                        total+=len(block);need(total<=limit,'SIZE');h.update(block);out.write(block)
                    need((expected is None and total==64) or h.hexdigest()==expected,'SOURCE_DIGEST');out.flush();os.fchmod(out.fileno(),0o555 if n=='active/'+EXE else 0o444);os.fsync(out.fileno())
            for d in [p,*[x for x in p.rglob('*') if x.is_dir()]]:d.chmod(0o555);syncdir(d)
            verify(p,a);p.rename(current);syncdir(STORE)
    return 'PUBLISHED',a['release']

def account():
    import grp,pwd
    w=pwd.getpwnam('weyai-de-worker');g=grp.getgrnam('weyai-de-observe');private=grp.getgrnam('weyai-de-worker')
    need(0<w.pw_uid<65534 and private.gr_gid==w.pw_gid and private.gr_gid>0 and g.gr_gid>0 and g.gr_gid!=private.gr_gid and w.pw_shell=='/usr/sbin/nologin' and w.pw_dir=='/var/lib/weyai-de-worker','SERVICE_ACCOUNT')
    need(set(os.getgrouplist(w.pw_name,w.pw_gid))<={private.gr_gid,g.gr_gid},'SERVICE_GROUPS');return {'status':'ACCOUNT_OK','uid':w.pw_uid,'observer_gid':g.gr_gid}

if __name__=='__main__':
    try:
        os.umask(0o077);need(os.geteuid()==0 and len(sys.argv)==2 and sys.argv[1] in ('prepare','verify','check-account'),'USAGE')
        if sys.argv[1]=='check-account':result=account()
        else:
            status,release=prepare(sys.argv[1]=='verify');result={'status':status,'release':release}
        print(json.dumps(result,sort_keys=True))
    except (Refused,OSError,ValueError,TypeError,KeyError,RecursionError,subprocess.SubprocessError) as ex:
        print(json.dumps({'error':str(ex) if isinstance(ex,Refused) else 'HOST_INPUT_UNAVAILABLE'}));sys.exit(2)
