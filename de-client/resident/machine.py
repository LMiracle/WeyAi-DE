"""Run local employee jobs in an ephemeral WSL namespace. No host bind or network."""
import base64,json,re,subprocess,time

# The untrusted command gets no control pipe, no inherited stdin and no host files.
GUEST = r'''import base64,json,os,subprocess,sys
from pathlib import Path
job=json.load(sys.stdin)
for name,data in job['files'].items():
    p=Path(name);p.parent.mkdir(parents=True,exist_ok=True)
    p.write_bytes(base64.b64decode(data))
with open('/tmp/log','w+b') as stream:
    r=subprocess.run(['/usr/bin/timeout','-k','1','5','/bin/bash','--noprofile','--norc','-e','-o','pipefail','-c',job['script']],stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT)
    stream.seek(0);log=stream.read(1800).decode('utf8','replace')
out={};size=0
if r.returncode==0:
    for p in Path('.').iterdir():
        if str(p) in job['files'] or p.is_dir():continue
        if p.is_symlink() or not p.is_file() or p.stat().st_nlink!=1:raise ValueError('OUTPUT')
        data=p.read_bytes();size+=len(data)
        if len(out)>=24 or size>4000000:raise ValueError('OUTPUT_SIZE')
        out[str(p)]=base64.b64encode(data).decode()
print(json.dumps([r.returncode,log,out]))'''

ARGS='wsl.exe -d Ubuntu-22.04 -u root --exec /usr/bin/timeout -k 1 9 /usr/bin/bwrap --unshare-all --unshare-user --disable-userns --die-with-parent --new-session --uid 65534 --gid 65534 --cap-drop ALL --ro-bind /usr/bin /usr/bin --ro-bind /usr/lib /usr/lib --ro-bind /usr/lib64 /usr/lib64 --ro-bind /usr/bin/mawk /etc/alternatives/awk --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 --dev /dev --size 16777216 --tmpfs /tmp --size 33554432 --tmpfs /work --chdir /work --clearenv --setenv PATH /usr/bin --setenv HOME /work --setenv LANG C.UTF-8 /usr/bin/prlimit --nproc=48 --as=536870912 --fsize=8388608 --cpu=6 -- /usr/bin/python3 -IB -c'.split()

def execute(workspace,script):
    files={};size=0
    for n in workspace.names():
        size+=workspace.check(workspace.path(n)).stat().st_size
        if size>12000000 or len(files)>=512:raise ValueError('WORKSPACE_TOO_LARGE')
        files[n]=base64.b64encode(workspace.read(n)).decode()
    if hasattr(workspace,'runtime'):
        return workspace.runtime.run(script,files)
    proc=subprocess.run([*ARGS,GUEST],input=json.dumps(dict(files=files,script=script)).encode(),
                        capture_output=True,timeout=13)
    if proc.returncode:raise ValueError('MACHINE_FAILED')
    return json.loads(proc.stdout)
