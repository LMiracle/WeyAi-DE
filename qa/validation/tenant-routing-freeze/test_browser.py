import json,sys,shutil,subprocess,sqlite3,unittest,hashlib
from contextlib import closing
from pathlib import Path
from threading import Thread
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path[:0]=[str(HERE),str(HERE.parent/'tenant-profile'),str(ROOT/'qa/verification')];import test_onboarding as fx,ledger
from test_routing import seed
from web import make_server
class Browser(unittest.TestCase):
    def test_admin_configures_aliases_freezes_and_reopens_same_named_group(self):
        f=fx.SingleSession('test_unregistered_has_no_install_or_start');f.setUp();self.addCleanup(f.doCleanups);seed(f);f.s.grant('beta','admin','admin');s=f.s;tmp=s.path.parent
        http,g=make_server(s,'admin',0,delivery=f.d);th=Thread(target=http.serve_forever,daemon=True);th.start();self.addCleanup(lambda:(http.shutdown(),th.join(3),http.server_close()));k='tenant.group-routing-page.v1';fp,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[k]);dest=ledger.RUNS/k/fp;self.assertTrue((dest/'start.json').is_file() and not (dest/'result.json').exists());prefix,mark,_=(HERE.parent/'tenant-windows-console/browser.mjs').read_text('utf8').partition("try{\n const t=await c('Target.createTarget'");self.assertTrue(mark);driver=tmp/'routes.mjs';driver.write_text(prefix+(HERE/'scene.mjs').read_text('utf8'),encoding='utf8');r=subprocess.run([shutil.which('node'),str(driver)],input=json.dumps(dict(origin=f'http://127.0.0.1:{http.server_port}',temp=str(tmp),grant=g)).encode(),capture_output=True,timeout=85);out=json.loads(r.stdout);ledger.dump(dest/'browser.json',out);self.assertEqual((r.returncode,out['status']),(0,'PASS'),out)
        with closing(sqlite3.connect(s.path.as_uri()+'?mode=ro',uri=True)) as db:
            rows=db.execute('SELECT org,room,rev,sha,body FROM group_route_versions').fetchall();self.assertEqual([r[:4] for r in rows],[('alpha','desk',1,out['pin'])]);raw=rows[0][4].encode();self.assertEqual(hashlib.sha256(raw).hexdigest(),out['pin']);self.assertEqual(json.loads(raw)['config']['contactId'],'emp');self.assertEqual(db.execute('SELECT count(*) FROM profile_jobs').fetchone()[0],0)
        res=subprocess.run(['node',str(HERE/'decisions.mjs'),out['pin'],'1','shared'],input=raw,capture_output=True,timeout=8);self.assertEqual(res.returncode,0,res.stderr.decode(errors='replace'));self.assertFalse(f.p.ops);ledger.dump(dest/'readback.json',dict(only_frozen_row=['alpha','desk',1],digest=out['pin'],client_exit=res.returncode,decision_suite=json.loads(res.stdout),install_jobs=0,receiver_calls=0))
if __name__=='__main__':unittest.main()
