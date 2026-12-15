"""Offline checks of acceptance observers only; no Docker or product entry calls."""
from copy import deepcopy
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from observe import EMPTY_MODEL, VOLUME_PROBE, control, exact_snapshot, unchanged
import run


def baseline():
    return dict(server={'counts':{'departures':0},'file_sha256':'unchanged'}, worker={'running':True,'generation':'a'*32},
                relay={'running':True}, volumes={'boot':[1],'pair':[2],'signed':[3],'control':[4],'state':[5]}, model=EMPTY_MODEL.copy(),
                im={'db_now':0,'devices':[{'id':'computer','last_seen_at':0,'revoked_at':None}],'rooms':[{'id':'room','members':['owner','worker']}],
                    'employees':{'sibling':{'departed_at':None,'computer_id':None}},'sibling_fingerprint':'same','messages':0,'native_model_calls':0},
                wire=[['/api/de/employees/A-sales/pair',201],['/api/conversations/direct',201],['/api/computers/heartbeat',200]])


class ObserverTests(unittest.TestCase):
    def test_clock_and_heartbeat_are_only_permitted_variation(self):
        pre=baseline(); post=deepcopy(pre)
        post['im']['db_now']=1
        post['im']['devices'][0]['last_seen_at']=1
        post['wire'].append(['/api/computers/heartbeat',200])
        unchanged(pre,post)

    def test_rejects_heartbeat_regression_and_post(self):
        pre=baseline()
        for suffix in (['/api/computers/heartbeat',409],['/api/conversations/direct',201]):
            with self.subTest(suffix=suffix):
                post=deepcopy(pre); post['wire'].append(suffix)
                with self.assertRaisesRegex(RuntimeError,'UNEXPECTED_NATIVE_WRITE'):
                    unchanged(pre,post)
        post=deepcopy(pre); post['im']['devices'][0]['last_seen_at']=-1
        with self.assertRaisesRegex(RuntimeError,'IM_HEARTBEAT_WENT_BACKWARDS'):
            unchanged(pre,post)

    def test_rejects_server_reservation_even_if_preexisting(self):
        pre=baseline(); post=deepcopy(pre); post['server']['counts']['departures']=1
        with self.assertRaisesRegex(RuntimeError,'SERVER_CHANGED'):
            unchanged(pre,post)
        with self.assertRaisesRegex(RuntimeError,'DEPARTURE_RESERVATION_CREATED'):
            unchanged(post,deepcopy(post))

    def test_rejects_each_volume_and_runtime_change(self):
        pre=baseline()
        for kind in pre['volumes']:
            with self.subTest(volume=kind):
                post=deepcopy(pre); post['volumes'][kind].append(99)
                with self.assertRaisesRegex(RuntimeError,'VOLUMES_CHANGED'):
                    unchanged(pre,post)
        for k,key,value in [('worker','running',False),('worker','generation','b'*32),('relay','running',False),('model','requests',1)]:
            with self.subTest(kind=k,key=key):
                post=deepcopy(pre); post[k][key]=value
                with self.assertRaisesRegex(RuntimeError,k.upper()+'_CHANGED'):
                    unchanged(pre,post)

    def test_rejects_native_side_effects(self):
        pre=baseline()
        for path,value in [(('employees','sibling','computer_id'),'other'),(('rooms',0,'members'),['worker']),
                           (('devices',0,'revoked_at'),'now'),(('messages',),1),(('native_model_calls',),1)]:
            with self.subTest(path=path):
                post=deepcopy(pre); v=post['im']
                for k in path[:-1]:
                    v=v[k]
                v[path[-1]]=value
                with self.assertRaisesRegex(RuntimeError,'IM_PLACEMENT_OR_COUNTS_CHANGED'):
                    unchanged(pre,post)

    def test_exact_public_shape_and_revision_type(self):
        expected=dict(deployment=dict(tenant='org',workspace='ws',employee='emp',host='host',instance='instance',revision=1,
                    digest='a'*64,computer='computer',room='room'),container_id='b'*64,image_id=run.IMAGE,resources_sha256='c'*64,generation='d'*32)
        exact_snapshot(expected,deepcopy(expected))
        changed=[expected|{'credential_present':True},expected|{'container_id':'e'*64},
                 expected|{'deployment':expected['deployment']|{'revision':True}},expected|{'deployment':expected['deployment']|{'host':'new-draft'}}]
        for i,actual in enumerate(changed):
            with self.subTest(case=i), self.assertRaisesRegex(RuntimeError,'PUBLIC_SNAPSHOT_SHAPE_OR_VALUE'):
                exact_snapshot(expected,actual)

    def test_actual_read_only_sqlite_projection(self):
        _,employees,runtime,_,delivery,*_=run.load_runtime()
        scratch=Path(os.environ['LOCALAPPDATA'])/'hermes/cache/scratch'
        self.assertTrue(scratch.is_dir())
        with TemporaryDirectory(dir=scratch,prefix='departure-observer-tests-') as p:
            db=Path(p)/'tenant.sqlite'; s=employees(db); runtime(delivery(s))
            first=control(db); self.assertTrue(all(val==0 for val in first['counts'].values()))
            self.assertEqual(first,control(db)); self.assertEqual([db.name],sorted(f.name for f in db.parent.iterdir()))
            s.provision('org','Offline synthetic','A','local-operator'); second=control(db)
            self.assertNotEqual(first['file_sha256'],second['file_sha256'])
            self.assertEqual(second['facts']['roles'],[['org','local-operator','admin']]); self.assertEqual(second['counts']['departures'],0)
        self.assertFalse(Path(p).exists())

    def test_embedded_reader_syntax(self):
        compile(VOLUME_PROBE,'volume-probe','exec')
        self.assertNotIn('sessions.json\').read_bytes',VOLUME_PROBE)


if __name__=='__main__':
    unittest.main(verbosity=2)
