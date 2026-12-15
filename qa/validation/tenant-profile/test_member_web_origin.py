"""Operator-only member Web relocation: compare-and-set, no employee lifecycle writes."""
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread
import json,sqlite3,subprocess,sys,unittest
HERE=Path(__file__).resolve().parent; ROOT=HERE.parents[2]; sys.path[:0]=[str(HERE),str(ROOT/'de-server/tenant')]
import test_activation as fixture
from runtime_gate import RuntimeGate
from store import Problem
from web import make_server

class MemberWeb(unittest.TestCase):
    def setUp(self):
        f=self.f=fixture.Activation('test_start_once_and_require_independent_presence');f.setUp();self.addCleanup(f.doCleanups)
        self.old='http://127.0.0.1:19001/';self.new='https://members.example.invalid/'
        f.g.register('admin','alpha','emp',f.pin,'comp-fixture','room-fixture',self.old)
    def change(self,**kw):
        args=dict(actor='admin',org='alpha',emp='emp',seen=self.f.pin,computer='comp-fixture',room='room-fixture',previous=self.old,url=self.new)
        return self.f.g.change_member_origin(**(args|kw))
    def records(self):
        with closing(sqlite3.connect(self.f.s.path.as_uri()+'?mode=ro',uri=True)) as db:
            return {k:list(db.execute('SELECT * FROM '+k)) for k in ('runtime_entries','runtime_starts','profile_targets','profile_jobs','candidates')}
    def test_change_only_member_origin_and_observe_new_link_without_new_start(self):
        f=self.f;f.activate();f.peer.pulses=True;before=self.records()
        self.assertEqual(f.g.observe('admin','alpha','emp',seen=f.pin,navigation=True)['url'],self.old)
        self.change();after=self.records();self.assertEqual(after.pop('runtime_entries'),[('alpha','emp',f.pin,'comp-fixture','room-fixture',self.new)])
        before.pop('runtime_entries');self.assertEqual(after,before);self.assertEqual(f.peer.starts,1)
        fresh=RuntimeGate(f.g.d);self.assertEqual(fresh.observe('admin','alpha','emp',seen=f.pin,navigation=True)['url'],self.new)
        f.peer.pulses=False;self.assertFalse(fresh.observe('admin','alpha','emp',seen=f.pin,navigation=True)['chat_available'])
    def test_stale_binding_bad_dest_and_wrong_actor_do_not_write(self):
        base=self.records();f=self.f
        for attrs,code in [({'previous':'https://outdated.invalid'},'MEMBER_ORIGIN_CHANGED'),({'room':'different'},'MEMBER_BINDING_CHANGED'),({'computer':'other'},'MEMBER_BINDING_CHANGED'),({'seen':'0'*64},'FROZEN_VERSION_CHANGED'),({'actor':'viewer'},'FORBIDDEN'),({'org':'beta'},'NOT_FOUND'),({'url':'https://wrong.invalid/?token=abc'},'MEMBER_ORIGIN'),({'url':'http://example.com'},'MEMBER_ORIGIN'),({'url':'https://user@example.com'},'MEMBER_ORIGIN')]:
            with self.subTest(attrs=attrs),self.assertRaisesRegex(Problem,'^'+code+'$'):self.change(**attrs)
        self.assertEqual(self.records(),base)
        self.change()
        with self.assertRaisesRegex(Problem,'MEMBER_ORIGIN_CHANGED'):self.change(url='https://second.invalid')
        with f.s.tx(True) as db:db.execute("INSERT INTO departures VALUES ('alpha','emp','{}','id','admin','pending_reconcile','{}')")
        with self.assertRaisesRegex(Problem,'DEPARTURE_FENCED'):self.change(previous=self.new)
    def test_cli_change_while_same_http_session_and_no_browser_write_route(self):
        f=self.f;f.s.grant('alpha','local-operator','admin');f.peer.pulses=True
        server,grant=make_server(f.s,'admin',0,delivery=f.g.d);th=Thread(target=server.serve_forever,daemon=True);th.start();self.addCleanup(lambda:(server.shutdown(),th.join(4),server.server_close()))
        port=server.server_port;origin=f'http://127.0.0.1:{port}';route='/api/tenants/alpha/employees/emp';chat=route+'/chat/'+f.pin;cookie=''
        def req(path,body=None):
            nonlocal cookie
            with closing(HTTPConnection('127.0.0.1',port,timeout=4)) as c:
                headers={'Origin':origin,'Cookie':cookie,'Content-Type':'application/json'};c.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body),headers);resp=c.getresponse();resp.read();cookie=(resp.getheader('Set-Cookie') or cookie).split(';')[0];return resp.status,resp.getheader('Location')
        self.assertEqual(req('/api/session',{'grant':grant})[0],200);self.assertEqual(req(chat),(303,self.old));saved=cookie
        self.assertEqual(req(route+'/change-member-origin',{'origin':self.new})[0],404)
        p=subprocess.run([sys.executable,'-IB',str(ROOT/'de-server/tenant/manage.py'),'--db',str(f.s.path),'change-member-origin','alpha','emp',f.pin,'comp-fixture','room-fixture','--from-origin',self.old,'--to-origin',self.new],capture_output=True,timeout=5)
        self.assertEqual(p.returncode,0,p.stderr.decode(errors='replace'));self.assertEqual(req(chat),(303,self.new));self.assertEqual(saved,cookie);self.assertEqual(f.peer.starts,0)
        self.assertEqual(req(chat+'?origin=http://localhost'),(404,None))
if __name__=='__main__':unittest.main()
