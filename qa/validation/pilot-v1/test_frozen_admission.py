"""A-02: frozen positive evidence + actual inactive receiver refusals, no business replay."""
from pathlib import Path
import hashlib, json, os, secrets, subprocess, sys, tempfile, unittest
sys.path.insert(0, str(Path(__file__).resolve().parent))
from frozen_trial import attempt, extraction, source_scene, ledger, ROOT


class Admission(unittest.TestCase):
    def test_frozen_install_refusals(self):
        run, package, spec = attempt('pilot.admission.v1')
        proof = dict(archive=spec['archive_sha256'],stage='positive')
        try:
            source, rec = source_scene(spec['positive'],spec)
            self.positive(rec, source, proof)
            proof['stage'] = 'extract'
            with extraction(package, spec, proof) as (base, doc):
                self.assertEqual(source['pins'], doc['pins'])
                self.assertEqual(base.resolve(),base)
                sys.path.insert(0,str(base/'de-server/pilot'))
                import launch as app
                self.assertEqual(app.ROOT,base)
                for module in (app,app.t,app.payload,sys.modules['tenant_delivery']):
                    self.assertTrue(Path(module.__file__).resolve().is_relative_to(base))
                proof['stage'] = 'employee_artifact'
                self.damaged_package(base,app,doc,proof)
                proof['stage'] = 'new_workspace'
                self.refusals(base,app,proof)
                self.assertTrue(all(ledger.digest(base/k)==v for k,v in doc['files'].items()))
            self.assertTrue(proof['tree_removed'])
            proof['stage'] = 'done'
        except Exception as exc:
            proof['failure'] = dict(kind=type(exc).__name__,line=exc.__traceback__.tb_lineno)
            raise
        finally:
            ledger.dump(run/'scene.json',proof)

    def positive(self, rec, source, proof):
        p,b=rec['private'],rec['browser']
        self.assertTrue(rec['pilot_verified'] and rec['closed'])
        self.assertEqual(p['package']['runtime_sha256'],source['pins']['runtime'])
        self.assertIn(p['package']['service_sha256'],source['pins']['employees'].values())
        pin=rec['pin']
        self.assertEqual({p['installed']['config_sha256'],p['ready']['digest'],p['worker']['digest']},{pin})
        self.assertEqual(rec['windows']['control']['frozen'],[[rec['roster']['tenant'],'A-sales',2,pin]])
        target=p['installed']['target']
        self.assertEqual((target['employee'],target['host'],target['tenant']),('A-sales','A-test-linux',rec['roster']['tenant']))
        self.assertEqual(rec['roster']['computer'],p['live_device']['computer'])
        self.assertEqual(p['ready']['computer'],p['live_device']['computer'])
        self.assertTrue(p['ready']['im_online'] and p['native']['heartbeats']>0 and p['worker']['readonly'])
        self.assertGreater(p['live_device']['last_seen'],p['native']['initial']['last_seen'])
        question,answer=b['chats']['owner'][:2]
        self.assertEqual((answer['author'],answer['quote']),('A-sales',question['id']))
        self.assertEqual(hashlib.sha256(answer['body'].encode()).hexdigest(),p['model']['results'][0]['text_sha'])
        self.assertEqual(p['native']['sql'],p['native']['member'])
        self.assertEqual(p['native']['sql'][1]['id'],answer['id'])
        proof['positive']=dict(receipt=source['receipt'],heartbeat_count=p['native']['heartbeats'],
                               authorized_digest_read_back=True,quoted_live_reply=True)

    def damaged_package(self, base, app, doc, proof):
        proof['programs']={}
        for version, pin in app.payload.PINS.items():
            rel='dist/pilot-v1-'+pin['sha256'][:16]+'.zip'
            f=base/rel
            self.assertEqual(doc['files'][rel],pin['sha256'])
            app.payload.read(version)
            raw=f.read_bytes()
            try:
                f.write_bytes(raw[:-1]+bytes([raw[-1]^1]))
                with self.assertRaisesRegex(ValueError,'^PILOT_PACKAGE_MISMATCH$'):
                    app.payload.read(version)
                p=subprocess.run([sys.executable,'-IB','-X','utf8','verify.py',proof['manifest']],
                                 cwd=base,capture_output=True,timeout=25)
                self.assertEqual(p.returncode,2)
                self.assertIn(('MISSING_OR_CHANGED: '+rel).encode(),p.stdout)
                self.assertFalse((base/'qa/validation/pilot-v1/evidence').exists())
                proof['programs'][version]=dict(preflight_exit=p.returncode,loader='PILOT_PACKAGE_MISMATCH')
            finally:
                f.write_bytes(raw)
        ok=subprocess.run([sys.executable,'-IB','-X','utf8','verify.py',proof['manifest']],cwd=base,capture_output=True,timeout=25)
        self.assertEqual(ok.returncode,0)

    def refusals(self, base, app, proof):
        t=app.t
        nonce=secrets.token_hex(8)
        org='windows-chat-'+nonce
        unit='weyai-tenant-runtime-'+nonce+'.scope'
        root=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04','-u','root',
              '--cd',str(base),'--exec',*t.WSL_ENV]
        record=dict(private_phases=[],private={})
        peer=t.Private(root,unit,app.script(nonce),record,lifetime=265)
        try:
            try:
                setup=peer.receive(110)
                self.assertEqual(set(setup),{'computer','room','other','port'})
                proof['stage']='authorize'
                with tempfile.TemporaryDirectory(dir=ROOT/'dist',prefix='private-admission-') as control:
                    self.request_cases(Path(control),app,org,peer,proof)
                proof['control_removed']=not Path(control).exists()
            finally:
                # Private.close drains the reader threads; Popen owns the pipe handles.
                # Close them deterministically before unittest reports the case name.
                with peer.proc:
                    peer.close()
                proof['pipes_closed'] = all(s.closed for s in (peer.proc.stdin,peer.proc.stdout,peer.proc.stderr))
                self.assertTrue(proof['pipes_closed'])
        finally:
            t._check_cleanup(root,unit,record.get('mount_namespace'))
            proof['scope_removed']=True
            proof['private_exit']=record.get('private_exit')
            proof['private_stage']=record.get('private_error',{}).get('code')
        proof['stage']='readback'
        r=record['private']
        self.assertEqual(record['private_result']['status'],'CLEAN')
        self.assertEqual(record['private_exit'],0)
        self.assertTrue(proof['control_removed'] and r['slot_owned'])
        self.assertFalse({'worker','ready','package','installed'} & r.keys())
        self.assertEqual(r['native']['heartbeats'],0)
        for side in ('native','peer_native'):
            self.assertEqual(r[side]['sql'],[])
            self.assertEqual(r[side]['member'],[])
        self.assertEqual(r['model']['origins'],[])
        ops=[(row['op'],row.get('error')) for row in r['receiver_calls']]
        self.assertEqual(ops,[('authorize',None),('inspect','TARGET_NOT_ACTIVE')]+
                         [item for code in ('TARGET_MISMATCH','NOT_APPROVED','SIGNATURE')
                          for item in [('apply',code),('inspect','TARGET_NOT_ACTIVE')]])
        proof.update(receiver_calls=ops,heartbeats=r['native']['heartbeats'],messages=0,model_requests=0,
                     activations=0,worker_created=False,slot_clean=True)

    def request_cases(self, directory, app, org, peer, proof):
        from store import canon, Problem
        t=app.t
        db=t.Employees(directory/'admin.sqlite')
        db.provision(org,'本机反向验证',t.WORKSPACE,app.ACTOR)
        db.resource(org,'owner',t.OWNER,'负责人')
        db.resource(org,'host',t.HOST,'销售试用机')
        profile=dict(t.profile('admission'),rules=app.RULE)
        rev=db.save(app.ACTOR,org,app.EMP,0,profile)['revision']
        pin=db.freeze(app.ACTOR,org,app.EMP,rev)['digest']
        adapter=app.Transport(peer,org)
        delivery=t.Delivery(db,adapter)
        approval=delivery.authorize(app.ACTOR,org,app.EMP,pin)
        target=approval['target']
        adapter.binding=(target,rev,pin)
        self.assertEqual(peer.request(dict(op='bind',approval=approval)),{'bound':True})
        cfg=json.loads(db.candidate(app.ACTOR,org,app.EMP,pin))
        body=dict(format='de-signed-onboarding/1',target=target,config=cfg,config_sha256=pin)
        signature=delivery._sign(org,'sign',canon(body).encode())['signature']
        proof['rejections']={}
        def reject(label, code, host, release, sig):
            proof['stage']=label
            with self.assertRaises(Problem) as ctx:
                adapter.call('apply',host,rev,pin,body=release,signature=sig)
            self.assertEqual((ctx.exception.status,ctx.exception.code),(409,code))
            with self.assertRaises(Problem) as inactive:
                adapter.call('inspect',target,rev,pin)
            self.assertEqual(inactive.exception.code,'TARGET_NOT_ACTIVE')
            proof['rejections'][label]=dict(code=code,after=inactive.exception.code)
        other=dict(target,host='other-test-host')
        reject('wrong_host','TARGET_MISMATCH',other,body,signature)
        reject('wrong_envelope','TARGET_MISMATCH',target,dict(body,target=other),signature)
        changed=dict(cfg,profile=dict(cfg['profile'],name='非获批名称'))
        reject('changed_profile','NOT_APPROVED',target,dict(body,config=changed),signature)
        bad=('0' if signature[0]!='0' else '1')+signature[1:]
        reject('changed_signature','SIGNATURE',target,body,bad)
        self.assertNotIn('activate',[c['op'] for c in adapter.calls])


if __name__=='__main__':
    unittest.main()
