from pathlib import Path
import json,socket,sys,threading,unittest
ROOT=Path(__file__).resolve().parents[3];sys.path[:0]=[str(ROOT/'de-server/tenant'),str(ROOT/'de-client/group')]
from group_control import LocalChannel,read_line
import membership_channel as worker
class Channel(unittest.TestCase):
    def setUp(self):
        self.b=dict(target=dict(tenant='t',employee='e',workspace='w',instance='i',host='h'),digest='c'*64,public='a'*64,revision=1,computer='c',assignment='g');self.s,self.r=socket.socketpair();self.addCleanup(self.r.close);self.addCleanup(self.s.close)
    def test_same_request_must_have_new_nonce_and_failed_read_has_no_record(self):
        seen=[]
        def observe(group):
            seen.append(group)
            if len(seen)==2:raise ValueError('SENSITIVE')
            return {'membership':'confirmed'}
        th=threading.Thread(target=worker.serve,args=(self.r,observe));th.start()
        try:
            c=LocalChannel(self.s,self.b);self.assertEqual(c.check('grp'),{'membership':'confirmed'});self.assertIsNone(c.check('grp'));self.assertEqual(seen,['grp','grp'])
        finally:self.s.close();th.join(3)
        self.assertFalse(th.is_alive())
    def test_replayed_or_uncorrelated_frame_permanently_closes_channel(self):
        def old():
            read_line(self.r,512);self.r.sendall(b'{"nonce":"old","receipt":null}\n')
        th=threading.Thread(target=old);th.start();c=LocalChannel(self.s,self.b)
        with self.assertRaises(ValueError):c.check('grp')
        self.assertFalse(c.ready);th.join(2)
        with self.assertRaises(OSError):c.check('grp')
    def test_client_refuses_unknown_command_before_local_observation(self):
        calls=[];th=threading.Thread(target=worker.serve,args=(self.r,lambda g:calls.append(g)));th.start();self.s.sendall(b'{"group":"foo","nonce":"00000000000000000000000000000000","endpoint":"other"}\n');th.join(2);self.assertFalse(th.is_alive());self.assertEqual(calls,[])
if __name__=='__main__':
    if sys.platform=='win32':
        import subprocess
        raise SystemExit(subprocess.run(['wsl.exe','-d','Ubuntu-22.04','-u','miracle','--cd',str(ROOT),'--exec','/usr/bin/python3','-IB',Path(__file__).resolve().relative_to(ROOT).as_posix(),*sys.argv[1:]],timeout=30).returncode)
    unittest.main()
