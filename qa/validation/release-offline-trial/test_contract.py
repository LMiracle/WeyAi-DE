import copy,hashlib,json,sqlite3,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/release'));from ledger import Ledger,Principal,Refused,key;from control import Control
H=lambda s:hashlib.sha256(s.encode()).hexdigest();pub=Principal('A','review','publisher');dep=Principal('A','ops','deployer');viewer=Principal('A','member','viewer');EXE='deepseek-harness-sdk-runtime-linux-x64'
class Operator(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name);self.l=Ledger(self.root/'base.db');self.t=dict(tenant='A',employee='sales',host='host',instance='i',im='dm');self.host='docker-local:'+H('host');self.pins={k:dict(version=v,sha256=H(k)) for k,v in [('previous','0.2.2-rc.2'),('candidate','0.2.3-alpha.3')]};self.base=dict(format='de-release/1',target=self.t,binding=self.host,runtime_sha256=H('r'),employee_sha256=H('e'),runtime_manifest=H('rm'),employee_manifest=H('em'),runtime_files={EXE:self.pins['previous']['sha256']},employee_files={'app':H('app')},cli_version=self.pins['previous']['version'],config_approval=H('cfg'),route='sales/chat');self.l.enroll(self.t,self.host);self.basepin=self.l.stage(self.base);self.l.approve(pub,'sales',self.basepin);self.l.reserve(dep,'sales',self.basepin);facts={k:self.base[k] for k in ('target','binding','runtime_sha256','employee_sha256','runtime_manifest','employee_manifest','runtime_files','employee_files','cli_version','config_approval','route')};self.l.record(dep,'sales',self.basepin,facts|dict(release=self.basepin,im_online=None));self.man=dict(decision='unique-test',target={k:v for k,v in self.t.items() if k!='im'}|dict(workspace='ws'),programs=self.pins,profile=H('profile'),memory=H('memory'));self.items=[dict(session='de-'+H(str(i))[:24],message='m'+str(i),row='r'+str(i),file=H('f'+str(i)),log=H('l'+str(i)),bytes=i) for i in (1,2)];self.calls=[];self.mode='normal';self.target=self;self.ctrl=Control(self.l,lambda:self.base,self);self.lane=self.root/'lane';self.lane.mkdir(mode=0o700)
    def identity(self):return self.host
    def probe(self,slot,pin):
        self.calls.append(slot)
        if self.mode=='lost':raise OSError('no receipt')
        ok=slot=='previous' or self.mode=='candidate_ok';return dict(slot=slot,started=True,ready=ok,exit_code=0 if ok else 1,**pin)
    def readback(self,decision):
        self.calls.append('inspect');items=copy.deepcopy(self.items);w=dict(decision=decision,target=self.man['target'],profile=self.man['profile'],memory=self.man['memory'],items=items,read_by=self.pins['previous'],business_ids=[i['row'] for i in items],check='REVOKED',authority_retired=1,seat_retired=1,new_model_calls=0)
        if self.mode=='incomplete':w['items']=items[:1]
        return items,w
    def mount(self):self.ctrl.configure_offline_trial(self.lane,self.basepin,self.man,self.items[0],self);self.d=self.act(viewer,'review')['digest']
    def act(self,p,op,d=None):return self.ctrl.action(p,'sales','offline-'+op,d)
    def test_default_disabled_and_preview_never_probes(self):
        with self.assertRaises(Refused):self.act(pub,'review')
        self.mount();self.assertFalse(self.act(viewer,'review')['activation_allowed']);self.assertEqual(self.calls,[]);self.assertEqual(self.l.view(dep,'sales')['digest'],self.basepin)
    def test_requires_own_approval_and_distinct_operator(self):
        self.mount()
        with self.assertRaisesRegex(Refused,'NOT_APPROVED'):self.act(dep,'deploy',self.d)
        self.act(pub,'approve',self.d)
        with self.assertRaisesRegex(Refused,'SEPARATE_ROLES'):self.act(Principal('A','review','deployer'),'deploy',self.d)
        self.assertFalse(self.calls)
    def test_wrong_role_tenant_digest_no_dispatch(self):
        self.mount()
        for p,op,d in [(viewer,'approve',self.d),(Principal('B','ops','deployer'),'deploy',self.d),(pub,'approve',self.basepin)]:
            with self.assertRaises(Refused):self.act(p,op,d)
        self.assertEqual(self.calls,[])
    def test_cold_reconcile_does_not_relaunch(self):
        self.mount();self.act(pub,'approve',self.d);r=self.act(dep,'deploy',self.d);self.assertEqual(r['phase'],'verified_offline_rollback');self.ctrl=Control(self.l,lambda:self.base,self);self.mount();self.assertEqual(self.act(dep,'deploy',self.d)['phase'],r['phase']);self.assertEqual(self.calls,['candidate','previous','inspect','inspect'])
    def test_lost_start_reconciles_without_second_probe(self):
        self.mount();self.act(pub,'approve',self.d);self.mode='lost';self.assertEqual(self.act(dep,'deploy',self.d)['phase'],'unknown');self.assertEqual(self.act(dep,'deploy',self.d)['phase'],'unknown');self.assertEqual(self.calls,['candidate'])
    def test_data_incomplete_not_confirmed_but_readback_can_recover(self):
        self.mount();self.act(pub,'approve',self.d);self.mode='incomplete';self.assertRaises(Refused,self.act,dep,'deploy',self.d);self.mode='normal';self.assertEqual(self.act(dep,'deploy',self.d)['phase'],'verified_offline_rollback');self.assertEqual(self.calls,['candidate','previous','inspect','inspect'])
    def test_candidate_ready_is_not_install_or_activation(self):
        self.mount();self.act(pub,'approve',self.d);self.mode='candidate_ok';r=self.act(dep,'deploy',self.d);self.assertEqual(r['phase'],'candidate_probe_only');self.assertFalse(r['activation_allowed']);self.assertEqual(self.calls,['candidate'])
    def test_mismatching_baseline_and_target_never_execute(self):
        self.mount();self.act(pub,'approve',self.d);self.host='docker-local:'+H('other');self.assertRaises(Refused,self.act,dep,'deploy',self.d);self.assertEqual(self.calls,[])
    def test_different_lane_cannot_adopt_existing_approval(self):
        self.mount();self.act(pub,'approve',self.d);different=self.root/'other';different.mkdir(mode=0o700);other=Control(self.l,lambda:self.base,self);self.assertRaises(Refused,other.configure_offline_trial,different,self.basepin,self.man,self.items[0],self);self.assertEqual(self.calls,[])
    def test_corrupt_candidate_ready_does_not_confirm_on_reconcile(self):
        self.mount();self.act(pub,'approve',self.d);self.mode='candidate_ok';self.act(dep,'deploy',self.d)
        from contextlib import closing
        with closing(sqlite3.connect(self.lane/'program-trial.sqlite')) as c,c:c.execute("UPDATE trial SET selected='previous',observations='[]' WHERE id=1")
        self.assertRaises(Refused,self.act,dep,'deploy',self.d);self.assertEqual(self.calls,['candidate'])
if __name__=='__main__':unittest.main()
