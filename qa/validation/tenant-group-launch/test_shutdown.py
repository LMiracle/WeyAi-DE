"""Simulate the narrow wrapper-exit race without a database, sandbox or employee."""
import json,os,socket,subprocess,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
class Close(unittest.TestCase):
    def test_reader_wrapper_can_reap_its_child_after_control_peer_closes(self):
        sys.path.insert(0,str(ROOT/'de-client/service'));import tenant_group_launch as app
        # The wrapper has a child; it cannot report a normal clean exit until the child
        # sees socket EOF and it reaps that child. No real credential or business call.
        code="""import os,socket,sys,time
c=os.fork()
if not c:
 s=socket.socket(fileno=0);os.write(1,b'ready\\n');s.recv(1);os._exit(0)
os.waitpid(c,0);time.sleep(.12);sys.exit(0)""";parent,peer=socket.socketpair()
        with parent,peer,subprocess.Popen([sys.executable,'-IBc',code],stdin=peer,stdout=subprocess.PIPE) as p:
            peer.close();self.assertEqual(p.stdout.readline(),b'ready\n');parent.close()
            if hasattr(app,'close_reader'):app.close_reader(parent,p)
            else:app.stop(p)
            self.assertEqual(p.returncode,0,'wrapper was terminated before it could reap and return normally')
if __name__=='__main__':
    if sys.platform=='win32':raise SystemExit(subprocess.run(['wsl.exe','-d','Ubuntu-22.04','-u','miracle','--cd',str(ROOT),'--exec','/usr/bin/python3','-IB',Path(__file__).resolve().relative_to(ROOT).as_posix(),*sys.argv[1:]],timeout=30).returncode)
    unittest.main()
