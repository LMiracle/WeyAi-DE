"""Fixed offline process probe inside one read-only /programs/<role> mount.
No model calls, task submission, service activation, credentials or business storage.
Accept no external command, executable path, provider URL or plugin code.
"""
from hashlib import file_digest,sha256
from pathlib import Path
import json,os,re,socket,subprocess as sp,sys,tempfile,time,traceback
sys.path.insert(0,str(Path(__file__).resolve().parent))
from engine import EXE, SYSTEM, OFF, _Wire


def checked(ok,code):
    if not ok:raise ValueError(code)

def main(role,digest):
    checked(role in ('candidate','previous') and re.fullmatch('[a-f0-9]{64}',digest) and os.getuid()==os.geteuid()!=0 and {x for _,x in socket.if_nameindex()}<={'lo'},'PROBE_SCOPE')
    parent=Path('/programs');active=parent/role;exe=active/EXE
    checked(set(parent.iterdir())=={active} and exe.resolve(strict=True)==exe and os.statvfs(exe).f_flag&os.ST_RDONLY,'MOUNT');
    with exe.open('rb') as f:checked(file_digest(f,'sha256').hexdigest()==digest,'IMAGE_PIN')
    with tempfile.TemporaryDirectory(dir='/tmp',prefix='probe-') as t:
        home=Path(t);env={'HOME':t,'TMPDIR':t,'DSH_HOME':t+'/dsh','PATH':'/usr/bin:/bin','DSH_TELEMETRY_DISABLED':'1'}
        if (active/SYSTEM).is_file():
            link=home/'.cache'/SYSTEM;link.parent.mkdir(parents=True);link.symlink_to(active/SYSTEM);env['NARB_NATIVE_CACHE_DIR']=str(active/'immutable-native')
        opts=dict(env=env,cwd=t,close_fds=True,umask=0o077)
        v=sp.run([str(exe),'--version'],stdin=sp.DEVNULL,capture_output=True,timeout=15,**opts);version=v.stdout.decode('ascii').strip();checked(v.returncode==0 and re.fullmatch(r'[0-9.]+-[a-z]+\.[0-9]+',version),'CLI_VERSION')
        profile=active/'probe-profile.json';ready=False;info=None
        with tempfile.TemporaryFile(dir=t) as err:
            proc=sp.Popen([str(exe),'--profile','sdk-minimal','--patch',str(profile)],stdin=sp.PIPE,stdout=sp.PIPE,stderr=err,bufsize=0,**opts)
            try:
                live=os.readlink(f'/proc/{proc.pid}/exe');st=os.stat(f'/proc/{proc.pid}/exe');checked(live==str(exe) and os.path.samestat(st,exe.stat()),'LIVE_IMAGE')
                if not profile.exists():
                    # The private runner withholds the candidate profile to induce startup failure.
                    # Keep stdin open: a normal server must not exit just because its input closed.
                    checked(role=='candidate','PREVIOUS_PROFILE');rc=proc.wait(timeout=18)
                else:
                    wire=_Wire(proc,time.monotonic()+28,'unused');info=wire.rpc('initialize',{'cwd':t,'provider':'de-probe','model':'offline'}).get('serverInfo');checked(isinstance(info,dict) and info.get('name')=='deepseek-harness-sdk-runtime' and info.get('version'),'SDK_INIT');checked(wire.rpc('shutdown',{})=={},'SDK_SHUTDOWN');proc.stdin.close();rc=proc.wait(timeout=6);ready=True
                err.seek(0);diagnostic=err.read(65536);kind='ready' if ready else ('missing_profile' if b'probe-profile.json' in diagnostic else 'process_exit');return dict(witness=dict(slot=role,version=version,sha256=digest,started=True,exit_code=rc,ready=ready),live=live,device=st.st_dev,inode=st.st_ino,uid=os.geteuid(),sdk=info,reason=kind,stderr_sha256=sha256(diagnostic).hexdigest())
            finally:
                if proc.poll() is None:proc.kill();proc.wait(timeout=5)
                proc.stdout.close();proc.stdin.close()
if __name__=='__main__':
    try:r=main(*sys.argv[1:]);rc=0
    except Exception as e:r={'error':str(e) if re.fullmatch('[A-Z_]{1,45}',str(e)) else type(e).__name__, 'sites':[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(e.__traceback__)[-3:]]};rc=2
    print(json.dumps(r,sort_keys=True));sys.exit(rc)
