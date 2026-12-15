import json,sys,shutil,subprocess,sqlite3,unittest
from contextlib import closing
from threading import Thread
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path[:0]=[str(HERE.parent/'tenant-profile'),str(ROOT/'qa/verification')];import test_onboarding as fixture, ledger
from web import make_server
class Browser(unittest.TestCase):
    def test_draft_pending_and_last_receipt_remain_distinct_after_reload(self):
        f=fixture.SingleSession('test_unregistered_has_no_install_or_start');f.setUp();self.addCleanup(f.doCleanups);s=f.s;tmp=s.path.parent
        f.authorize();first=f.d.deploy('admin','alpha','emp',f.pin);s.save('admin','alpha','emp',1,f.profile|dict(name='待核对 emp'));pin2=s.freeze('admin','alpha','emp',2)['digest'];f.d.authorize('admin','alpha','emp',pin2);f.p.bad_read=True;self.assertEqual(f.req(f.route+'/deploy',{'digest':pin2})[0],409);ops=list(f.p.ops)
        s.resource('alpha','host','next','另一台主机');s.provision('beta','第二企业','other-ws','admin');s.resource('beta','host','next','另一台主机');s.resource('beta','owner','owner','负责人');s.save('admin','beta','emp',0,f.profile|dict(name='同名旁席',host='next'))
        http,g=make_server(s,'admin',0,delivery=f.d);th=Thread(target=http.serve_forever,daemon=True);th.start();self.addCleanup(lambda:(http.shutdown(),th.join(3),http.server_close()));k='tenant.last-install-record-browser.v1';fp,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[k]);dest=ledger.RUNS/k/fp;self.assertTrue((dest/'start.json').is_file() and not (dest/'result.json').exists())
        base=(HERE.parent/'tenant-windows-console/browser.mjs').read_text('utf8');prefix,mark,_=base.partition("try{\n const t=await c('Target.createTarget'");self.assertTrue(mark);driver=tmp/'install-record.mjs';driver.write_text(prefix+(HERE/'scene.mjs').read_text('utf8'),encoding='utf8');r=subprocess.run([shutil.which('node'),str(driver)],input=json.dumps(dict(origin=f'http://127.0.0.1:{http.server_port}',temp=str(tmp),grant=g,pin=f.pin)).encode(),capture_output=True,timeout=85);b=json.loads(r.stdout);ledger.dump(dest/'browser.json',b);self.assertEqual((r.returncode,b['status']),(0,'PASS'),b)
        with closing(sqlite3.connect(s.path.as_uri()+'?mode=ro',uri=True)) as db:
            jobs=db.execute("SELECT rev,state,observed FROM profile_jobs WHERE org='alpha' AND employee='emp' ORDER BY rev").fetchall();self.assertEqual([x[:2] for x in jobs],[(1,'config_installed'),(2,'pending_reconcile')]);self.assertEqual(json.loads(jobs[0][2]),first);self.assertIsNone(jobs[1][2]);self.assertEqual(db.execute("SELECT max(rev) FROM candidates WHERE org='alpha' AND id='emp'").fetchone()[0],3);self.assertEqual(db.execute("SELECT count(*) FROM profile_jobs WHERE org='beta'").fetchone()[0],0)
        self.assertEqual(f.p.ops,ops)
if __name__=='__main__':unittest.main()
