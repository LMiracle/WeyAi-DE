"""Boot the distribution's actual systemd, inside a fresh child PID/mount/cgroup namespace only."""
import os,re,subprocess as sp,sys
from pathlib import Path as P
ROOT=P('/tmp/root'); priv=('mnt','pid','cgroup')
def call(*args):sp.run(args,check=True,stdin=sp.DEVNULL,stdout=sp.DEVNULL,timeout=10)
def main():
    assert __debug__ and len(sys.argv)==5 and os.getpid()==1 and os.geteuid()==0
    token=sys.argv[1];assert re.fullmatch(r'weyai-qa-[a-f0-9]{16}',token) and all(os.readlink('/proc/self/ns/'+n)!=p for n,p in zip(priv[:2],sys.argv[2:4]))
    scope='/system.slice/'+token+'.scope';assert P('/proc/self/cgroup').read_text().strip()=='0::'+scope
    delegated=P('/sys/fs/cgroup'+scope)/'inner';delegated.mkdir();(delegated/'cgroup.procs').write_text('0');os.unshare(os.CLONE_NEWCGROUP);assert os.readlink('/proc/self/ns/cgroup')!=sys.argv[4]
    assert (ROOT/'qa/fixture-id').read_text()==token and (ROOT/'etc/machine-id').read_text().strip()!=P('/etc/machine-id').read_text().strip()
    # Mount namespace-local API filesystems; never expose the host cgroup tree to PID 1.
    for p,t,opts in [('proc','proc','nosuid,nodev,noexec'),('sys','sysfs','ro,nosuid,nodev,noexec')]:
        d=ROOT/p;d.mkdir(exist_ok=True);call('mount','-t',t,'-o',opts,t,str(d))
    for name in ('proc/sys','proc/sysrq-trigger'):
        f=str(ROOT/name);call('mount','--bind',f,f);call('mount','-o','remount,bind,ro',f);assert os.statvfs(f).f_flag & os.ST_RDONLY
    cg=ROOT/'sys/fs/cgroup';call('mount','-t','cgroup2','-o','nosuid,nodev,noexec','cgroup2',str(cg))
    assert (ROOT/'proc/1/cgroup').read_text().strip()=='0::/' and (cg/'cgroup.procs').read_text().split()==['1'];assert not (cg/'system.slice').exists()
    # A nonrecursive self-bind hides the mounted manager, loader and procfs beneath empty mountpoints.
    original=os.stat('/usr/lib/systemd/systemd');call('mount','--rbind',str(ROOT),str(ROOT));assert os.path.samestat(original,(ROOT/'usr/lib/systemd/systemd').stat()) and os.access(ROOT/'usr/lib/systemd/systemd',os.X_OK);os.chroot(ROOT);os.chdir('/')
    env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LANG':'C','container':'weyai-qa','SYSTEMD_IN_CHROOT':'0','SYSTEMD_GENERATOR_PATH':'/dev/null','SYSTEMD_ENVIRONMENT_GENERATOR_PATH':'/dev/null','SYSTEMD_LOG_TARGET':'console','SYSTEMD_LOG_LEVEL':'warning'}
    os.execve('/usr/lib/systemd/systemd',['/usr/lib/systemd/systemd','--system','--unit=qa.target','--show-status=no'],env)
if __name__=='__main__':main()
