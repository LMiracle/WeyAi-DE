"""Isolated HTTP contracts for one operator session, no actual employee launch."""
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread
import hashlib,json,sys,tempfile,unittest
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'de-server/tenant'))
from employees import Employees
from runtime_gate import RuntimeGate
from tenant_delivery import Delivery
from store import Problem,canon
from web import make_server

class Receiver:
    user='seatuser'
    def __init__(self):self.ops=[];self.facts=None;self.bad_read=False;self.lost=False
    def call(self,op,target,revision,pin,**kw):
        self.ops.append(op)
        if op=='authorize':return dict(target=target,revision=revision,authorized=pin,public=kw['public'])
        if op=='apply':
            body=kw['body'];p=body['config']['profile'];h=lambda b:hashlib.sha256(b).hexdigest()
            data={file:h(p[k].encode()) for file,k in [('SOUL.md','soul'),('AGENT.md','agent'),('MEMORY.md','memory'),('rules.md','rules')]}
            data.update({'onboarding-config.json':pin,'resources.json':h(canon({k:p[k] for k in ('owner','host','groups','skills','plugins')}).encode())})
            self.facts=dict(target=target,revision=revision,config_sha256=pin,release_sha256=h(canon(body).encode()),files=data,im_online=None);return self.facts
        if op=='inspect':return {} if self.bad_read else self.facts
        if op=='activate':
            if self.lost:raise Problem(503,'TARGET_IO')
            return dict(state='start_requested',digest=pin)
        if op=='presence':return {'im_online':None}
        raise AssertionError(op)

class SingleSession(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);s=self.s=Employees(Path(tmp.name)/'db');s.provision('alpha','企业','team','admin');s.grant('alpha','viewer','viewer');s.resource('alpha','host','target','主机');s.resource('alpha','owner','owner','负责人')
        self.profile=dict(host='target',owner='owner',name='employee',agent='',soul='a',memory='',rules='',groups=[],plugins=[],skills=[])
        s.save('admin','alpha','emp',0,self.profile);self.pin=s.freeze('admin','alpha','emp',1)['digest'];self.p=Receiver();self.d=Delivery(s,self.p);self.g=RuntimeGate(self.d)
        self.route='/api/tenants/alpha/employees/emp';self.srv,grant=make_server(s,'admin',0,delivery=self.d);th=Thread(target=self.srv.serve_forever,daemon=True);th.start();self.addCleanup(lambda:(self.srv.shutdown(),th.join(3),self.srv.server_close()));self.cookie='';self.req('/api/session',dict(grant=grant))
    def req(self,path,body=None):
        port=self.srv.server_port
        with closing(HTTPConnection('127.0.0.1',port,timeout=4)) as c:
            c.request('POST' if body is not None else 'GET',path,None if body is None else json.dumps(body),dict(Origin=f'http://127.0.0.1:{port}',Cookie=self.cookie,**{'Content-Type':'application/json'}));r=c.getresponse();v=json.loads(r.read());self.cookie=(r.getheader('Set-Cookie') or self.cookie).split(';')[0];return r.status,v
    def authorize(self):self.d.authorize('admin','alpha','emp',self.pin)
    def prepare(self,actor='admin',device='d'):self.g.prepare(actor,'alpha','emp',self.pin,device,'room','http://127.0.0.1:18181')
    def send(self):return self.req(self.route+'/onboard',dict(digest=self.pin))
    def test_unregistered_has_no_install_or_start(self):
        self.authorize();self.assertEqual(self.send(),(409,{'error':'STARTER_REGISTRATION_REQUIRED'}));self.assertEqual(self.p.ops,['authorize'])
    def test_operator_prepares_only_approved_immutable_binding(self):
        with self.assertRaisesRegex(Problem,'TARGET_AUTH_REQUIRED'):self.prepare()
        self.authorize()
        with self.assertRaisesRegex(Problem,'FORBIDDEN'):self.prepare('viewer')
        self.prepare();self.prepare()
        with self.assertRaisesRegex(Problem,'RUNTIME_REBIND_REQUIRED'):self.prepare(device='other')
        self.assertEqual(self.req(self.route)[1]['activation'],'prepared');self.assertEqual(self.p.ops,['authorize'])
    def test_one_session_dispatch_order_replay_and_no_false_online(self):
        self.authorize();self.prepare();expected=(202,dict(state='start_requested',digest=self.pin));self.assertEqual(self.send(),expected);self.assertEqual(self.send(),expected)
        self.assertEqual(self.p.ops,['authorize','apply','inspect','activate']);self.assertEqual(self.req(self.route)[1]['delivery']['state'],'config_installed');self.assertFalse(self.req(self.route+'/presence/'+self.pin)[1]['chat_available'])
    def test_inspection_failure_never_starts_or_auto_resubmits(self):
        self.authorize();self.prepare();self.p.bad_read=True;self.assertEqual(self.send()[0],409);self.p.bad_read=False
        self.assertEqual(self.send(),(409,{'error':'INSTALL_RECONCILE_REQUIRED'}));self.assertEqual(self.p.ops,['authorize','apply','inspect'])
    def test_unknown_start_is_not_sent_twice(self):
        self.authorize();self.prepare();self.p.lost=True;self.assertEqual(self.send()[0],503);self.assertEqual(self.send(),(202,dict(state='pending_reconcile',digest=self.pin)));self.assertEqual(self.p.ops.count('activate'),1)
    def test_untrusted_fields_old_version_and_revoked_role_are_denied(self):
        self.authorize();self.prepare()
        self.assertEqual(self.req(self.route+'/onboard',dict(digest=self.pin,computer='other'))[0],400)
        self.assertEqual(self.req(self.route+'/onboard',dict(digest='0'*64))[0],409)
        self.s.grant('alpha','admin','viewer');self.assertEqual(self.send()[0],403);self.assertEqual(self.p.ops,['authorize'])
if __name__=='__main__':unittest.main()
