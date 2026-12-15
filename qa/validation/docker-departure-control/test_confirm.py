"""New Docker confirmation contract only; the target is inert, separately from native retirement."""
import json,sys,threading,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE))
import test_snapshot as fixture
from store import Problem,canon,digest
from tenant_departure import CHECKS,DepartureControl

class InertPeer:
    docker_departure_protocol='de-docker-retire/1'
    def __init__(self,fx):self.fx=fx;self.user='docker:'+fx.t['instance'];self.facts=fx.proof.copy();self.writes=[];self.reads=[];self.problem=False;self.bad=False;self.explicit_checks={k:False for k in CHECKS};self.calls=0;self.on_snapshot=None
    def departure_snapshot(self,t,rev,pin,*,computer,room,expected_public):
        self.calls+=1
        if self.on_snapshot:self.on_snapshot()
        return self.facts.copy()
    def answer(self,ticket):
        return dict(request_id=ticket['request_id'],snapshot_sha256=digest(canon(ticket['snapshot']).encode()),state='departed' if all(self.explicit_checks.values()) else 'pending_reconcile',checks=self.explicit_checks.copy())
    def departure_admission(self,snap):return dict(grant_id='e'*32,snapshot_sha256=digest(canon(snap).encode()))
    def departure_execute(self,ticket,signature):
        self.writes.append((ticket,signature))
        with self.fx.s.tx() as db:
            row=db.execute('SELECT request_id,state FROM departures').fetchone();assert tuple(row)==(ticket['request_id'],'pending_reconcile')
        if self.problem:raise Problem(503,'TARGET_IO')
        return self.answer(ticket)
    def departure_status(self,ticket,signature):
        self.reads.append((ticket,signature));v=self.answer(ticket)
        if self.bad:v['request_id']='0'*32
        return v

class InertReader:
    docker_departure_protocol='de-docker-retire/1'
    def __init__(self,peer):self.peer=peer
    def departure_status(self,ticket,signature):return self.peer.departure_status(ticket,signature)

