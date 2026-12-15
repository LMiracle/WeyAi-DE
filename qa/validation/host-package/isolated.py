"""Inner offline package test. Must be PID 1 in fresh namespaces; chroot never sees host /etc or /var."""
import hashlib,json,os,re,shutil,socket,sqlite3,stat,subprocess as sp,sys
from pathlib import Path as P
H=P(__file__).resolve().parent; R=H.parents[2]; E=R/'qa/evidence'; PK=R/'de-client/service/packaging'; sys.path.insert(0,str(PK));import build_host as build
ROOT=P('/tmp/root'); UNIT='weyai-de-worker.service';PUB='/usr/libexec/weyai-de-host/publish.py';SEAT='/var/lib/weyai-de/seat/current';STORE='/var/lib/weyai-de-host/current';BOOT='/etc/weyai-de/employee.boot.jsonl';STATE='/var/lib/weyai-de-worker/origins.sqlite'
ENV={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C','HOME':'/root','DEBIAN_FRONTEND':'noninteractive','SYSTEMD_OFFLINE':'1','TMPDIR':'/tmp'}
def event(stage,data):print(json.dumps(dict(stage=stage,data=data),sort_keys=True),flush=True)
def filehash(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def target(p):return ROOT/p.lstrip('/')
def cmd(*args,rc=0):
    r=sp.run(list(map(str,args)),input=b'',capture_output=True,env=ENV,timeout=80);out=r.stdout.decode(errors='replace').strip()
    if r.returncode!=rc:raise RuntimeError((str(args[0]),str(args[-1]),r.returncode,out[-500:],r.stderr.decode(errors='replace')[-900:]))
    return out

def inside(*args,rc=0):return cmd('chroot',ROOT,*args,rc=rc)
def write(name,data,mode=0o644):
    p=target(name);p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data if isinstance(data,bytes) else data.encode());p.chmod(mode);return p

def bind(src,p):
    src=P(src)
    if src.is_dir():p.mkdir(parents=True,exist_ok=True)
    else:p.parent.mkdir(parents=True,exist_ok=True);p.touch(exist_ok=True)
    cmd('mount','--bind',src,p);cmd('mount','-o','remount,bind,ro',p);assert os.statvfs(p).f_flag & os.ST_RDONLY

def create_root():
    ROOT.mkdir();assert cmd('stat','-f','-c','%T',ROOT)=='tmpfs'
    for n in ['usr/lib','usr/share','usr/sbin','etc','root','dev','var/lib/dpkg/info','var/lib/dpkg/updates','var/lib/dpkg/triggers','var/log','run','tmp','proc','qa'] :target(n).mkdir(parents=True,exist_ok=True)
    target('tmp').chmod(0o1777)
    for n in ['bin','sbin','lib','lib64']:target(n).symlink_to('usr/'+n)
    for n in ['/usr/bin','/usr/sbin','/usr/lib/x86_64-linux-gnu','/usr/lib/python3.12','/usr/lib64','/usr/share/dpkg','/proc','/dev/null','/dev/urandom','/dev/random']:bind(n,target(n))
    for n in ['passwd','group','shadow','gshadow']:
        init={'passwd':'root:x:0:0:root:/root:/bin/sh\nnobody:x:65534:65534::/nonexistent:/usr/sbin/nologin\n','group':'root:x:0:\nnogroup:x:65534:\n','shadow':'root:!:1:0:99999:7:::\n','gshadow':'root:!::\n'}[n];write('etc/'+n,init,0o600 if 'shadow' in n else 0o644)
    write('etc/nsswitch.conf','passwd: files\ngroup: files\nshadow: files\nhosts: files\n');write('etc/os-release',P('/usr/lib/os-release').read_bytes());write('etc/login.defs','SYS_UID_MIN 100\nSYS_UID_MAX 999\nSYS_GID_MIN 100\nSYS_GID_MAX 999\n');write('etc/machine-id','134a992652ea43199c4675978a648680\n')
    # Real metadata of the borrowed base dependencies. The target package itself must be absent before installation.
    fields=['python3','systemd','openssl','util-linux'];meta=cmd('dpkg-query','-s',*fields);assert all('Package: '+n+'\n' in meta for n in fields);write('var/lib/dpkg/status',meta+'\n');write('var/lib/dpkg/available','')

def view(path):
    p=target(path);s=p.stat();return dict(size=s.st_size,mtime=s.st_mtime_ns,inode=s.st_ino,mode=oct(stat.S_IMODE(s.st_mode)),uid=s.st_uid,sha256=filehash(p))

def main():
    assert __debug__ and os.geteuid()==0 and os.getpid()==1 and len(sys.argv)==6 and re.fullmatch('verify13-hostpkg-[0-9a-f]{16}',sys.argv[1]);assert all(os.readlink('/proc/self/ns/'+n)!=old for n,old in zip(('mnt','uts','net','pid'),sys.argv[2:]));assert [n for _,n in socket.if_nameindex()]==['lo'];out=E/sys.argv[1];assert out.is_dir() and not any(out.iterdir())
    cmd('mount','-t','tmpfs','-o','mode=1777,size=900M,nosuid,nodev','hostpkg-qa','/tmp');assert cmd('stat','-f','-c','%T','/tmp')=='tmpfs';socket.sethostname(b'A-test-linux');create_root();event('isolated',{'root':'tmpfs/chroot','network':['lo']})
    deb=P('/tmp/a')/build.DEB;sha=build.build(deb);assert build.build(P('/tmp/b')/build.DEB)==sha;shutil.copyfile(deb,out/build.DEB);shutil.copyfile(deb,target('/qa/host.deb'));assert filehash(target('/qa/host.deb'))==sha
    event('build',{'sha256':sha,'version':cmd('dpkg-deb','-f',deb,'Version'),'rebuild_identical':True});unit='/usr/lib/systemd/system/'+UNIT
    assert not target(unit).exists();install=lambda:inside('dpkg','-i','/qa/host.deb');install();db=inside('dpkg-query','-W','-f=${Status}|${Version}',build.NAME);assert db=='install ok installed|'+build.VERSION
    def enabled():return inside('systemctl','--root=/','is-enabled',UNIT,rc=1)
    assert enabled()=='disabled' and not target(BOOT).exists() and not target(STATE).exists();account=lambda:json.loads(inside('python3','-IB',PUB,'check-account'));a=account();assert a['status']=='ACCOUNT_OK';uid=str(a['uid']);gid=str(a['observer_gid']);asworker=['setpriv','--reuid='+uid,'--regid='+gid,'--clear-groups','--no-new-privs'];
    actual={p:view(p) for p in build.PAYLOAD};assert all(i['sha256']==hashlib.sha256(build.PAYLOAD[n][0].read_bytes().replace(b'\r\n',b'\n')).hexdigest() and i['uid']==0 and i['mode']=='0o644' for n,i in actual.items());assert stat.S_IMODE(target('/etc/weyai-de').stat().st_mode)==stat.S_IMODE(target('/var/lib/weyai-de-host').stat().st_mode)==0o700
    cmd('systemd-analyze','verify','--man=no',target(unit));event('dpkg-install',dict(db=db,account=a,enable_state='disabled',payload=actual))
    old=json.loads((E/'verify13-ssh-release-1b2d216b31233c33/receipt.json').read_bytes());facts=old['facts'];r=json.loads((E/'verify13-server-release-d5260fe4235df04d/review.json').read_bytes())['release'];r['binding']=old['binding'];canon=lambda v:json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode();raw=canon(r);assert hashlib.sha256(raw).hexdigest()==facts['release'];approval={'release':facts['release'],'target':facts['target'],'binding':old['binding']}
    archives=E/'verify13-bundle-20261208T145408Z-2b6a14';app=E/'verify13-installed-211004c2b9c85815/layer';trust='/opt/weyai-de/trusted/'
    for kind,z,k in [('runtime',archives/'artifact/candidate.zip',archives/'registration/local-test-root.der'),('employee',app/'employee.zip',app/'root.der')]:
        assert filehash(z)==r[kind+'_sha256'] and filehash(k)==r[kind+'_root'];bind(z,target('/qa/'+kind+'.zip'));write(trust+kind+'.der',k.read_bytes())
    write('/qa/registration.json',canon(facts['target']));target(SEAT).mkdir(parents=True);py=['python3','-IB'];dist=R/'de-client/distribution';
    for n in ['install.py','employee_release.py']:write('/qa/'+n,(dist/n).read_bytes())
    inside(*py,'/qa/install.py','install','/qa/runtime.zip',trust+'runtime.der','/qa/registration.json',SEAT);inside(*py,'/qa/employee_release.py','install','/qa/runtime.zip','/qa/employee.zip',trust+'employee.der',SEAT);write(SEAT+'/release.json',raw);action=lambda s,rc=0:json.loads(inside(*py,PUB,s,rc=rc))
    approve=lambda v:write('/etc/weyai-de/approval.json',canon(v),0o600);approve(dict(approval,release='f'*64));assert action('prepare',2)=={'error':'RELEASE_DIGEST'} and not target(STORE).exists();approve(approval);assert action('verify',2)=={'error':'NOT_PUBLISHED'}
    pub=action('prepare');assert pub=={'status':'PUBLISHED','release':approval['release']};allfiles=lambda:{p.relative_to(target(STORE)).as_posix():view('/'+str(p.relative_to(ROOT))) for p in target(STORE).rglob('*') if p.is_file()};snapshot=allfiles();assert len(snapshot)==10;assert all(v['inode']!=target(SEAT+'/'+k).stat().st_ino for k,v in snapshot.items())
    # Verify actual mount/readback as the package's non-root worker, without launching the service or entering IM.
    bind(target(STORE),target('/opt/weyai-de/running'));worker_code="import sys;sys.path.insert(0,'/opt/weyai-de/service');import resident;print(resident.installed(sys.argv[1])[0]['route'])";assert inside(*asworker,*py,'-c',worker_code,approval['release'])==r['route'];event('published',dict(result=pub,failed_approval='RELEASE_DIGEST',view='non-root resident.installed on read-only bind',snapshot=snapshot))
    write(BOOT,b'qa-unenrolled-preservation-marker\n',0o600);state=target(STATE);state.parent.mkdir(mode=0o700);os.chown(state.parent,int(uid),int(gid));
    with sqlite3.connect(state) as c:c.execute('create table marker(value text)');c.execute('insert into marker values (?)',('pre-reinstall',))
    os.chown(state,int(uid),int(gid));state.chmod(0o600);before={n:view(n) for n in (BOOT,STATE,'/etc/weyai-de/approval.json')};inside(*asworker,'test','!','-r',BOOT);inside(*asworker,'test','!','-w','/opt/weyai-de/running/release.json');
    install();assert inside('dpkg-query','-W','-f=${Status}|${Version}',build.NAME)==db and enabled()=='disabled' and account()==a;assert action('verify')['status']==action('prepare')['status']=='VERIFIED_EXISTING';assert snapshot==allfiles() and before=={n:view(n) for n in before};assert not inside('dpkg','--verify',build.NAME)
    with sqlite3.connect(state) as c:assert c.execute('select value from marker').fetchall()==[('pre-reinstall',)]
    event('reinstalled',dict(db=db,account=a,enable_state='disabled',preserved=before,snapshot_unchanged=True));event('complete',dict(status='PASS_ISOLATED_DPKG_INSTALL',archive=build.DEB,sha256=sha,account=a,release=approval['release'],enable_state='disabled',service_started=False,im_or_model_used=False))
if __name__=='__main__':main()
