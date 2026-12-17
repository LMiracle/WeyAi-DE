"""Run in the Linux worker under the same first Landlock layer as DSH."""
import os,subprocess,socket,sys
from pathlib import Path
sys.path.insert(0,'/app/runtime16')
from importlib import import_module
enter=import_module('sandbox16').enter
home=Path('/tmp/session'); work=Path('/data/employee/files')
home.mkdir();work.mkdir(parents=True);os.chdir(work)
(home/'private').write_text('synthetic')
(work/'alias').symlink_to(home/'private')
(work/'data').write_text('a 4\nb 7\na 3\n')
listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen()
port=listener.getsockname()[1]
with socket.create_connection(listener.getsockname()) as control:listener.accept()[0].close()
enter(home,work)
def run(script,ok):
    p=subprocess.run(['bash','-c',script],env=dict(PATH='/opt/de-shell:/bin',HOME=str(home),SYNTHETIC='private'),capture_output=True,text=True,timeout=10)
    assert (p.returncode==0)==ok,(script,p.returncode,p.stderr[:200])
    return p.stdout
assert run("awk '{s[$1]+=$2} END{for(k in s)print k,s[k]}' data | sort > out; cat out",True)=='a 7\nb 7\n'
for path in ('/tmp/session/private','alias','/app/runtime16/runtime.lock.json','/usr/bin/python3'):
    run('cat '+path,False)
run('echo bad > /tmp/session/private',False)
run('test -z "$SYNTHETIC"',True)
run('echo hi > /dev/tcp/127.0.0.1/'+str(port),False)
run('/opt/lines/bash -c "cat /tmp/session/private"',False)
assert (home/'private').read_text()=='synthetic'
print('PASS workspace pipeline; sibling, alias, app, interpreter, environment, TCP and nested shell isolated')
