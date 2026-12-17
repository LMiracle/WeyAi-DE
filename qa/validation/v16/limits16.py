"""Linux only: run under Docker memory, CPU, PID and tmpfs limits."""
import os,subprocess,sys
from pathlib import Path
sys.path.insert(0,'/app/runtime16')
from importlib import import_module
enter=import_module('sandbox16').enter
home=Path('/tmp/session'); work=Path('/data/employee/files')
home.mkdir();work.mkdir(parents=True);os.chdir(work)
import signal
enter(home,work)
def run(cmd):
    return subprocess.run(['bash','-c',cmd],env=dict(PATH='/opt/de-shell:/bin',HOME=str(home)),capture_output=True,text=True,timeout=25)
for case,script,reason in [
    ('file',"printf '%1100000s' x > oversized",'File too large'),
    ('fd','exec 70> fd-probe','Bad file descriptor'),
    ('memory',"awk 'BEGIN{for(i=0;i<400000;i++) a[i]=sprintf(\"%0512d\",i)}'",'memory'),
    ('cpu','for ((i=0;i<30000000;i++));do :;done','CPU time limit'),
]:
    p=run(script);print(case,p.returncode,p.stderr[-155:],flush=True)
    if case=='file':assert (p.returncode==-getattr(signal,"SIGXFSZ") or (p.returncode==1 and reason in p.stderr)) and (work/'oversized').stat().st_size==1048576
    elif case=='cpu':assert p.returncode==-getattr(signal,"SIGKILL")
    elif case=='memory':assert p.returncode!=0 and any(k in p.stderr.lower() for k in ('memory','allocate','oom'))
    else:assert p.returncode!=0 and reason in p.stderr
    proof=run('echo healthy > proof; cat proof');assert proof.returncode==0 and proof.stdout=='healthy\n'
print('PASS bounded resource failures and fresh tool calls')
