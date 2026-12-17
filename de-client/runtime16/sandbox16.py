"""Fail closed on kernels without Landlock ABI 3 (Linux x64 worker)."""
import ctypes,os,sys,re
from pathlib import Path

def enter(home,work,skills=False):
    libc=ctypes.CDLL(None,use_errno=True)
    def check(rc):
        if rc<0:raise OSError(ctypes.get_errno(),'DSH_SANDBOX')
        return rc
    if check(libc.syscall(444,0,0,1))<3:raise RuntimeError('LANDLOCK_ABI')
    mask=(1<<15)-1
    rights=ctypes.c_uint64(mask)
    fd=check(libc.syscall(444,ctypes.byref(rights),8,0))
    def allow(path,bits):
        p=os.open(path,os.O_PATH|os.O_CLOEXEC)
        try:
            rule=(ctypes.c_uint64*2)(bits,p)
            check(libc.syscall(445,fd,1,ctypes.byref(rule),0))
        finally:os.close(p)
    for path in ['/opt/dsh','/opt/lines','/bin','/lib','/lib64','/usr']:
        allow(path,13)
    allow('/opt/de-shell',13)
    for path in ['/etc/passwd','/etc/nsswitch.conf','/dev/urandom','/proc/self/stat','/proc/self/status','/proc/self/maps','/proc/meminfo','/proc/cpuinfo']:
        if Path(path).exists():allow(path,4)
    if skills:
        if skills not in ('/opt/de-skills','/opt/de-sales-v2') and not re.fullmatch(r'/tmp/skill16-[a-z0-9_]{8}',skills):raise ValueError('SKILL_PATH')
        allow(skills,12)
    allow('/dev/null',6)
    for path in (home,work):allow(path,mask & ~((1<<6)|(1<<9)|(1<<10)|(1<<11)|(1<<12)))
    check(libc.prctl(38,1,0,0,0));check(libc.syscall(446,fd,0));os.close(fd)

if __name__=='__main__':
    skills=sys.argv[1]=='--skills'
    if skills:
        sys.argv.pop(1);skills=sys.argv.pop(1)
    enter(os.environ['HOME'],os.getcwd(),skills)
    os.execv(sys.argv[1],sys.argv[1:])
