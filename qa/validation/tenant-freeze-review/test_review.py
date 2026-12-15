"""Actual HTTP session and SQLite; no remote target, installation or model."""
from pathlib import Path
import sys,unittest,json
HERE=Path(__file__).resolve().parent;sys.path[:0]=[str(HERE.parent/'tenant-profile')];import test_onboarding as fixture

class Review(unittest.TestCase):
    def setUp(self):
        f=self.f=fixture.SingleSession('test_unregistered_has_no_install_or_start');f.setUp();self.addCleanup(f.doCleanups)
    def detail(self):
        status,value=self.f.req(self.f.route);self.assertEqual(status,200);return value
    def test_first_freeze_has_no_fictitious_previous_revision(self):
        v=self.detail()['freeze_review'];self.assertIsNone(v['base']);self.assertEqual(v['revision'],1);self.assertEqual(v['changes'],[])
    def test_diff_compares_previous_frozen_not_previous_draft_and_no_writes(self):
        f=self.f;s=f.s;s.resource('alpha','owner','other','负责人2');s.resource('alpha','skill','weekly','周报');s.save('admin','alpha','emp',1,f.profile|dict(rules='草稿中间值'));s.save('admin','alpha','emp',2,f.profile|dict(owner='other',rules='只读',skills=['weekly']))
        prior=s.path.read_bytes();v=self.detail()['freeze_review'];self.assertEqual(v['base'],{'revision':1,'digest':f.pin});self.assertEqual(v['revision'],3);self.assertEqual({row['field']:(row['before'],row['after']) for row in v['changes']},{'owner':('owner','other'),'rules':('','只读'),'skills':([],['weekly'])});self.assertEqual(s.path.read_bytes(),prior);self.assertFalse(f.p.ops)
        self.assertEqual(f.req(f.route+'/freeze',{'revision':2}),(409,{'error':'REVISION_CHANGED'}));self.assertEqual(f.req(f.route+'/freeze',{'revision':3})[0],200);self.assertEqual(self.detail()['freeze_review'],v)
    def test_viewer_cannot_obtain_history_and_foreign_same_id_not_used(self):
        f=self.f;s=f.s;s.provision('beta','其他企业','otherws','beta-admin');s.resource('beta','host','target','主机');s.resource('beta','owner','owner','负责人');s.save('beta-admin','beta','emp',0,f.profile|dict(rules='beta-only'));s.freeze('beta-admin','beta','emp',1)
        s.save('admin','alpha','emp',1,f.profile|dict(name='新名称'));v=self.detail()['freeze_review'];self.assertEqual(v['base']['digest'],f.pin);self.assertNotIn('beta-only',json.dumps(v));self.assertEqual(f.req('/api/tenants/beta/employees/emp'),(404,{'error':'NOT_FOUND'}));s.grant('alpha','admin','viewer');self.assertNotIn('freeze_review',self.detail())
    def test_tampered_baseline_refuses_read_and_freeze_without_new_candidate(self):
        f=self.f;f.s.save('admin','alpha','emp',1,f.profile|dict(rules='变更'))
        with f.s.tx(True) as db:db.execute("UPDATE candidates SET sha=? WHERE org='alpha' AND id='emp' AND rev=1",('9'*64,))
        for route,body in [(f.route,None),(f.route+'/freeze',{'revision':2})]:self.assertEqual(f.req(route,body),(409,{'error':'CANDIDATE_CHANGED'}))
        with f.s.tx() as db:self.assertEqual(db.execute('SELECT count(*) FROM candidates').fetchone()[0],1)
    def test_every_config_field_including_disabled_old_resource_is_comparable(self):
        f=self.f;s=f.s
        for kind in ('owner','host','group','skill','plugin'):s.resource('alpha',kind,'new-'+kind,'新条目')
        p=dict(name='新员工名',owner='new-owner',host='new-host',groups=['new-group'],skills=['new-skill'],plugins=['new-plugin'],rules='禁止外发',agent='先核对输入',memory='新的种子',soul='新的岗位描述');s.save('admin','alpha','emp',1,p);s.resource('alpha','host','target','旧主机',False)
        v=self.detail()['freeze_review'];self.assertEqual(v['base']['digest'],f.pin);self.assertEqual({x['field']:(x['before'],x['after']) for x in v['changes']},{k:(f.profile[k],p[k]) for k in p});self.assertEqual(f.req(f.route+'/freeze',{'revision':2})[0],200);self.assertFalse(f.p.ops)
    def test_reverted_draft_has_no_effective_changes(self):
        f=self.f;f.s.save('admin','alpha','emp',1,f.profile|dict(name='temporary'));f.s.save('admin','alpha','emp',2,f.profile);self.assertEqual(self.detail()['freeze_review'],dict(revision=3,base=dict(revision=1,digest=f.pin),changes=[]))
if __name__=='__main__':unittest.main()
