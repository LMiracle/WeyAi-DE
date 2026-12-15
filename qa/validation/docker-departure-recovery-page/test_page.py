"""Exercise recovery after reopening a pending departure; never create an employee or operate Docker."""
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
import json,shutil,socket,subprocess,sys,threading,unittest
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];QA=ROOT/'qa/verification';GATE='docker-departure.recovery-page.v1'
sys.path[:0]=[str(HERE.parent/'docker-departure-control'),str(QA)]
import test_confirm as fixture
from store import canon
from web import make_server
import ledger

class RecoveryPage(unittest.TestCase):
    def setUp(self):
        self.f=f=fixture.Confirm('test_unknown_reopen_recovers_same_request_without_second_write');f.setUp();self.addCleanup(f.doCleanups);f.p.problem=True
        self.assertEqual(f.confirm()['state'],'pending_reconcile');self.ticket=f.p.writes[0][0];self.assertEqual(f.counts(),(1,1));f.p.explicit_checks=dict.fromkeys(fixture.CHECKS,True)
        self.assertFalse(f.p.reads);self.http,self.grant=make_server(f.f.s,f.actor,0,delivery=f.d,docker_status_reader=f.resolve_reader);self.port=self.http.server_port;th=threading.Thread(target=self.http.serve_forever,daemon=True);th.start();self.addCleanup(lambda:(self.http.shutdown(),th.join(4),self.http.server_close()));self.route='/api/tenants/alpha/employees/sales';self.cookie=''
    def request(self,route,b=None):
        with closing(HTTPConnection('127.0.0.1',self.port,timeout=6)) as c:
            c.request('GET' if b is None else 'POST',route,None if b is None else json.dumps(b),{'Origin':'http://127.0.0.1:'+str(self.port),'Content-Type':'application/json','Cookie':self.cookie});v=c.getresponse();self.cookie=(v.getheader('Set-Cookie') or self.cookie).split(';')[0];return v.status,json.loads(v.read())
    def test_browser_refresh_then_check_queries_original_request_only(self):
        sig,_=ledger.fingerprint(ledger.load(QA/'gates.json')[GATE]);dest=QA/'runs'/GATE/sig;self.assertTrue((dest/'start.json').is_file() and not (dest/'result.json').exists());tmp=self.f.f.db.parent;port=self.port;proof={'scope':'actual browser, HTTP and control SQLite; execution and status target synthetic','original_request':self.ticket['request_id']}
        def finish():
            proof['temporary_store_removed']=not tmp.exists()
            with socket.socket() as s:s.settimeout(1);proof['listener_closed']=s.connect_ex(('127.0.0.1',port))!=0
            ledger.dump(dest/'browser.json',proof)
        # run after the fixture and HTTP listener are closed
        self._cleanups.insert(0,(finish,(),{}));base=(HERE.parent/'tenant-windows-console/browser.mjs').read_text(encoding='utf8');prefix,mark,_=base.partition("try{\n const t=await c('Target.createTarget'");self.assertTrue(mark);driver=tmp/'scene.mjs';driver.write_text(prefix+(HERE/'scene.mjs').read_text(encoding='utf8'),encoding='utf8')
        p=subprocess.run([shutil.which('node'),str(driver)],input=json.dumps(dict(temp=str(tmp),origin=f'http://127.0.0.1:{port}',grant=self.grant)).encode(),capture_output=True,timeout=85);ui=json.loads(p.stdout);proof['browser']=ui
        with self.f.f.s.tx() as db:
            a=db.execute('SELECT request_id,state,checks FROM departures').fetchone();b=db.execute('SELECT request_id,snapshot,grant_id FROM docker_departure_requests').fetchone();proof['sql']={'request_id':a[0],'state':a[1],'matched_snapshot':json.loads(b[1])==self.f.snap,'checks':json.loads(a[2]),'durable_rows':self.f.counts()}
        proof['target_execute_calls_including_setup']=len(self.f.p.writes);proof['target_read_calls']=len(self.f.p.reads);self.assertEqual((p.returncode,ui['status']),(0,'PASS'),ui);self.assertEqual((a[0],b[0]),(self.ticket['request_id'],)*2);self.assertEqual(a[1],'departed');self.assertEqual(len(self.f.p.writes),1);self.assertEqual(len(self.f.p.reads),1);status=self.f.p.reads[0][0];self.assertEqual((status['format'],status['request_id'],status['snapshot'],status['grant_id']),('de-docker-retire-status/1',b[0],self.f.snap,b[2]))
    def test_forbidden_or_wrong_original_reference_never_contacts_target(self):
        self.request('/api/session',{'grant':self.grant});rid=self.ticket['request_id'];self.assertEqual(self.request(self.route+'-other/retire-check',{'request_id':rid})[0],404)
        for req,expected in [({'request_id':'e'*32},409),({'request_id':rid,'snapshot':self.f.snap},400),({'request_id':None},400)]:self.assertEqual(self.request(self.route+'/retire-check',req)[0],expected)
        self.f.f.s.grant('alpha',self.f.actor,'viewer');self.assertEqual(self.request(self.route+'/retire-check',{'request_id':rid})[0],403);s,v=self.request(self.route);self.assertEqual(s,200);self.assertNotIn('request_id',v['departure']);self.assertNotIn(rid,json.dumps(v));self.assertFalse(self.f.p.reads);self.assertEqual(len(self.f.p.writes),1)
if __name__=='__main__':unittest.main()
