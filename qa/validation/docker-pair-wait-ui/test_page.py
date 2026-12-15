"""Read-only page journey: real Windows Chrome + DE-Server and SQLite; no Docker/IM calls."""
import json,os,shutil,socket,subprocess,sys,tempfile,threading,unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];QA=ROOT/'qa/verification';NAME='docker-unpaired.approval-page.v1'
sys.path[:0]=[str(QA),str(ROOT/'de-server/tenant')]
import ledger
from employees import Employees
from tenant_delivery import Delivery
from runtime_gate import RuntimeGate
from web import make_server

class ApprovalPage(unittest.TestCase):
    def test_waiting_refresh_and_allowed_without_business_post(self):
        spec=ledger.load(QA/'gates.json')[NAME];sig,_=ledger.fingerprint(spec);dest=QA/'runs'/NAME/sig
        self.assertTrue((dest/'start.json').exists() and not (dest/'result.json').exists(),'use verification ledger; do not replay')
        receipt={'scope':'localhost, real Windows Chrome and SQLite, synthetic authorize only','phases':[]};port=None
        def record(phase,**extra):receipt['phases'].append(dict(phase=phase,**extra))
        ops=[]
        class Target:
            def __init__(self,b):self.user='docker:'+b['instance']
            def call(self,op,t,rev,pin,**kw):
                ops.append(op)
                if op!='authorize':raise AssertionError('UNEXPECTED_TARGET_OPERATION')
                return dict(target=t,revision=rev,authorized=pin,public=kw['public'])
        with ExitStack() as stack:
            tmp=Path(stack.enter_context(tempfile.TemporaryDirectory(dir=ROOT/'qa',prefix='approval-page-')))
            def proof():
                receipt['temp_removed']=not tmp.exists();receipt['target_ops']=ops
                if port:
                    with socket.socket() as s:s.settimeout(1);receipt['listener_closed']=s.connect_ex(('127.0.0.1',port))!=0
                ledger.dump(dest/'browser.json',receipt)
            # Persist the sanitized observation *after* server/profile/database cleanup, even on RED.
            self.addCleanup(proof)
            db=Employees(tmp/'db');actor='operator';org='scope';db.provision(org,'审核测试企业','workspace',actor);db.resource(org,'host','dockerhost','隔离主机');db.resource(org,'owner','owner','业务负责人')
            d=Delivery(db);gate=RuntimeGate(d);d.register_docker_host(actor,org,'dockerhost','desktop-linux','1'*64);stack.enter_context(patch('docker_control.make_target',side_effect=Target));pins={}
            for i,emp in enumerate(('prepaired','waiting'),1):
                profile=dict(name=emp,host='dockerhost',owner='owner',groups=[],skills=[],plugins=[],agent='',memory='',rules='',soul='page-test');db.save(actor,org,emp,0,profile);pins[emp]=pin=db.freeze(actor,org,emp,1)['digest'];d.authorize_docker(actor,org,emp,pin,'sha256:'+'9'*64,str(i)*64,'boot-'+emp,pair_volume='private-grant-test' if emp=='waiting' else None)
            record('seats_authorized',count=len(ops))
            srv,grant=make_server(db,actor,0,delivery=d);port=srv.server_port;th=threading.Thread(target=srv.serve_forever,daemon=True);th.start();stack.callback(lambda:(srv.shutdown(),th.join(3),srv.server_close()))
            done=threading.Event();errors=[]
            def operator():
                try:
                    while not done.wait(.05):
                        if (tmp/'operator-ready').exists():
                            gate.pairing.allow(actor,org,'waiting',pins['waiting'],'http://127.0.0.1:18181');(tmp/'operator-done').write_text('allowed');return
                except Exception as e:errors.append(type(e).__name__)
            op=threading.Thread(target=operator);op.start();stack.callback(lambda:(done.set(),op.join(4)))
            base=(HERE.parent/'tenant-windows-console/browser.mjs').read_text(encoding='utf8');prefix,mark,_=base.partition('try{\n const t=await c(\'Target.createTarget\'');self.assertTrue(mark)
            script=tmp/'drive.mjs';script.write_text(prefix+(HERE/'scene.mjs').read_text(encoding='utf8'),encoding='utf8')
            p=subprocess.run([shutil.which('node'),str(script)],input=json.dumps(dict(temp=str(tmp),origin=f'http://127.0.0.1:{port}',grant=grant)).encode(),capture_output=True,timeout=85);view=json.loads(p.stdout);receipt['browser']=view
            with db.tx() as con:
                receipt['sql']={'jobs':[list(x) for x in con.execute('SELECT employee,state FROM profile_jobs ORDER BY employee')],'policy':[list(x) for x in con.execute('SELECT employee,state,request_id FROM pair_intents')],'entries':con.execute('SELECT count(*) FROM runtime_entries').fetchone()[0],'starts':con.execute('SELECT count(*) FROM runtime_starts').fetchone()[0]}
            self.assertEqual((p.returncode,view['status']),(0,'PASS'),view.get('stage'));self.assertFalse(errors);self.assertEqual(ops,['authorize','authorize']);self.assertEqual(receipt['sql'],dict(jobs=[['prepaired','authorized'],['waiting','authorized']],policy=[['waiting','allowed',None]],entries=0,starts=0));record('sql_checked',no_dispatch=True)
        self.assertFalse(tmp.exists());
        with socket.socket() as s:s.settimeout(1);self.assertNotEqual(s.connect_ex(('127.0.0.1',port)),0)
if __name__=='__main__':unittest.main()
