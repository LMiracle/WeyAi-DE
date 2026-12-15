"""A-04. Windows control + native isolated IM. Never attach to the manual pilot."""
import os
from pathlib import Path
import secrets
import shutil
import sys
import tempfile
import time
import traceback
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from frozen_trial import ROOT, attempt, extraction, ledger


class Identity04(unittest.TestCase):
    def test_member_identity_and_pending_revocation(self):
        run, archive, spec = attempt('pilot.identity04.v1')
        proof = dict(archive=spec['archive_sha256'], stage='prerequisite')
        record = dict(private_phases=[], private={})
        try:
            prior = ROOT / spec['prerequisite']
            self.assertEqual(ledger.inspect_run(prior), 'PASS')
            known = ledger.load(prior/'scene.json')
            self.assertEqual(known['receipt'], ledger.digest(prior/'receipt.json'))
            self.assertEqual((known['archive'], known['stage'], known['released_question'], known['granted_queries']),
                             (proof['archive'], 'done', 2, 1))
            proof['stage'] = 'extract'
            with extraction(archive, spec, proof) as (base, doc):
                # An external guest driver alongside the unchanged ZIP files, read-only inside WSL.
                qa = base/'identity_guest.py'
                self.assertFalse(qa.exists())
                shutil.copyfile(HERE/qa.name, qa)
                self.assertEqual(ledger.digest(qa), ledger.digest(HERE/qa.name))
                sys.path.insert(0, str(base/'de-server/pilot'))
                import launch as app
                self.assertEqual(app.ROOT, base)
                self.assertEqual(app.payload.DIGEST, spec['employee'])
                self.assertEqual(app.model.PIN, spec['model_digest'])
                proof['pins'] = doc['pins']
                self.isolated(base, app, proof, record)
                self.assertTrue(all(ledger.digest(base/k) == v for k,v in doc['files'].items()))
            proof['stage'] = 'readback'
            self.assertTrue(all(proof[k] for k in ('scope_removed','control_removed','tree_removed','local_model_stopped','pipes_closed')))
            self.assertEqual(record['private_exit'], 0)
            self.assertEqual(record['private_result'], dict(status='CLEAN', im_source=doc['pins']['cumora']))
            self.audit(record, proof, spec)
            proof['stage'] = 'done'
        except Exception as exc:
            proof['failure'] = dict(kind=type(exc).__name__, sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-5:]])
            raise
        finally:
            ledger.dump(run/'receipt.json', record)
            proof.update(receipt=ledger.digest(run/'receipt.json'), private_exit=record.get('private_exit'),
                         private_error=record.get('private_error'), phases=record['private_phases'])
            ledger.dump(run/'scene.json', proof)

    def isolated(self, base, app, proof, record):
        t = app.t
        nonce = secrets.token_hex(8)
        org = 'windows-chat-'+nonce
        unit = 'weyai-tenant-runtime-'+nonce+'.scope'
        root = [str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'), '-d', 'Ubuntu-22.04', '-u', 'root',
                '--cd', str(base), '--exec', *t.WSL_ENV]
        script = t.exact_replace(app.script(nonce).decode(), 'de-server/pilot/seat.py', 'identity_guest.py').encode()
        proof['stage'] = 'local_model'
        with app.model.local() as engine:
            proof['stage'] = 'scope'
            peer = t.Private(root, unit, script, record, lifetime=295)
            try:
                with peer.proc:
                    try:
                        setup = peer.receive(110)
                        self.assertEqual(set(setup), {'computer','room','other','port'})
                        proof['stage'] = 'install'
                        with tempfile.TemporaryDirectory(dir=base, prefix='control-identity-') as ctrl:
                            self.install(Path(ctrl), app, org, peer, setup, proof)
                            proof['stage'] = 'names_and_visibility'
                            self.assertEqual(peer.request({'op':'exercise'},timeout=52), {'accepted':True})
                            self.relay(peer, engine, app, proof)
                            proof['stage'] = 'revocation'
                            self.assertEqual(peer.request({'op':'revoke'},timeout=65), {'verified':True})
                        proof['control_removed'] = not Path(ctrl).exists()
                    finally:
                        peer.close()
            finally:
                proof['pipes_closed'] = all(p.closed for p in (peer.proc.stdin, peer.proc.stdout, peer.proc.stderr))
                t._check_cleanup(root, unit, record.get('mount_namespace'))
                proof['scope_removed'] = True
        proof['local_model_stopped'] = True

    def install(self, directory, app, org, peer, setup, proof):
        t = app.t
        store = t.Employees(directory/'admin.sqlite')
        store.provision(org, '同名与离职隔离企业', t.WORKSPACE, app.ACTOR)
        store.resource(org, 'owner', t.OWNER, '试用负责人')
        store.resource(org, 'host', t.HOST, '本机已登记 WSL')
        profile = dict(t.profile('identity'), rules=app.RULE, name='销售数字员工',
                       agent='直接回答当前问题。请按用户要求写作，默认使用简短中文。',
                       soul='你是协助同事的销售员工。', memory='仅本地使用的试用记忆')
        args = (app.ACTOR, org, app.EMP)
        rev = store.save(*args, 0, profile)['revision']
        pin = store.freeze(*args, rev)['digest']
        adapter = app.Transport(peer, org)
        delivery = t.Delivery(store, adapter)
        gate = t.RuntimeGate(delivery)
        approval = delivery.authorize(*args, pin)
        adapter.binding = (approval['target'], rev, pin)
        adapter.pin = pin
        self.assertEqual(peer.request(dict(op='bind', approval=approval)), {'bound':True})
        gate.prepare(*args, pin, setup['computer'], setup['room'], 'http://127.0.0.1:'+str(setup['port'])+'/')
        self.assertEqual(gate.onboard(*args, seen=pin)['state'], 'start_requested')
        until = time.monotonic()+32
        while not gate.observe(*args, seen=pin)['chat_available']:
            self.assertLess(time.monotonic(), until)
            time.sleep(.35)
        proof.update(config=pin, revision=rev, online=True, computer=setup['computer'])

    def relay(self, peer, engine, app, proof):
        proof.update(stage='authorized_query', model=app.model.PIN, model_requests=0)
        deadline = time.monotonic()+34
        for role in ('user','tool'):
            while True:
                work = peer.request({'op':'model_take'})['work']
                if work is not None:
                    break
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.10)
            self.assertEqual(work['messages'][-1]['role'], role)
            if role == 'user':
                self.assertEqual(work['messages'][-1]['content'], '汇总本周销售，按退款日扣除')
            response = app.model.infer(engine, work['messages'])
            proof['model_requests'] += 1
            self.assertEqual(peer.request(dict(op='model_finish', id=work['id'], answer=response)), {'recorded':True})

    def audit(self, record, proof, spec):
        obs = record['private']
        self.assertEqual(obs['package']['service_sha256'], spec['employee'])
        self.assertEqual(obs['package']['runtime_sha256'], proof['pins']['runtime'])
        self.assertEqual(obs['installed']['config_sha256'], proof['config'])
        self.assertEqual(obs['online']['computer'], proof['computer'])
        self.assertGreater(obs['online']['heartbeats'], 0)
        self.assertTrue(obs['online']['readonly'] and obs['worker_gone'])
        self.assertTrue(obs['A-sales_broker_shutdown']['socket_gone'])
        self.assertFalse(obs['A-sales_broker_shutdown']['forced'])
        self.assertEqual(obs['names'], {'A-peer':'同名联系人', 'A-backup':'同名联系人'})
        positive, final = obs['authorized'], obs['revoked']
        self.assertEqual(positive['net'], '按退款日扣除，本周销售净额 200 元。')
        self.assertTrue(positive['denied_self'] and positive['quoted'] and positive['history_equal'])
        self.assertEqual(positive['group_members'], ['A-backup','A-peer','A-sales','A-viewer'])
        for phase in (positive, final):
            self.assertTrue(phase['viewer_public_only'])
            self.assertEqual(len(phase['blocked']), 2)
            self.assertTrue(all(code in (403,404) for code in phase['blocked']))
        self.assertEqual(final['membership_removed'], 200)
        self.assertIn(final['owner_status'], (401,403,404))
        self.assertTrue(all(final[k] for k in ('queued_while_stopped','same_pending','no_new_reply','worker_exited','not_claimed')))
        self.assertNotEqual(final['stale'], positive['confirm'])
        self.assertEqual(final['pending'][0], [positive['origin'],positive['ask'],positive['confirm'],positive['reply']])
        self.assertEqual(final['pending'][1], [final['origin'],final['ask'],None,None])
        events = [obs['event_'+str(i)] for i in range(sum(k.startswith('event_') for k in obs))]
        self.assertFalse(any(e['stage'] in ('refused','failed') for e in events))
        self.assertEqual([(e['mid'],e['action']) for e in events if e['stage']=='receive'], [
            (positive['origin'],'ask'), (positive['namesake'],'restricted'),
            (positive['confirm'],['deliver',positive['origin']]), (final['origin'],'ask')])
        turn, = [e for e in events if e['stage']=='turn']
        call, = turn['calls']
        self.assertEqual(turn['mid'], positive['confirm'])
        self.assertEqual((turn['finish'],turn['sdk_exit'],turn['history_pairs']), ('completed',0,0))
        self.assertEqual(obs['model']['origins'], [turn['mid'],turn['mid']])
        self.assertEqual((proof['model_requests'],obs['model']['paid_calls']), (2,0))
        self.assertEqual(obs['model']['results'][0]['id'], call['id'])
        self.assertEqual(call['view'], 'total')
        self.assertEqual(call['result'], dict(sales=230,refunds=30,net=200))
        self.assertEqual(call['data_reads'], {'sales.csv':1,'refunds.csv':1})
        self.assertTrue(call['audit'][0]['allow'] and not call['is_error'])
        self.assertTrue(all(a['callId']==call['id'] and a['revision']==proof['revision'] and a['sessionId']==turn['session'] for a in call['audit']))
        proof.update(namesake_blocked=True, viewer=positive['blocked'], owner_after=final['owner_status'],
                     released=1, stale_released=0, queries=1, worker_exited=True)


if __name__ == '__main__':
    unittest.main()
