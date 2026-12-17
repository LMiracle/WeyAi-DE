#!/usr/bin/python3 -IB
"""Second boundary for DSH bash children only. Linux x86-64, never fall back."""
import ctypes as c
import os
import resource
import sys


def check(rc):
    if rc < 0:
        raise OSError(c.get_errno(), 'BASH_BOUNDARY')
    return rc


def restrict_files(lib):
    rights=c.c_uint64((1<<15)-1)
    fd=check(lib.syscall(444,c.byref(rights),8,0))
    def allow(path,bits):
        p=os.open(path,os.O_PATH | os.O_CLOEXEC)
        try:
            rule=(c.c_uint64*2)(bits,p)
            check(lib.syscall(445,fd,1,c.byref(rule),0))
        finally:os.close(p)
    for path in ('/opt/lines/bash','/opt/lines/busybox','/lib/ld-musl-x86_64.so.1','/usr/lib/libncursesw.so.6'):
        allow(path,5)
    allow('/dev/null',6)
    # Read/write ordinary files only. No executable, device, link or directory creation.
    allow('.',sum(1<<i for i in (1,2,3,5,8,14)))
    check(lib.syscall(446,fd,0));os.close(fd)


def restrict_syscalls(lib):
    # Linux amd64 syscall allowlist: stdio, memory, signals, regular file IO,
    # process-local metadata, pipes, fork/exec/wait and clocks. No socket APIs.
    allowed=(0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,
             25,28,32,33,35,39,40,56,57,58,59,60,61,63,72,74,75,77,78,79,80,81,
             82,87,89,95,96,97,98,99,100,102,104,107,108,110,111,115,118,121,124,
             127,130,131,137,138,158,186,202,204,217,218,219,228,229,230,231,257,
             262,263,264,267,269,270,271,273,292,293,302,318,332,334,436,439)
    class Insn(c.Structure):
        _fields_=[('code',c.c_ushort),('yes',c.c_ubyte),('no',c.c_ubyte),('k',c.c_uint32)]
    class Program(c.Structure):
        _fields_=[('length',c.c_ushort),('items',c.POINTER(Insn))]
    rules=[Insn(32,0,0,4),Insn(21,1,0,0xc000003e),Insn(6,0,0,0x80000000),Insn(32,0,0,0)]
    for nr in allowed:
        rules.extend((Insn(21,0,1,nr),Insn(6,0,0,0x7fff0000)))
    rules.append(Insn(6,0,0,0x50001))
    array=(Insn*len(rules))(*rules)
    check(lib.prctl(22,2,c.byref(Program(len(rules),array)),0,0))


if __name__=='__main__':
    if os.uname().machine!='x86_64' or os.getuid()!=10001 or os.getcwd()!='/data/employee/files':
        raise SystemExit('BASH_WORKSPACE_REQUIRED')
    lib=c.CDLL(None,use_errno=True)
    check(lib.prctl(38,1,0,0,0))
    os.closerange(3,resource.getrlimit(resource.RLIMIT_NOFILE)[0])
    for kind,cap in ((resource.RLIMIT_CPU,10),(resource.RLIMIT_AS,134217728),
                     (resource.RLIMIT_FSIZE,1048576),(resource.RLIMIT_NOFILE,64),
                     (resource.RLIMIT_NPROC,96),(resource.RLIMIT_CORE,0)):
        resource.setrlimit(kind,(cap,cap))
    os.umask(0o077)
    restrict_files(lib);restrict_syscalls(lib)
    os.write(2,b'[DE shell: workspace only; network disabled]\n')
    os.execve('/opt/lines/bash',['bash','--noprofile','--norc',*sys.argv[1:]],
              dict(PATH='/bin',HOME=os.getcwd(),TMPDIR=os.getcwd(),LANG='C.UTF-8'))
