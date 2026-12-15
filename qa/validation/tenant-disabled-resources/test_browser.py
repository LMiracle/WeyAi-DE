import json,sys,subprocess,shutil,unittest
from contextlib import closing
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path[:0]=[str(HERE.parent/'tenant-profile'),str(ROOT/'qa/verification')];import test_onboarding as fixture
import ledger, sqlite3
sys.path.insert(0,str(HERE));from test_disabled import seed
class Browser(unittest.TestCase):
    def test_preserve_then_explicitly_repair_and_freeze(self):
        f=fixture.SingleSession('test_unregistered_has_no_install_or_start');f.setUp();self.addCleanup(f.doCleanups);s=f.s;p,original=seed(f);s.grant('beta','admin','admin');s.resource('alpha','owner','new-owner','新负责人');s.resource('alpha','host','new-host','新主机');temp=s.path.parent
        # New one-use browser login on this test's ephemeral port; no business requests repeated.
        from web import make_server
        from threading import Thread
        http,g=make_server(s,'admin',0,delivery=f.d);th=Thread(target=http.serve_forever,daemon=True);th.start();self.addCleanup(lambda:(http.shutdown(),th.join(3),http.server_close()))
        k='tenant.disabled-resources-browser.v1';fp,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[k]);dest=ledger.RUNS/k/fp;self.assertTrue((dest/'start.json').is_file() and not (dest/'result.json').exists());
        base=(HERE.parent/'tenant-windows-console/browser.mjs').read_text('utf8');prefix,mark,_=base.partition("try{\n const t=await c('Target.createTarget'");self.assertTrue(mark);script=temp/'review.mjs';script.write_text(prefix+(HERE/'scene.mjs').read_text('utf8'),encoding='utf8');r=subprocess.run([shutil.which('node'),str(script)],input=json.dumps(dict(origin=f'http://127.0.0.1:{http.server_port}',temp=str(temp),grant=g)).encode(),capture_output=True,timeout=85);b=json.loads(r.stdout);ledger.dump(dest/'browser.json',b);self.assertEqual((r.returncode,b['status']),(0,'PASS'),b)
        with closing(sqlite3.connect(s.path.as_uri()+'?mode=ro',uri=True)) as db:
            rs=db.execute("SELECT rev,sha,body FROM candidates WHERE org='alpha' AND id='emp' ORDER BY rev").fetchall();self.assertEqual([v[0] for v in rs],[1,2,4]);self.assertEqual(rs[1][1],original);old_profile=json.loads(rs[1][2])['profile'];self.assertEqual(old_profile,p);p4=json.loads(rs[2][2])['profile'];self.assertEqual((p4['owner'],p4['host'],p4['skills'],p4['plugins'],p4['groups']),('new-owner','new-host',['keep'],[],[]));self.assertIn('改名',p4['name']);self.assertEqual(db.execute('SELECT count(*) FROM profile_jobs').fetchone()[0],0);self.assertEqual(db.execute("SELECT count(*) FROM candidates WHERE org='beta'").fetchone()[0],0)
        self.assertFalse(f.p.ops)
if __name__=='__main__':unittest.main()