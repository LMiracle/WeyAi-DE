from pathlib import Path
from contextlib import closing
import hashlib,sqlite3,sys,tempfile,unittest
ROOT=Path(__file__).resolve().parents[3];sys.path[:0]=[str(ROOT/'de-server/release'),str(ROOT/'de-server/lifecycle')];import target_scope_guard as g,local_trial_host as h,program_trial as trial
H=lambda t:hashlib.sha256(t.encode()).hexdigest();P=H('registration');S=H('approved');D='decision-1'
class Fence(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name);self.req=dict(format='de-local-scoped-launch/1',registration=P,decision=D,action='candidate',scope_sha256=S);self.obs=dict(format='de-retained-scope/1',registration_sha256=P,scope_sha256=S,count=2,activation_allowed=False)
    def test_fixed_shape_and_both_roles(self):
        for role in ('previous','candidate'):self.assertEqual(h.action(self.req|dict(action=role),P,D),role)
    def test_malformed_or_unbound_frames(self):
        for delta in [dict(action='readback'),dict(scope_sha256='wrong'),dict(registration=H('other')),dict(decision='other'),dict(path='file')]:self.assertRaises(h.Refused,h.action,self.req|delta,P,D)
    def test_verified_mismatch_records_exact_denial(self):
        self.obs['scope_sha256']=H('new');proof=g.compare(self.req,self.obs);self.assertTrue(g.denial(proof,self.req));self.assertFalse(proof['started']);self.assertNotEqual(proof['observed_scope'],S)
    def test_match_allows_and_uncertain_never_becomes_denial(self):
        self.assertIsNone(g.compare(self.req,self.obs));self.assertRaises(ValueError,g.compare,self.req,self.obs|dict(count=True));self.assertRaises(ValueError,g.compare,self.req,self.obs|dict(registration_sha256='f'*64))
    def test_spliced_denial_not_accepted(self):
        proof=g.compare(self.req,self.obs|dict(scope_sha256=H('new')));self.assertFalse(g.denial(proof,self.req|dict(decision='other')));self.assertFalse(g.denial(proof|dict(started=0),self.req));self.assertFalse(g.denial(proof|dict(observed_scope=S),self.req))
    def test_sqlite_writer_fence_keeps_readers_and_releases_on_error(self):
        paths=[self.root/n for n in ('auth.db','seat.db','work.db')]
        for p in paths:
            with closing(sqlite3.connect(p)) as c,c:c.execute('CREATE TABLE data(v INTEGER)');c.execute('INSERT INTO data VALUES(1)')
        with self.assertRaisesRegex(RuntimeError,'end'):
            with g.writer_fence(paths):
                for p in paths:
                    with closing(sqlite3.connect(p,timeout=0)) as c:
                        self.assertEqual(c.execute('SELECT v FROM data').fetchone(),(1,));self.assertRaises(sqlite3.OperationalError,c.execute,'BEGIN IMMEDIATE')
                raise RuntimeError('end')
        for p in paths:
            with closing(sqlite3.connect(p,timeout=0)) as c:c.execute('BEGIN IMMEDIATE');c.rollback()
    def test_target_decline_is_not_a_failed_or_unknown_program(self):
        slots=trial.Slots(self.root,{k:dict(version=v,sha256=H(k)) for k,v in [('candidate','1.2.3'),('previous','1.0.0')]});slots.prepare();calls=[];p=g.compare(self.req,self.obs|dict(scope_sha256=H('new')))
        def declined(role,pin):calls.append(role);raise trial.TargetScopeDeclined(p)
        r=slots.exercise(declined);self.assertEqual((calls,r['phase'],r['observations']),(['candidate'],'target_scope_changed',[p]));self.assertFalse(r['activation_allowed']);self.assertRaises(trial.Refused,slots.exercise,declined)
    def test_target_rejects_legacy_launch_on_v2(self):
        from unittest.mock import Mock,patch
        o=object.__new__(h.Host);o.r={'format':'de-local-observer/2','decision':D};o.pin=h.key(o.r);o.root=self.root;o.launch=Mock();o.program=Mock();o.verify_installed=Mock()
        with patch.object(h,'admin_json',return_value=o.r),self.assertRaises(h.Refused):o.dispatch({'format':'de-local-observe/1','registration':o.pin,'decision':D,'action':'candidate'})
        o.launch.assert_not_called()
    def test_matching_pin_uses_fenced_candidate_path(self):
        from unittest.mock import patch
        import local_trial_readback as rb
        # Fixed isolated target process seam: fake only the actual subprocess, not the scope
        # comparison, host claim transaction or witness validation. Native test covers the denial.
        from types import SimpleNamespace
        import os
        o=object.__new__(h.Host);o.root=self.root;o.r={'format':'de-local-observer/2','decision':D,'uid':61124,'programs':{'candidate':dict(version='1.2.3',sha256=H('exe'))}};o.pin=P;o.history=self.root/'observations.sqlite';exe=self.root/'bin';exe.write_bytes(b'fixture');o.program=lambda role:{h.EXE:exe};o.verify_installed=lambda:None;o.sandbox=lambda:[];o.drop=lambda:[];o.helper=lambda name:str(self.root/name);snapshot=self.obs;witness=o.r['programs']['candidate']|dict(slot='candidate',started=True,ready=True,exit_code=0);profile=self.root/'candidate'/'probe-profile.json';profile.parent.mkdir();profile.write_text('{}');o.invoke=lambda *args:dict(witness=witness,device=exe.stat().st_dev,inode=exe.stat().st_ino,live='/programs/candidate/'+h.EXE,uid=61124,sdk={'name':'deepseek-harness-sdk-runtime'},reason='ready')
        with patch.object(rb,'scope_seal',return_value=snapshot),patch.object(h,'admin_json',return_value=h.profile_template()),patch.object(h,'protected'),patch.object(h.os,'chown',create=True):
            self.assertEqual(o.launch('candidate',self.req),witness)
            with self.assertRaises(h.Refused):o.launch('candidate',self.req)
        with closing(sqlite3.connect(o.history)) as db:self.assertEqual(db.execute('SELECT count(*) FROM claims').fetchone(),(1,))
if __name__=='__main__':unittest.main()
