"""Bubblewrap lifecycle only. No IM, install, credentials, browser or shared service."""
import os,json,socket,sys,subprocess,unittest,time
from pathlib import Path
from contextlib import ExitStack
ROOT=Path(__file__).resolve().parents[3];HERE=Path(__file__).resolve().parent

def ids(pid):
    todo=[pid];seen={}
    while todo:
        k=todo.pop();p=Path('/proc')/str(k);s=(p/'stat').read_text().rsplit(')',1)[1].split();seen[k]=(s[19],(p/'comm').read_text().strip());todo+=list(map(int,(p/'task'/str(k)/'children').read_text().split()))
    return seen

def private():
    assert os.getpid()==1 and os.geteuid()==0;sys.path.insert(0,str(ROOT/'de-client/service'));import tenant_group_launch as a
    code="import socket,sys,json; sys.stdin.buffer.read(); s=socket.socket(fileno=1);s.sendall(b'ready');s.recv(1)"
    with a.owns_children(),ExitStack() as stack:
        left,right=socket.socketpair();stack.callback(left.close);stack.callback(right.close);cmd=['/usr/bin/bwrap','--die-with-parent','--unshare-pid','--unshare-ipc','--new-session','--ro-bind','/usr','/usr','--symlink','usr/lib','/lib','--symlink','usr/lib64','/lib64','--dev','/dev','--proc','/proc','--','/usr/bin/setpriv','--reuid=65534','--regid=65534','--clear-groups','--no-new-privs','--','/usr/bin/python3','-IBc',code];p=a.start(stack,cmd,{},stdout=right);right.close();stack.callback(a.close_reader,left,p);left.settimeout(5);assert left.recv(5)==b'ready';before=ids(p.pid)
    residual=[]
    for k,(start,name) in before.items():
        path=Path(f'/proc/{k}/stat')
        if path.exists():
            row=path.read_text().rsplit(')',1)[1].split()
            if row[19]==start:residual.append(dict(name=name,state=row[0],parent_is_private_init=row[1]=='1'))
    print(json.dumps(dict(wrapper_exit=p.returncode,count_before=len(before),residual=residual)));return 0
class Tree(unittest.TestCase):
    def test_bwrap_reader_no_orphan_under_private_pid_one(self):
        sys.path.insert(0,str(ROOT/'qa/verification'));import ledger
        k='tenant.group-launch-tree.v1';fp,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[k]);dest=ledger.RUNS/k/fp;self.assertTrue((dest/'start.json').is_file() and not (dest/'result.json').exists());r=subprocess.run(['wsl.exe','-d','Ubuntu-22.04','-u','root','--cd',str(ROOT),'--exec','/usr/bin/unshare','--mount','--propagation','private','--pid','--fork','--kill-child','--mount-proc','--net','--','/usr/bin/python3','-IB',Path(__file__).resolve().relative_to(ROOT).as_posix(),'--private'],capture_output=True,timeout=20);self.assertEqual(r.returncode,0);d=json.loads(r.stdout);ledger.dump(dest/'tree.json',d);self.assertEqual(d['wrapper_exit'],0);self.assertEqual(d['residual'],[])
if __name__=='__main__':
    if sys.argv[1:]==['--private']:sys.exit(private())
    unittest.main()