class Confirm(unittest.TestCase):
    def setUp(self):
        self.f=f=fixture.Snapshot('test_exact_installed_seat_no_writes_or_intent_even_after_new_draft');f.setUp();self.addCleanup(f.doCleanups);self.d=f.d;self.ctl=f.ctl;self.actor='local-operator';self.p=InertPeer(f);ctx=patch('docker_control.make_target',return_value=self.p);ctx.start();self.addCleanup(ctx.stop);self.resolve_reader=lambda _:InertReader(self.p);self.ctl.docker_status_reader=self.resolve_reader;self.snap=f.snap();self.pub=self.d._sign('alpha','enroll')['public'];f.edit('UPDATE profile_targets SET public=?',(self.pub,))
    def confirm(self,snapshot=None,**extra):return self.ctl.retire(self.actor,'alpha','sales',{'confirm':True,'snapshot':self.snap if snapshot is None else snapshot}|extra)
    def status(self):return self.ctl.reconcile_docker(self.actor,'alpha','sales',self.snap)
    def counts(self):
        with self.f.s.tx() as db:return tuple(db.execute('SELECT count(*) FROM '+n).fetchone()[0] for n in ('departures','docker_departure_requests'))
    def test_cancel_unavailable_or_legacy_shape_never_fences(self):
        with self.assertRaisesRegex(Problem,'CONFIRM_REQUIRED'):self.confirm(confirm=False)
        self.p.docker_departure_protocol=None
        with self.assertRaisesRegex(Problem,'DOCKER_DEPARTURE_UNSUPPORTED'):self.confirm()
        with self.assertRaisesRegex(Problem,'DOCKER_DEPARTURE_UNSUPPORTED'):self.ctl.retire(self.actor,'alpha','sales',dict(confirm=True,deployment=self.snap['deployment']))
        self.assertEqual(self.counts(),(0,0));self.assertFalse(self.p.writes)
    def test_changed_container_generation_or_volume_cannot_consume_confirmation(self):
        for k,v in [('container_id','a'*64),('resources_sha256','b'*64),('generation','c'*32)]:
            self.p.facts=self.f.proof|{k:v}
            with self.subTest(field=k),self.assertRaisesRegex(Problem,'DOCKER_DEPARTURE_CHANGED'):self.confirm()
        self.assertEqual(self.counts(),(0,0));self.assertFalse(self.p.writes)
    def test_exact_confirm_signs_pinned_snapshot_once_and_fences_seat(self):
        self.p.explicit_checks=dict.fromkeys(CHECKS,True);v=self.confirm();self.assertEqual(v['state'],'departed');self.assertEqual(v['checks'],self.p.explicit_checks);self.assertEqual(self.confirm(),v);self.assertEqual(self.status(),v);self.assertEqual(self.counts(),(1,1));self.assertEqual(len(self.p.writes),1);self.assertEqual(len(self.p.reads),1);self.assertEqual(self.p.reads[0][0]['format'],'de-docker-retire-status/1');self.assertEqual(self.p.reads[0][0]['request_id'],self.p.writes[0][0]['request_id'])
        ticket,sig=self.p.writes[0];self.assertEqual(ticket['snapshot'],self.snap);self.assertEqual(ticket['format'],'de-docker-retire/1');self.assertRegex(ticket['request_id'],'^[a-f0-9]{32}$');self.assertEqual(sig,self.d._sign('alpha','sign',canon(ticket).encode())['signature']);self.assertEqual(self.f.s.overview(self.actor,'alpha')['employees'][0]['departure_state'],'departed')
        with self.assertRaisesRegex(Problem,'DEPARTURE_FENCED'):self.f.snap()
    def test_unknown_reopen_recovers_same_request_without_second_write(self):
        self.p.problem=True;self.assertEqual(self.confirm()['state'],'pending_reconcile');self.ctl=DepartureControl(self.d,docker_status_reader=self.resolve_reader);self.assertEqual(self.confirm()['state'],'pending_reconcile');self.p.explicit_checks=dict.fromkeys(CHECKS,True);r=self.status();self.assertEqual(r['state'],'departed');self.assertEqual(len(self.p.writes),1);self.assertEqual(len(self.p.reads),1);t,sig=self.p.reads[0];self.assertEqual(t['format'],'de-docker-retire-status/1');self.assertEqual(t['request_id'],self.p.writes[0][0]['request_id']);self.assertEqual(t['snapshot'],self.snap);self.assertEqual(sig,self.d._sign('alpha','sign',canon(t).encode())['signature'])
    def test_late_wrong_request_or_regressing_facts_never_combine(self):
        self.p.explicit_checks['agent_stopped']=True;self.assertEqual(self.confirm()['checks'],self.p.explicit_checks);self.p.bad=True;self.p.explicit_checks=dict.fromkeys(CHECKS,True);self.assertEqual(self.status()['state'],'pending_reconcile');self.p.bad=False;self.p.explicit_checks=dict.fromkeys(CHECKS,False);self.p.explicit_checks['workspace_removed']=True;v=self.status();self.assertEqual([k for k,x in v['checks'].items() if x],['agent_stopped']);self.assertEqual(len(self.p.writes),1)
    def test_permission_or_bound_control_change_during_target_probe_refuses(self):
        self.p.on_snapshot=lambda:self.f.s.grant('alpha',self.actor,'viewer')
        with self.assertRaisesRegex(Problem,'FORBIDDEN'):self.confirm()
        self.assertEqual(self.counts(),(0,0));self.assertFalse(self.p.writes)
    def test_overlap_two_confirmations_only_one_possible_dispatch(self):
        # Hold both calls at the target observation, outside the controller DB lock.
        barrier=threading.Barrier(2);self.p.on_snapshot=lambda:barrier.wait(5);values=[];errors=[]
        def task():
            try:values.append(self.confirm()['state'])
            except BaseException as exc:errors.append(str(exc))
        ths=[threading.Thread(target=task) for _ in range(2)]
        for th in ths:th.start()
        for th in ths:th.join(12)
        self.assertFalse(errors,errors);self.assertEqual(values,['pending_reconcile']*2);self.assertEqual(len(self.p.writes),1);self.assertEqual(self.counts(),(1,1))
    def test_no_status_before_request_and_no_mismatched_confirmation_after(self):
        with self.assertRaisesRegex(Problem,'DEPARTURE_NOT_STARTED'):self.status()
        self.confirm();self.assertEqual(len(self.p.reads),1);original_reads=list(self.p.reads);wrong=dict(self.snap,generation='8'*32)
        with self.assertRaisesRegex(Problem,'DOCKER_DEPARTURE_CHANGED'):self.confirm(wrong)
        with self.assertRaisesRegex(Problem,'DOCKER_DEPARTURE_CHANGED'):self.ctl.reconcile_docker(self.actor,'alpha','sales',wrong)
        self.assertEqual(self.p.reads,original_reads);self.assertEqual(len(self.p.writes),1)
if __name__=='__main__':unittest.main()
