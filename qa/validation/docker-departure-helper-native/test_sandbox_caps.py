"""Offline validation of the helper-native fixture verifier; no Docker API or fixtures started."""
from pathlib import Path
import sys, unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run as scene

class Sandbox(unittest.TestCase):
    caps=('CHOWN','DAC_OVERRIDE','SETUID','SETGID')
    def check(self, additions, expected=None, **changes):
        host=dict(NetworkMode='none',ReadonlyRootfs=True,Privileged=False,PortBindings=None,PublishAllPorts=False,
            CapDrop=['ALL'],CapAdd=additions,LogConfig={'Type':'none'},RestartPolicy={'Name':'no'},
            SecurityOpt=['no-new-privileges:true'],Ulimits=[dict(Name='core',Soft=0,Hard=0)]) | changes
        o=dict(Id='a'*64,Name='/qa',Image='im',HostConfig=host,Config=dict(Labels={scene.KEY:'qa'},Entrypoint=['x'],Cmd=['arg']),Mounts=[],NetworkSettings={'Ports':None})
        scene.owned_config(o,'a'*64,'qa','qa','im','none',['arg'],set(),self.caps if expected is None else expected,['x'])
    def test_exact_docker_rendering_and_requested_names(self):
        self.check(['CAP_'+c for c in reversed(self.caps)]);self.check(list(self.caps))
    def test_missing_extra_or_duplicate_additions_refused(self):
        for args in (self.caps[:-1],self.caps+('SYS_ADMIN',),self.caps+('CHOWN',),self.caps+('CAP_CHOWN',),('CAP_CAP_CHOWN',*self.caps[1:])):
            with self.subTest(args=args),self.assertRaisesRegex(RuntimeError,'container_sandbox'):self.check(list(args))
    def test_helper_still_requires_zero_added_capabilities(self):
        self.check(None,());self.check([],())
        with self.assertRaisesRegex(RuntimeError,'container_sandbox'):self.check(['CAP_CHOWN'],())
    def test_other_sandbox_checks_unchanged(self):
        for override in (dict(CapDrop=[]),dict(Privileged=True),dict(ReadonlyRootfs=False),dict(SecurityOpt=[])):
            with self.subTest(field=list(override)), self.assertRaisesRegex(RuntimeError,'container_sandbox'):self.check(list(self.caps),**override)
if __name__=='__main__': unittest.main()
