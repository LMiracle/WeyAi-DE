"""One new synthetic WSL slot, one physical config apply, lose the response, then inspect only."""
from contextlib import closing
from pathlib import Path
from threading import Thread
import json,os,re,sqlite3,subprocess as sp,sys,tempfile,unittest
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path[:0]=[str(HERE.parent/'tenant-profile'),str(ROOT/'qa/verification')];import test_onboarding as fx,ledger
from tenant_delivery import WslTarget,Delivery
from web import make_server
from http.client import HTTPConnection
class Wsl(unittest.TestCase):
    def test_lost_apply_ack_actual_wsl_leaves_checked_from_newer_draft(self):
        name='tenant.pending-install-wsl.v1';sig,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[name]);dest=ledger.RUNS/name/sig;self.assertTrue((dest/'start.json').is_file() and not (dest/'result.json').exists());proof={'scope':'fresh local nonroot WSL data-only seat; real receiver, deliberate response loss, no SSH/Docker/IM'};ops=[]
        prefix=['wsl.exe','-d','Ubuntu-22.04','-u','miracle','--exec'];uid=int(sp.check_output(prefix+['id','-u'],timeout=10));self.assertNotEqual(uid,0);root=sp.check_output(prefix+['/usr/bin/mktemp','-d','/tmp/weyde-profile-XXXXXXXXXX'],timeout=10).decode().strip();self.assertRegex(root,r'^/tmp/weyde-profile-[A-Za-z0-9]{10}$');dbdir=tempfile.TemporaryDirectory(dir=ROOT/'qa',prefix='pending-check-');http=th=None
        class Seat(WslTarget):
            def call(self,op,*args,**kw):
                ops.append(op);value=super().call(op,*args,**kw)
                if op=='apply':raise fx.Problem(503,'WSL_RECEIVER_UNAVAILABLE') # after the receiver exited 0
                return value
        try:
            store=fx.Employees(Path(dbdir.name)/'check.sqlite');store.provision('alpha','测试企业','ws','admin');store.resource('alpha','host','original','原主机');store.resource('alpha','host','next','新主机');store.resource('alpha','owner','owner','负责人');p=dict(name='emp',host='original',owner='owner',soul='回执旧版',rules='只读',memory='',agent='',groups=[],skills=[],plugins=[]);store.save('admin','alpha','emp',0,p);pin=store.freeze('admin','alpha','emp',1)['digest'];d=Delivery(store,Seat('miracle',base=root));d.authorize('admin','alpha','emp',pin)
            with self.assertRaisesRegex(fx.Problem,'WSL_RECEIVER_UNAVAILABLE'):d.deploy('admin','alpha','emp',pin)
            self.assertEqual(ops,['authorize','apply']);store.save('admin','alpha','emp',1,p|dict(host='next',soul='尚未安装的新草稿'));before=store.detail('admin','alpha','emp');self.assertEqual(before['revision'],2)
            from hashlib import sha256
            slot=sha256(b'["alpha","emp"]').hexdigest()
            script="""from pathlib import Path as P
import json,sys,hashlib,sqlite3,os
from contextlib import closing
s=P(sys.argv[1])/sys.argv[2]; pin=sys.argv[3];db=s/'registration.sqlite'
with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as c:
 reg,active=c.execute('SELECT reg,active FROM seat').fetchone()
leaf={f.name:[f.stat().st_ino,f.stat().st_mtime_ns,hashlib.sha256(f.read_bytes()).hexdigest()] for f in (s/pin).iterdir() if f.is_file()}; print(json.dumps(dict(uid=os.getuid(),revision=json.loads(reg)['revision'],active=active,leaf=leaf)))"""
            snap=lambda:json.loads(sp.check_output(prefix+['/usr/bin/python3','-IB','-c',script,root,slot,pin],timeout=12));physical=snap();self.assertEqual((physical['uid'],physical['revision'],physical['active']),(uid,1,pin));self.assertEqual(len(physical['leaf']),8)
            # Reopen the control service; it cannot depend on in-memory details of failed dispatch.
            cold=Delivery(fx.Employees(store.path),Seat('miracle',base=root));http,grant=make_server(cold.store,'admin',0,delivery=cold);th=Thread(target=http.serve_forever,daemon=True);th.start();port=http.server_port;cookie=''
            def req(path,data=None):
                nonlocal cookie
                with closing(HTTPConnection('127.0.0.1',port,timeout=30)) as conn:
                    conn.request('POST' if data is not None else 'GET',path,json.dumps(data) if data is not None else None,{'Origin':f'http://127.0.0.1:{port}','Content-Type':'application/json','Cookie':cookie});r=conn.getresponse();val=json.loads(r.read());cookie=(r.getheader('Set-Cookie') or cookie).split(';')[0];self.assertEqual(r.status,200,val);return val
            req('/api/session',{'grant':grant});route='/api/tenants/alpha/employees/emp';detail=req(route);ref=detail['delivery']['pending_check'];self.assertEqual(ref,{'revision':1,'digest':pin});res=req(route+'/install-check',ref);self.assertEqual(res,ref|dict(state='config_installed'));current=req(route);self.assertIsNone(current['digest']);self.assertEqual(current['profile'],before['profile']);self.assertEqual(current['delivery']['last_confirmed']['host'],'original');self.assertEqual(snap(),physical);self.assertEqual(ops,['authorize','apply','inspect']);
            with closing(sqlite3.connect(store.path.as_uri()+'?mode=ro',uri=True)) as db:
                rev,state,observed=db.execute('SELECT rev,state,observed FROM profile_jobs').fetchone();stored=json.loads(observed);self.assertEqual((rev,state,stored['target']['host']),(1,'config_installed','original'));self.assertEqual(stored['files'],{k:v[2] for k,v in physical['leaf'].items() if k not in ('release.json','signature.hex')});self.assertEqual(db.execute('SELECT count(*) FROM runtime_starts').fetchone()[0],0)
            proof.update(result='PASS',control_reopened=True,original_digest=pin,draft_revision=2,checked_revision=1,file_count=8,target_bytes_inode_mtime_unchanged=True,active_pointer_unchanged=True,uid=uid)
        finally:
            if http:http.shutdown();th.join(4);http.server_close()
            dbdir.cleanup();sp.run(prefix+['/bin/rm','-rf','--',root],check=True,timeout=15);proof.update(ops=ops,host_temp_absent=not Path(dbdir.name).exists(),wsl_temp_absent=sp.run(prefix+['/usr/bin/test','!','-e',root],timeout=10).returncode==0);ledger.dump(dest/'physical.json',proof);self.assertTrue(proof['host_temp_absent'] and proof['wsl_temp_absent'])
if __name__=='__main__':unittest.main()
