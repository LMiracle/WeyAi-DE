from pathlib import Path
from unittest.mock import Mock,patch
import json,sqlite3,sys,tempfile,time,unittest,uuid
ROOT=Path(__file__).resolve().parents[3];sys.path[:0]=[str(ROOT/'de-server/tenant'),str(ROOT/'de-server/lifecycle')];from employees import Employees
from store import Problem
import lifecycle as L, handoff_console as C
class Console(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);r=Path(tmp.name);self.s=Employees(r/'control.sqlite');self.s.provision('org','测试','A','admin');self.s.grant('org','reader','viewer');self.s.resource('org','owner','human','负责人');
        for k in ('old','new'):self.s.resource('org','host',k,k)
        self.profile=dict(name='销售',owner='human',host='old',groups=[],skills=[],plugins=[],soul='',agent='',rules='',memory='');self.s.save('admin','org','sales',0,self.profile);self.registry=r/'leases';L.init(self.registry);self.src=dict(tenant='org',employee='sales',im='A-sales',host='old',instance='device-old');self.dest=self.src|dict(host='new',instance='device-new');self.now=int(time.time()*1000)+1000;clock=patch.object(L.time,'time_ns',side_effect=lambda:self.now*1000000);clock.start();self.addCleanup(clock.stop);sig=patch.object(L,'ed25519',side_effect=lambda body,**kw:{'body':body,'signature':'aa'*64});sig.start();self.addCleanup(sig.stop);L.control('issue',self.registry,r,100,self.src);self.now+=101;self.peer=Mock();self.assign=str(uuid.uuid4());self.peer.placement.return_value={'device':'device-old','assignment':self.assign};self.c=C.Console(self.s,self.registry,r,'A',self.src,self.dest,self.peer);self.args=('admin','org','sales')
    def preview(self):return self.c.preview(*self.args,{'host':'new'})
    def denied(self,fn,code):
        with self.assertRaises(Problem) as cm:fn()
        self.assertEqual(cm.exception.code,code)
    def test_preview_side_effects_and_payload(self):
        p=self.preview();self.assertEqual(p['state'],'preview');self.assertEqual(p['old_assignment'],self.assign);self.peer.submit.assert_not_called();self.assertNotIn('signature',str(p));self.assertNotIn('session',str(p));self.denied(lambda:self.c.preview(*self.args,{'host':'new','generation':1}),'INVALID_BODY');self.denied(lambda:self.c.preview(*self.args,{'host':'external'}),'HANDOFF_TARGET');self.assertEqual(self.c.overview(*self.args)['history'],[])
    def test_admin_scope_rechecked(self):
        p=self.preview();self.s.grant('org','admin','viewer');self.denied(lambda:self.c.confirm(*self.args,{'id':p['id']}),'FORBIDDEN');self.denied(lambda:self.c.overview('reader','else','sales'),'NOT_FOUND');self.peer.submit.assert_not_called()
    def test_changed_draft_or_source_blocks_confirmation(self):
        p=self.preview();self.s.save(*self.args,1,self.profile|dict(name='新名称'));self.denied(lambda:self.c.confirm(*self.args,{'id':p['id']}),'HANDOFF_CHANGED');q=self.preview();self.peer.placement.return_value={'device':'device-old','assignment':str(uuid.uuid4())};self.denied(lambda:self.c.confirm(*self.args,{'id':q['id']}),'HANDOFF_CHANGED');self.peer.submit.assert_not_called()
    def test_expired_and_disabled_target(self):
        p=self.preview();self.now=p['expires_ms']+1;self.denied(lambda:self.c.confirm(*self.args,{'id':p['id']}),'HANDOFF_EXPIRED');q=self.preview();self.s.resource('org','host','new','new',False);self.denied(lambda:self.c.confirm(*self.args,{'id':q['id']}),'HANDOFF_TARGET');self.peer.submit.assert_not_called()
    def test_cancelled_preview_cannot_confirm(self):
        p=self.preview();self.assertEqual(self.c.cancel(*self.args,{'id':p['id']})['state'],'cancelled');self.denied(lambda:self.c.confirm(*self.args,{'id':p['id']}),'HANDOFF_CHANGED');self.peer.submit.assert_not_called()
    def test_unknown_no_new_confirmation_or_live_claim_on_reload(self):
        p=self.preview();self.peer.submit.return_value=None;self.peer.observe.return_value=None;r=self.c.confirm(*self.args,{'id':p['id']});self.assertEqual(r['state'],'unknown');r=self.c.confirm(*self.args,{'id':p['id']});self.assertEqual(r['state'],'unknown');self.assertEqual(self.peer.submit.call_count,1);self.denied(self.preview,'HANDOFF_PENDING');self.assertEqual(self.c.overview(*self.args)['history'][0]['state'],'unknown');self.peer.observe.assert_not_called();self.assertEqual(self.c.check(*self.args,{'id':p['id']})['state'],'unknown');self.assertEqual(self.peer.submit.call_count,1)
if __name__=='__main__':unittest.main()
