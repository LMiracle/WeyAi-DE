from pathlib import Path
from tempfile import TemporaryDirectory
import copy,hashlib,sys,unittest
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/release'));from control import Control
from ledger import Ledger,Principal,Refused,key
H=lambda s:hashlib.sha256(s.encode()).hexdigest();V=Principal('A','member','viewer');P=Principal('A','a','publisher');D=Principal('A','b','deployer')
class Upgrade(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.ledger=Ledger(Path(tmp.name)/'release.db');self.t=dict(tenant='A',employee='sales',host='h',instance='i',im='dm');self.bind='docker-local:'+H('target');self.ledger.enroll(self.t,self.bind);self.old=dict(version='0.1.0~pilot1-1',sha256=H('old'),worker=H('w1'));self.new=dict(version='0.1.0~pilot1-2',sha256=H('new'),worker=H('w2'));self.body=dict(format='de-employee-package-upgrade/1',decision='pilot-1',target=self.t,binding=self.bind,workspace='ws',computer='pc',profile=H('profile'),storage=H('state/db/package-root'),anchor=H('archive'),old=self.old,candidate=self.new,old_process='122:987');self.events=[];self.state='old';self.fault=None;self.receipt=False;self.boots=0;self.mount()
    def mount(self):
        self.c=Control(self.ledger,None,None);self.c.configure_employee_upgrade(self.body,self);self.tag=key(self.body)
    def inspect(self):
        self.events.append('read');p={'old':self.old,'stopped':self.old,'installed':self.new,'new':self.new}[self.state];return {k:self.body[k] for k in ('target','binding','workspace','computer','profile','storage','anchor')}|dict(package=p,process={'old':'122:987','new':'123:999'}.get(self.state),online=self.state in ('old','new'),readable=self.state=='new')
    def stop_old(self):self.events.append('stop');self.state='stopped';self.maybe('stop')
    def install_pinned(self):self.events.append('install');self.state='installed';self.maybe('install')
    def start_candidate(self):self.events.append('start');self.boots+=1;self.state='new';self.maybe('start')
    def maybe(self,k):
        if self.fault==k:raise OSError('unknown')
    def act(self,who,op,tag=None):return self.c.action(who,'sales','upgrade-'+op,tag)
    def approve(self):return self.act(P,'approve',self.tag)
    def writes(self):return [x for x in self.events if x!='read']
    def test_approved_three_effects_with_readbacks_and_cold_replay(self):
        self.approve();r=self.act(D,'deploy',self.tag);self.assertEqual(r['phase'],'verified');self.assertTrue(r['receipt']['readable']);self.mount();self.assertEqual(self.act(D,'deploy',self.tag),r);self.assertEqual(self.writes(),['stop','install','start'])
    def test_roles_tenant_digest_and_explicit_registration(self):
        for p,op,d,code in [(Principal('B','someone','deployer'),'deploy',self.tag,'NOT_FOUND'),(V,'approve',self.tag,'FORBIDDEN'),(D,'deploy',self.tag,'NOT_APPROVED'),(P,'approve',H('stale'),'STALE')]:self.assertRaisesRegex(Refused,code,self.act,p,op,d)
        self.approve();self.assertRaisesRegex(Refused,'SEPARATE_ROLES',self.act,Principal('A','a','deployer'),'deploy',self.tag);self.assertFalse(self.writes())
    def test_old_stop_ack_lost_never_installs(self):
        self.approve();self.fault='stop';self.assertRaisesRegex(Refused,'UPGRADE_UNCONFIRMED',self.act,D,'deploy',self.tag);self.mount();self.assertRaisesRegex(Refused,'UPGRADE_UNCONFIRMED',self.act,D,'reconcile',self.tag);self.assertEqual(self.writes(),['stop'])
    def test_install_ack_lost_never_starts(self):
        self.approve();self.fault='install';self.assertRaisesRegex(Refused,'UPGRADE_UNCONFIRMED',self.act,D,'deploy',self.tag);self.assertRaisesRegex(Refused,'UPGRADE_UNCONFIRMED',self.act,D,'deploy',self.tag);self.assertEqual(self.writes(),['stop','install'])
    def test_cold_reconcile_after_lost_start_only_reads(self):
        self.approve();self.fault='start';self.assertRaisesRegex(Refused,'UPGRADE_UNCONFIRMED',self.act,D,'deploy',self.tag);self.mount();self.assertRaisesRegex(Refused,'FORBIDDEN',self.act,Principal('A','c','deployer'),'reconcile',self.tag);r=self.act(D,'reconcile',self.tag);self.assertEqual(r['phase'],'verified');self.assertEqual(self.boots,1)
    def test_stale_owner_or_nonstopped_target_prevents_next_effect(self):
        self.approve();self.stop_old=lambda:self.events.append('stop');self.assertRaisesRegex(Refused,'UPGRADE_UNCONFIRMED',self.act,D,'deploy',self.tag);self.assertEqual(self.writes(),['stop'])
    def test_changed_workspace_not_reported_as_verified(self):
        self.approve();original=self.inspect
        def inspect():return original()|({'storage':H('another')} if self.state=='new' else {})
        self.inspect=inspect;self.assertRaisesRegex(Refused,'UPGRADE_UNCONFIRMED',self.act,D,'deploy',self.tag);self.assertEqual(self.act(V,'review')['phase'],'start_reserved');self.assertIsNone(self.act(V,'review')['receipt'])
    def test_unresolved_decision_blocks_replacement_and_rebind(self):
        self.approve();self.assertRaises(Refused,self.c.configure_employee_upgrade,self.body|dict(anchor=H('altered')),self);self.assertRaises(Refused,self.c.configure_employee_upgrade,self.body|dict(decision='next'),self);self.assertFalse(self.writes())
if __name__=='__main__':unittest.main()
