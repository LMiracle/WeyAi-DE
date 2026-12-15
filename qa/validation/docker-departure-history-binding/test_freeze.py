"""Private pre-stop manifest builder; only real signature checks, no actuator."""
from pathlib import Path
from copy import deepcopy
import json,sys,unittest
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE))
import test_history as setup
fx,c=setup.fx,setup.c

class Freeze(unittest.TestCase):
    def setUp(self):
        case=setup.History('test_positive_requires_fresh_member_and_sql_not_just_status');case.setUp();self.addCleanup(case.doCleanups);self.f=case.f
        self.leaf=json.loads(self.f.fence_evidence);self.leaf.pop('pre_stop_history_sha256');self.leaf['format']='de-docker-cleanup-fence/1';self.action=fx.signed('ticket',self.f.ticket,fx.ORIGIN)
        self.request=self.f.ticket|dict(format='de-docker-retire-inspect/1');self.inspection=fx.signed('ticket',self.request,fx.ORIGIN)
        self.sql=dict(workspace=self.f.dep['workspace'],employee=self.f.dep['employee'],owner=self.f.grant['owner'],room=self.f.dep['room'],rows=deepcopy(self.f.history_rows))
    def freeze(self):return c.freeze_history_manifest(fx.raw(self.leaf),self.f.before_history,self.sql,action_frame=self.action,inspection_frame=self.inspection,trust=self.f.trust())
    def test_verified_pre_stop_manifest_has_expected_signed_leaf_bytes(self):
        raw=self.freeze();self.assertEqual(raw,self.f.fence_evidence);self.assertNotIn(b'question',raw);self.assertNotIn(b'owner',raw);self.assertNotIn(b'signature',raw)
    def test_other_request_and_action_as_inspection_ticket_refused(self):
        for frame in (self.action,fx.signed('ticket',self.request|dict(request_id='e'*32),fx.ORIGIN),fx.signed('ticket',self.request,fx.EXECUTOR)):
            self.inspection=frame
            with self.assertRaises(c.Problem):self.freeze()
    def test_bad_room_sql_or_modified_message_refused(self):
        self.sql['room']='other'
        with self.assertRaises(c.Problem):self.freeze()
        self.sql['room']=self.f.dep['room'];self.sql['rows'][0][4]='f'*64
        with self.assertRaises(c.Problem):self.freeze()
    def test_different_grant_output_scope_or_truthy_count_refused(self):
        b=json.loads(self.f.before_history)
        for patch in (dict(request_id='7'*32),dict(grant_id='0'*32),dict(snapshot_sha256='4'*64),dict(quoted_messages=True)):
            self.f.before_history=fx.raw(b|patch)
            with self.assertRaises(c.Problem):self.freeze()
    def test_no_resigning_a_different_cleanup_scope(self):
        self.leaf['engine_id']='other-engine'
        with self.assertRaises(c.Problem):self.freeze()
if __name__=='__main__':unittest.main()
