"""Give only the private guest runtime tmpfs local mount propagation.

systemd v255 prepares LoadCredential mounts in a child mount namespace, then
moves them under /run/credentials for the executor. A fully private /run makes
that move invisible even though the LISTEN_FDS/CREDENTIALS_DIRECTORY env exists.
The surrounding mount namespace, host /run, cgroups and network remain isolated.
"""
import importlib.util,os,re,subprocess,sys
from pathlib import Path
H=Path(__file__).resolve().parent

def main():
    assert __debug__ and len(sys.argv)==5 and os.getpid()==1 and os.geteuid()==0
    scope,parent_mnt,parent_pid,_=sys.argv[1:];assert re.fullmatch('weyai-qa-[0-9a-f]{16}',scope)
    assert os.readlink('/proc/self/ns/mnt')!=parent_mnt and os.readlink('/proc/self/ns/pid')!=parent_pid
    assert Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/'+scope+'.scope' and Path('/tmp/root/qa/fixture-id').read_text()==scope
    where='/tmp/root/run';assert os.stat(where).st_dev!=os.stat('/run').st_dev
    def row():
        rs=[s for s in Path('/proc/self/mountinfo').read_text().splitlines() if s.split()[4]==where];assert len(rs)==1 and ' - tmpfs de-qa-run ' in rs[0];return rs[0].split(' - ',1)[0].split()[6:]
    assert not row();subprocess.run(['mount','--make-shared',where],check=True,timeout=5);assert any(x.startswith('shared:') for x in row())
    spec=importlib.util.spec_from_file_location('guest',H.parent/'systemd-worker/guest.py');g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g);g.main()

if __name__=='__main__':main()
