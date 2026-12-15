import json,sys,shutil,subprocess,sqlite3,unittest
from contextlib import closing
from threading import Thread
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path[:0]=[str(HERE.parent/'tenant-profile'),str(ROOT/'qa/verification')];import test_onboarding as fx, ledger
from web import make_server
class Browser(unittest.TestCase):
    def test_check_old_revision_from_newer_draft_in_real_chrome(self):
        f=fx.SingleSession('test_unregistered_has_no_install_or_start');f.setUp();self.addCleanup(f.doCleanups);s=f.s;tmp=s.path.parent;f.authorize();f.d.deploy('admin','alpha','emp',f.pin);s.save('admin','alpha','emp',1,f.profile|dict(name='old'));p2=s.freeze('admin','alpha','emp',2)['digest'];f.d.authorize('admin','alpha','emp',p2);f.p.bad_read=True;self.assertEqual(f.req(f.route+'/deploy',{'digest':p2})[0],409);f.p.bad_read=False;s.resource('alpha','host','next','下一主机');s.save('admin','alpha','emp',2,f.profile|dict(host='next',name='emp new'));before=f.p.ops.copy()
        http,g=make_server(s,'admin',0,delivery=f.d);th=Thread(target=http.serve_forever,daemon=True);th.start();self.addCleanup(lambda:(http.shutdown(),th.join(3),http.server_close()));k='tenant.pending-install-browser.v1';sig,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[k]);dest=ledger.RUNS/k/sig;self.assertTrue((dest/'start.json').is_file() and not (dest/'result.json').exists());prefix,mark,_=(HERE.parent/'tenant-windows-console/browser.mjs').read_text('utf8').partition("try{\n const t=await c('Target.createTarget'");self.assertTrue(mark);driver=tmp/'history-check.mjs';driver.write_text(prefix+(HERE/'scene.mjs').read_text('utf8'),encoding='utf8');r=subprocess.run([shutil.which('node'),str(driver)],input=json.dumps(dict(origin=f'http://127.0.0.1:{http.server_port}',temp=str(tmp),grant=g)).encode(),capture_output=True,timeout=85);out=json.loads(r.stdout);ledger.dump(dest/'browser.json',out);self.assertEqual((r.returncode,out['status']),(0,'PASS'),out)
        self.assertEqual(f.p.ops,before+['inspect']);self.assertEqual(f.p.ops.count('apply'),2)
        with closing(sqlite3.connect(s.path.as_uri()+'?mode=ro',uri=True)) as db:
            rev,prof=db.execute("SELECT rev,profile FROM employees WHERE org='alpha' AND id='emp'").fetchone();self.assertEqual((rev,json.loads(prof)['name'],json.loads(prof)['host']),(3,'emp new','next'));jobs=db.execute("SELECT rev,state,observed FROM profile_jobs ORDER BY rev").fetchall();self.assertEqual([j[:2] for j in jobs],[(1,'config_installed'),(2,'config_installed')]);self.assertEqual(json.loads(jobs[-1][2]),f.p.facts);self.assertEqual(db.execute('SELECT count(*) FROM runtime_starts').fetchone()[0],0)
if __name__=='__main__':unittest.main()
