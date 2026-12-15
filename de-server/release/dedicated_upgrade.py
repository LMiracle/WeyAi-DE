"""Opt-in single-seat Linux package adapter. A trusted local supervisor owns the worker handle,
private package root, archives, and workspace observer. Never accepts commands, paths, or tokens from HTTP.
This pilot supports ONLY the reviewed passive DEB pair below, not system dpkg or shared packages.
"""
from contextlib import closing
from hashlib import file_digest
from pathlib import Path
import json,os,stat,subprocess,threading
from ledger import canon,key,need
NAME='weyai-de-group-console'
PINS={
    'old': {'version': '0.1.0~pilot1-1', 'sha256': '719c8dcd69044bde069550201c2917844b6d817bcd45233092a58fb421987189', 'worker': 'bc0e9f4c6901a99636e18bd32c5857cabcc3f72b7559878f04a1f164e23f7d14'},
    'candidate': {'version': '0.1.0~pilot1-2', 'sha256': '2bf1d7d03be22d6d8c21891308d035e2d4e000cb6b585d3612c8b168c8863f70', 'worker': '4d5413a162535578fa00f0ac0549de7bbc4879f448bd4f30d3b242f700be5130'},
}
SERVICE=Path('usr/lib/weyai-de/tenant-service/tenant_worker.py')

def ident(p):
    st=p.stat();return [st.st_dev,st.st_ino]

def sha(p):
    with p.open('rb') as f:return file_digest(f,'sha256').hexdigest()

def admin(p,folder):
    st=p.lstat();need(p.is_absolute() and p.resolve(strict=True)==p and st.st_uid==0 and not st.st_mode&0o022 and (stat.S_ISDIR(st.st_mode) if folder else stat.S_ISREG(st.st_mode) and st.st_nlink==1),'UPGRADE_HOST')

def tool(*args):
    r=subprocess.run(args,stdin=subprocess.DEVNULL,capture_output=True,timeout=40,env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C','SYSTEMD_OFFLINE':'1','DEBIAN_FRONTEND':'noninteractive'})
    need(r.returncode==0 and len(r.stdout)<16384,'UPGRADE_PACKAGE');return r.stdout.decode().strip()

class DedicatedSeat:
    def __init__(self,home,owner,decision):
        import fcntl
        self.home=Path(home);self.pkg=self.home/'packages';self.archive=self.home/'candidate.deb';self.owner=owner;self.guard=threading.RLock();self.retired=False;self.lease=None
        admin(self.home,True);need(stat.S_IMODE(self.home.stat().st_mode)==0o700 and self.home!=Path('/') and self.pkg!=Path('/') and self.home.stat().st_uid==os.geteuid()==0,'UPGRADE_HOST')
        for p in self.home.parents:
            st=p.stat();need(st.st_uid==0 and (not st.st_mode&0o022 or st.st_mode&stat.S_ISVTX),'UPGRADE_HOST')
        self.root_identity=ident(self.pkg);self.fscheck();lease=self.home/'upgrade.lock';fd=os.open(lease,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,0o600);self.lease=os.fdopen(fd,'rb+')
        try:
            admin(lease,False);need(os.path.samestat(os.fstat(fd),lease.stat()),'UPGRADE_HOST');fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            # The owned supervisor attests that this dedicated package root is not used by a sibling.
            need(owner.exclusive_package_root()==self.pkg,'SHARED_PACKAGE_ROOT');state=self.inspect();need(state['package']==PINS['old'] and state['online'] is True and state['process'],'UPGRADE_BASELINE');self.registration={k:state[k] for k in ('target','binding','workspace','computer','profile','storage','anchor')}|dict(format='de-employee-package-upgrade/1',decision=decision,old=PINS['old'].copy(),candidate=PINS['candidate'].copy(),old_process=state['process'])
        except BaseException:self.close();raise
    def close(self):
        with self.guard:
            self.retired=True
            if self.lease is not None:self.lease.close();self.lease=None
    def fscheck(self):
        admin(self.home,True);admin(self.pkg,True);need(ident(self.pkg)==self.root_identity,'UPGRADE_ROOT_CHANGED')
        for p in (self.pkg/'var',self.pkg/'var/lib',self.pkg/'var/lib/dpkg'):admin(p,True)
        admin(self.pkg/'var/lib/dpkg/status',False);admin(self.archive,False);need(sha(self.archive)==PINS['candidate']['sha256'],'UPGRADE_PACKAGE')
    def installed(self):
        self.fscheck();adm='--admindir='+str(self.pkg/'var/lib/dpkg');v=tool('/usr/bin/dpkg-query',adm,'-W','-f=${Status}|${Version}|${Architecture}',NAME);pin=next((x for x in PINS.values() if v=='install ok installed|'+x['version']+'|amd64'),None);need(pin and not tool('/usr/bin/dpkg','--root='+str(self.pkg),'--verify',NAME),'UPGRADE_PACKAGE');p=self.pkg/SERVICE;admin(p,False);need(sha(p)==pin['worker'],'UPGRADE_PACKAGE');return pin.copy()
    def inspect(self):
        with self.guard:
            need(not self.retired and self.owner.exclusive_package_root()==self.pkg,'SHARED_PACKAGE_ROOT');pkg=self.installed();x=self.owner.observe();need(type(x) is dict and set(x)==set('target binding workspace computer profile storage anchor process worker online readable'.split()),'UPGRADE_TARGET');worker=x['worker'];need((x['process'] is None and worker is None and x['online'] is False) or (x['process'] and worker==pkg['worker'] and x['online'] is True),'UPGRADE_TARGET');return {k:v for k,v in x.items() if k!='worker'}|dict(package=pkg)
    def _at(self,name,running):
        x=self.inspect();r=self.registration;need(all(x[k]==r[k] for k in ('target','binding','workspace','computer','profile','storage','anchor')) and x['package']==r[name] and x['process']==(r['old_process'] if running else None),'UPGRADE_TARGET');return x
    def stop_old(self):
        with self.guard:
            self._at('old',True);self.owner.stop_owned(self.registration['old_process'])
    def install_pinned(self):
        with self.guard:
            self._at('old',False);tool('/usr/bin/dpkg','--root='+str(self.pkg),'--no-triggers','-i',str(self.archive));need(self.installed()==PINS['candidate'],'UPGRADE_PACKAGE')
    def start_candidate(self):
        with self.guard:
            self._at('candidate',False);self.owner.start_owned()
