"""Click through DE-Server with a fresh non-root local receiver. No IM, SSH or Docker."""
import hashlib,json,re,shutil,sqlite3,subprocess as sp,sys,tempfile,time,unittest
from contextlib import closing
from pathlib import Path
from threading import Thread,Event
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path[:0]=[str(ROOT/'de-server/tenant'),str(ROOT/'qa/verification')];import ledger
from employees import Employees
from tenant_delivery import Delivery,WslTarget
from web import make_server

class BrowserWsl(unittest.TestCase):
    def test_saved_groups_install_once_and_remain_unverified_in_workbench(self):
        key='tenant.group-status-browser-wsl.v1';sig,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[key]);dest=ledger.RUNS/key/sig;self.assertTrue((dest/'start.json').is_file() and not (dest/'result.json').exists());wsl=['wsl.exe','-d','Ubuntu-22.04','-u','miracle','--exec'];seat=None;ops=[];errors=[];stop=Event();proof={};uid=None
        class Peer(WslTarget):
            def call(self,op,*args,**kw):ops.append(op);return super().call(op,*args,**kw)
        with tempfile.TemporaryDirectory(dir=ROOT/'qa',prefix='group-console-') as temp:
            tmp=Path(temp);s=Employees(tmp/'db');peer=Peer('miracle');delivery=Delivery(s,peer)
            for org,ws,gids in [('alpha','team',[('shared','甲销售群'),('field','甲外勤群')]),('beta','other-workspace',[('shared','乙同名群')])]:
                s.provision(org,org,ws,'admin');s.resource(org,'host','target','演示主机');s.resource(org,'owner','owner','负责人')
                for gid,label in gids:s.resource(org,'group',gid,label)
                s.save('admin',org,'emp',0,dict(name='emp',owner='owner',host='target',soul='资料',rules='',memory='',agent='',groups=[g for g,_ in gids],skills=[],plugins=[]))
            pin=s.freeze('admin','alpha','emp',1)['digest'];http,grant=make_server(s,'admin',0,delivery=delivery);th=Thread(target=http.serve_forever,daemon=True);th.start()
            def approve():
                nonlocal seat,uid
                try:
                    while not (tmp/'ready.flag').exists():
                        if stop.wait(.08):return
                    uid=int(sp.check_output(wsl+['id','-u'],timeout=10));self.assertGreater(uid,0);path=sp.check_output(wsl+['/usr/bin/mktemp','-d','/tmp/weyde-profile-XXXXXXXXXX'],timeout=10).decode().strip();self.assertRegex(path,r'^/tmp/weyde-profile-[A-Za-z0-9]{10}$');seat=path;delivery.target=Peer('miracle',base=seat);delivery.authorize('admin','alpha','emp',pin);(tmp/'approved.flag').write_text('ok',encoding='utf8')
                except Exception as exc:errors.append(type(exc).__name__)
            auth=Thread(target=approve,daemon=True);auth.start()
            try:
                base,mark,_=(HERE.parent/'tenant-windows-console/browser.mjs').read_text('utf8').partition("try{\n const t=await c('Target.createTarget'");self.assertTrue(mark);driver=tmp/'browser.mjs';driver.write_text(base+(HERE/'scene.mjs').read_text('utf8'),encoding='utf8');z=sp.run([shutil.which('node'),str(driver)],input=json.dumps(dict(temp=temp,origin=f'http://127.0.0.1:{http.server_port}',grant=grant,host='target')).encode(),capture_output=True,timeout=95);page=json.loads(z.stdout);ledger.dump(dest/'browser.json',page);self.assertEqual((z.returncode,page.get('status'),errors),(0,'PASS',[]),page);self.assertEqual(ops,['authorize','apply','inspect'])
                slot=hashlib.sha256(b'["alpha","emp"]').hexdigest();script="""import hashlib,json,sqlite3,sys
from pathlib import Path
from contextlib import closing
slot=Path(sys.argv[1])/sys.argv[2]
with closing(sqlite3.connect((slot/'registration.sqlite').as_uri()+'?mode=ro',uri=True)) as db:pin=db.execute('SELECT active FROM seat').fetchone()[0]
b=(slot/pin/'resources.json').read_bytes();print(json.dumps(dict(active=pin,groups=json.loads(b)['groups'],resources_sha=hashlib.sha256(b).hexdigest())))""";actual=json.loads(sp.check_output(wsl+['/usr/bin/python3','-IB','-c',script,seat,slot],timeout=12));self.assertEqual((actual['active'],actual['groups']),(pin,['shared','field']))
                with closing(sqlite3.connect(s.path.as_uri()+'?mode=ro',uri=True)) as db:
                    jobs=db.execute('SELECT org,employee,rev,sha,state,observed FROM profile_jobs').fetchall();self.assertEqual([r[:5] for r in jobs],[('alpha','emp',1,pin,'config_installed')]);self.assertEqual(json.loads(jobs[0][5])['files']['resources.json'],actual['resources_sha']);draft=db.execute("SELECT rev,profile FROM employees WHERE org='alpha'").fetchone();self.assertEqual((draft[0],json.loads(draft[1])['groups']),(2,['shared']));self.assertEqual(db.execute('SELECT count(*) FROM runtime_starts').fetchone()[0],0)
                proof.update(active_digest=pin,groups_on_disk=actual['groups'],resources_sha=actual['resources_sha'],draft_revision=2,runtime_starts=0,uid=uid)
            finally:
                stop.set();auth.join(35);http.shutdown();th.join(4);http.server_close();self.assertFalse(auth.is_alive());absent=None
                if seat is not None:
                    sp.run(wsl+['/bin/rm','-rf','--',seat],timeout=15,check=True);absent=sp.run(wsl+['/usr/bin/test','!','-e',seat],timeout=10).returncode==0
                proof.update(ops=ops,temporary_seat_created=seat is not None,temporary_seat_removed=absent);ledger.dump(dest/'target.json',proof);self.assertNotEqual(absent,False)
        self.assertFalse(tmp.exists())
if __name__=='__main__':unittest.main()
