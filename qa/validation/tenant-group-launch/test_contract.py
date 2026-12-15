import json,os,socket,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-client/service'))
class Launch(unittest.TestCase):
    def setUp(self):
        import tenant_group_launch as launch
        self.launch=launch;self.reg=dict(target=dict(tenant='tenant',workspace='im',employee='emp',host='seat',instance='inst'),revision=3,digest='d'*64,public='e'*64,computer='device',user='worker',room='dm',im_base='http://127.0.0.1:17000',model_base='http://127.0.0.1:17001/v1');self.extra=dict(format='de-group-console-launch/1',registration_sha256=launch.sha(self.reg),assignment='assignment',console_user='operator',db='/var/lib/group-console/control.sqlite',netns='net:[1234]',boot_id='11111111-1111-1111-1111-111111111111')
    def parts(self):return self.launch.frames('tenant','emp',self.reg,self.extra,'net:[1234]',self.extra['boot_id'])
    def test_only_public_binding_to_console_no_endpoint_or_token(self):
        boot,public=self.parts();self.assertEqual(set(public),{'target','digest','revision','public','computer','assignment'});self.assertEqual(set(boot),{'target','digest','revision','public','computer','im_base'});self.assertNotIn('model_base',boot);self.assertEqual(public['assignment'],'assignment')
    def test_changed_registration_boot_namespace_or_employee_refused(self):
        for org,emp,ns,bid in [('other','emp','net:[1234]',self.extra['boot_id']),('tenant','other','net:[1234]',self.extra['boot_id']),('tenant','emp','net:[9]',self.extra['boot_id']),('tenant','emp','net:[1234]','11111111-1111-1111-1111-111111111110')]:
            with self.assertRaises(ValueError):self.launch.frames(org,emp,self.reg,self.extra,ns,bid)
        self.reg['computer']='changed';
        with self.assertRaises(ValueError):self.parts()
    def test_reject_shared_account_unapproved_fields_or_endpoint(self):
        for field,value in [('console_user','worker'),('command','other'),('assignment','')]:
            with self.assertRaises(ValueError):self.launch.frames('tenant','emp',self.reg,self.extra|{field:value},'net:[1234]',self.extra['boot_id'])
        self.reg['im_base']='https://outside.invalid';self.extra['registration_sha256']=self.launch.sha(self.reg)
        with self.assertRaises(ValueError):self.parts()
    def test_readiness_requires_exact_active_slot_digest_before_console(self):
        _,p=self.parts()
        for value in [dict(format='de-membership-ready/1',digest='f'*64),dict(format='de-membership-ready/1',digest=p['digest'],token='sensitive')]:
            a,b=socket.socketpair()
            with a,b,self.assertRaises(ValueError):b.sendall(json.dumps(value).encode()+b'\n');self.launch.ready(a,p)
        a,b=socket.socketpair()
        with a,b:b.sendall(json.dumps(dict(format='de-membership-ready/1',digest=p['digest'])).encode()+b'\n');self.launch.ready(a,p)
if __name__=='__main__':
    if sys.platform=='win32':
        import subprocess
        sys.exit(subprocess.run(['wsl.exe','-d','Ubuntu-22.04','-u','miracle','--cd',str(ROOT),'--exec','/usr/bin/python3','-IB',Path(__file__).resolve().relative_to(ROOT).as_posix(),*sys.argv[1:]],timeout=30).returncode)
    unittest.main()
