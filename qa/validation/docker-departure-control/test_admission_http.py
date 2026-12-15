"""Real loopback admin HTTP contract for retirement-specific target permission. No Docker/IM."""
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
import json,sys,threading,unittest
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE));import test_confirm as fx
from store import canon,digest
from web import make_server

class AdmissionHttp(unittest.TestCase):
    def setUp(self):
        case=fx.Confirm('test_exact_confirm_signs_pinned_snapshot_once_and_fences_seat');case.setUp();self.addCleanup(case.doCleanups);self.case=case;self.snap=case.snap;self.peer=case.p
        self.http,grant=make_server(case.f.s,case.actor,0,delivery=case.d,docker_status_reader=getattr(self,'resolve_reader',case.resolve_reader));thread=threading.Thread(target=self.http.serve_forever,daemon=True);thread.start();self.addCleanup(lambda:(self.http.shutdown(),thread.join(3),self.http.server_close()));self.cookie='';self.port=self.http.server_port
        self.assertEqual(self.post('/api/session',dict(grant=grant))[0],200);self.route='/api/tenants/alpha/employees/sales/retire';self.body=dict(confirm=True,snapshot=self.snap)
    def post(self,path,data):
        with closing(HTTPConnection('127.0.0.1',self.port,timeout=7)) as c:
            c.request('POST',path,json.dumps(data),{'Origin':'http://127.0.0.1:'+str(self.port),'Content-Type':'application/json','Cookie':self.cookie});r=c.getresponse();self.cookie=(r.getheader('Set-Cookie') or self.cookie).split(';')[0];return r.status,json.loads(r.read())
    def test_pairing_grant_alone_does_not_allow_retirement(self):
        seen=[]
        def absent(snap):seen.append(snap);return None
        self.peer.departure_admission=absent
        self.assertEqual(self.post(self.route,self.body),(409,{'error':'DOCKER_DEPARTURE_NOT_AUTHORIZED'}));self.assertEqual(seen,[self.snap]);self.assertEqual(self.case.counts(),(0,0));self.assertEqual(self.peer.writes,[])
    def test_foreign_or_extended_grant_ack_refused_before_fence(self):
        for ack in [{'snapshot_sha256':'8'*64,'grant_id':'a'*32},{'snapshot_sha256':digest(canon(self.snap).encode()),'grant_id':'a'*32,'private':'not-for-http'}]:
            self.peer.departure_admission=lambda s:ack
            with self.subTest(shape=list(ack)):self.assertEqual(self.post(self.route,self.body),(409,{'error':'DOCKER_DEPARTURE_NOT_AUTHORIZED'}))
        self.assertEqual(self.case.counts(),(0,0));self.assertFalse(self.peer.writes)
    def test_original_grant_id_is_signed_and_readback_never_reauthorizes(self):
        grant='c'*32;admitted=[]
        def allow(s):admitted.append(1);return {'snapshot_sha256':digest(canon(s).encode()),'grant_id':grant}
        self.peer.departure_admission=allow;self.peer.problem=True
        status,r=self.post(self.route,self.body);self.assertEqual((status,r['state']),(202,'pending_reconcile'));self.assertEqual(self.peer.writes[0][0].get('grant_id'),grant)
        self.peer.departure_admission=lambda s:self.fail('status re-authorized');self.peer.explicit_checks=dict.fromkeys(fx.CHECKS,True);status,r=self.post(self.route+'-check',{'snapshot':self.snap});self.assertEqual((status,r['state']),(200,'departed'));self.assertEqual(self.peer.reads[0][0]['grant_id'],grant);self.assertEqual(admitted,[1]);self.assertEqual(len(self.peer.writes),1)
if __name__=='__main__':unittest.main()
