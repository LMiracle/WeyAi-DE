"""New read-only inspection domain. Synthetic only; no network or Docker in this gate."""
from pathlib import Path
from unittest import TestCase,main,mock
import hashlib,json,sys,time
ROOT=Path(__file__).resolve().parents[3];sys.path[:0]=[str(ROOT/'deploy/docker-departure-helper'),str(ROOT/'de-client/service')]
import retire_im as h
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

class Inspect(TestCase):
    def setUp(self):
        self.key=Ed25519PrivateKey.generate();self.deploy=dict(tenant='org',workspace='ws',employee='sales',instance='inst',host='node',revision=1,digest='a'*64,computer='dev',room='dm');self.snap=dict(deployment=self.deploy,container_id='2'*64,image_id='sha256:'+'3'*64,resources_sha256='4'*64,generation='5'*32);self.grant=dict(manager='manager',owner='owner',grant_id='6'*32,snapshot_sha256=h.checked_snapshot(self.snap),public=self.key.public_key().public_bytes_raw().hex());self.now=int(time.time());self.ticket=dict(format='de-docker-retire-inspect/1',snapshot=self.snap,request_id='7'*32,grant_id=self.grant['grant_id'],expires=self.now+60);self.binding=dict(target={k:self.deploy[k] for k in h.TARGET},**{k:self.deploy[k] for k in ('revision','digest','computer','room')});self.manage='M'*43;self.member='U'*43
    def sign(self,t):return dict(ticket=t,signature=self.key.sign(h.canon(t)).hex())
    def test_inspection_signature_cannot_authorize_execute_or_status(self):
        f=self.sign(self.ticket);self.assertEqual(h.verify_ticket(f,self.grant,'inspect-native',self.now),self.ticket)
        for mode,fmt in [('execute',h.ACTION),('status',h.STATUS)]:
            with self.assertRaises(h.Refusal):h.verify_ticket(f,self.grant,mode,self.now)
            with self.assertRaises(h.Refusal):h.verify_ticket(self.sign(self.ticket|dict(format=fmt)),self.grant,'inspect-native',self.now)
    def test_method_path_and_principal_are_restricted_before_transport(self):
        p=h.NativeInspection(self.binding,self.grant,self.ticket,self.manage,self.member)
        with mock.patch.object(h.CumoraDeparture,'_request',return_value={'ok':True}) as wire:
            for method,path,token in [('DELETE','/api/computers/dev',self.manage),('GET','/api/computers',self.member),('GET','/api/conversations/other/messages?limit=100',self.member),('GET','/api/conversations/dm/messages?limit=100&before=0',self.member),('GET','/api/runtime',self.manage)]:
                with self.subTest(path=path),self.assertRaises(h.Refusal):p._request(method,path,token,'HTTP')
            wire.assert_not_called();p._request('GET','/api/conversations/dm/messages?limit=100&before=12',self.member,'HTTP');self.assertEqual(wire.call_count,1)
    def test_exact_membership_and_history_digest_with_quote(self):
        p=h.NativeInspection(self.binding,self.grant,self.ticket,self.manage,self.member);self.assertFalse(hasattr(p,'journal'));d=hashlib.sha256;body='你好';other='收到';p._history=mock.Mock(return_value={'r':(2,'sales','text',d(other.encode()).digest(),('q',1,'owner','text',d(body.encode()).digest())),'q':(1,'owner','text',d(body.encode()).digest(),None)});p._recipient_room=mock.Mock();p._assignment=mock.Mock();p._live_device=mock.Mock()
        with mock.patch.object(h.CumoraDeparture,'_principal',side_effect=['manager','owner']):v=p.inspect()
        p._live_device.assert_called_once_with(self.manage);p._assignment.assert_called_once_with(self.member,'owner');p._recipient_room.assert_called_once_with(self.member,'owner');p._history.assert_called_once_with(self.member)
        rows=[['q',1,'owner','text',d(body.encode()).hexdigest(),None],['r',2,'sales','text',d(other.encode()).hexdigest(),['q',1,'owner','text',d(body.encode()).hexdigest()]]];self.assertEqual(v,dict(format='de-docker-native-observation/1',grant_id=self.ticket['grant_id'],request_id=self.ticket['request_id'],snapshot_sha256=self.grant['snapshot_sha256'],messages=2,quoted_messages=1,history_sha256=d(h.canon(rows)).hexdigest()))
        with mock.patch.object(h.CumoraDeparture,'_principal',side_effect=['manager','other-member']),self.assertRaises(h.Refusal):p.inspect()
    def test_expired_or_write_session_rejected_before_native_call(self):
        p=h.NativeInspection(self.binding,self.grant,self.ticket,self.manage,self.member)
        with mock.patch.object(h.CumoraDeparture,'_request') as wire,mock.patch.object(h.time,'time',return_value=self.ticket['expires']):
            with self.assertRaises(h.Refusal):p._request('GET','/api/auth/me',self.manage,'HTTP')
            wire.assert_not_called()
if __name__=='__main__':main(verbosity=2)
