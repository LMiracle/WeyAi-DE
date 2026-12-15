import json,sys,shutil,subprocess,sqlite3,unittest
from contextlib import closing
from threading import Thread
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path[:0]=[str(HERE.parent/'tenant-profile'),str(ROOT/'qa/verification')];import test_onboarding as fx, ledger
from web import make_server
class Browser(unittest.TestCase):
    def test_health_time_remains_historical_across_reload_and_tenant_switch(self):
        f=fx.SingleSession('test_unregistered_has_no_install_or_start');f.setUp();self.addCleanup(f.doCleanups);s=f.s;tmp=s.path.parent;f.authorize();f.prepare();f.d.deploy('admin','alpha','emp',f.pin);s.provision('beta','企业乙','other-workspace','admin');s.resource('beta','owner','owner','负责人');s.resource('beta','host','target','主机');s.save('admin','beta','emp',0,f.profile|dict(name='旁席 emp'))
        original=f.p.call;calls=[]
        def pulse(op,target,revision,pin,**kw):
            calls.append(op)
            if op!='presence':return original(op,target,revision,pin,**kw)
            return dict(im_online=True,heartbeat=True,tenant='alpha',workspace='team',employee='emp',computer='d',room='room',revision=1,digest=f.pin) if len(calls)==1 else {'im_online':None}
        f.p.call=pulse
        http,g=make_server(s,'admin',0,delivery=f.d);th=Thread(target=http.serve_forever,daemon=True);th.start();self.addCleanup(lambda:(http.shutdown(),th.join(3),http.server_close()));k='tenant.heartbeat-time-browser.v1';sig,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[k]);dest=ledger.RUNS/k/sig;self.assertTrue((dest/'start.json').is_file() and not (dest/'result.json').exists());prefix,mark,_=(HERE.parent/'tenant-windows-console/browser.mjs').read_text('utf8').partition("try{\n const t=await c('Target.createTarget'");self.assertTrue(mark);driver=tmp/'health-time.mjs';driver.write_text(prefix+(HERE/'scene.mjs').read_text('utf8'),encoding='utf8');r=subprocess.run([shutil.which('node'),str(driver)],input=json.dumps(dict(origin=f'http://127.0.0.1:{http.server_port}',temp=str(tmp),grant=g)).encode(),capture_output=True,timeout=85);out=json.loads(r.stdout);ledger.dump(dest/'browser.json',out);self.assertEqual((r.returncode,out['status']),(0,'PASS'),out)
        self.assertEqual(calls,['presence','presence'])
        with closing(sqlite3.connect(s.path.as_uri()+'?mode=ro',uri=True)) as db:
            self.assertEqual(db.execute('SELECT org,employee,digest,checked_at FROM runtime_health_checks').fetchall(),[('alpha','emp',f.pin,out['stamp'])]);self.assertEqual(db.execute('SELECT count(*) FROM runtime_starts').fetchone()[0],0)
if __name__=='__main__':unittest.main()
