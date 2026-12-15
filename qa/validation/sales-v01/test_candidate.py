"""Read-only acceptance: no network clients, browser, deployment or re-sending."""
import csv
import json
import sys
import unittest
import zipfile
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT / 'qa/verification')]
import ledger
from sales_browser import reconcile

GATE = 'sales.candidate-readback.v1'
BUSINESS = ROOT / 'qa/verification/runs/sales.workbench-two-members.v1/f48b0da9e1310db6930bc71392235068f06de829003a8ced7a24ff65bf84f4eb'
ENTRY = ROOT / 'qa/verification/runs/sales.interactive-launch.v1/f73b14d42fe7b87bce3e48d77c4af06426783e5443bd75eea4d0785b5e219546'
DESK = ROOT / 'qa/verification/runs/sales.private-discussions.v1/2d9f75966ec58dfc7fce99917c354ae67f08e4701887afa84ffa103e5c0d8f7d'
ARCHIVE = ROOT / 'dist/sales-v01-669f5ccff7709347.zip'
LAUNCHER = 'de-server/start-sales.cmd'


def load_scene(folder):
    scene = ledger.load(folder / 'scene.json')
    source = ledger.repo_file(scene['path'])
    if ledger.digest(source) != scene['sha256'] or scene['exit'] != 0:
        raise ValueError('SCENE_CHANGED')
    return ledger.load(source)


def compute_week():
    data = ROOT / 'qa/fixtures/sales-week'
    manifest = ledger.load(data / 'manifest.json')
    start, end = [datetime.fromisoformat(manifest['window'][k]) for k in ('start', 'endExclusive')]
    def rows(name):
        if ledger.digest(data / name) != manifest['files'][name]:
            raise ValueError('INPUT_CHANGED')
        with (data / name).open(encoding='utf-8-sig', newline='') as f:
            return list(csv.DictReader(f))
    sales = rows('sales.csv')
    refunds = rows('refunds.csv')
    # A refund can be inside the week even if its order was paid before the week.
    regions = {row['order']:row['region'] for row in sales}
    by_region = {}
    for name, items, when in [('sales',sales,'sold_at'), ('refunds',refunds,'refunded_at')]:
        for row in items:
            if start <= datetime.fromisoformat(row[when]) < end:
                region = by_region.setdefault(regions[row['order']], dict(sales=0, refunds=0))
                region[name] += int(row['cny'])
    for region in by_region.values():
        region['net'] = region['sales'] - region['refunds']
    total = {k:sum(r[k] for r in by_region.values()) for k in ('sales','refunds','net')}
    return total, by_region


class Candidate(unittest.TestCase):
    def test_same_installed_bytes_original_quotes_and_independent_week(self):
        spec = ledger.load(ledger.HERE/'gates.json')[GATE]
        fp, _ = ledger.fingerprint(spec)
        dest = ledger.RUNS/GATE/fp
        self.assertTrue((dest/'start.json').is_file() and not (dest/'result.json').exists())
        for folder in (BUSINESS,ENTRY,DESK):
            self.assertEqual(ledger.inspect_run(folder),'PASS')
            start = ledger.load(folder/'start.json')
            self.assertEqual(start['fingerprint'], folder.name)
            self.assertEqual(ledger.load(folder/'result.json')['exit_code'],0)
            inputs = start['identity']['inputs']
            drift = {n for n,h in inputs.items() if ledger.digest(ledger.repo_file(n)) != h}
            # Business uses sys.executable directly. The replacement cmd was exercised separately.
            self.assertEqual(drift, {LAUNCHER} if folder == BUSINESS else set())
        trial = load_scene(ENTRY)
        self.assertEqual(ledger.load(ENTRY/'draft.json'),{'status':'DRAFT_ONLY'})
        self.assertEqual(trial['mode'],'interactive')
        self.assertEqual(trial['windows']['calls'],[])
        self.assertEqual(trial['local_model']['accepted'],0)
        rec = load_scene(BUSINESS)
        reconcile(rec)
        for run in (trial,rec):
            self.assertEqual(run['version'],'0.1-sales')
            self.assertTrue(run['closed'] and run['exit']==run['private_exit']==0)
            self.assertTrue(all(run['cleanup'][k] for k in ('windows','scope','slot','local_model')))
            self.assertTrue(all(run[k]['closed'] for k in ('member_entry','peer_entry')))
        b, o = rec['browser'], rec['private']
        self.assertTrue(rec['sales_verified'] and o['worker_gone'])
        self.assertEqual((b['owner'],b['peer']),('A-backup','A-peer'))
        self.assertEqual(o['worker']['uid'],65534)
        self.assertTrue(o['worker']['readonly'])
        self.assertEqual(o['private_install_readback'],rec['windows']['control']['jobs'][0][-1])
        self.assertEqual(o['private_install_readback']['config_sha256'],rec['pin'])
        self.assertEqual(o['package']['service_sha256'],ledger.digest(ARCHIVE))
        self.assertEqual(o['package']['worker_sha256'],ledger.digest(ROOT/'de-client/sales/worker.py'))
        with zipfile.ZipFile(ARCHIVE) as package:
            self.assertIsNone(package.testzip())
            for name,path in [('tenant_worker.py','de-client/sales/worker.py'),('sales.csv','qa/fixtures/sales-week/sales.csv'),('refunds.csv','qa/fixtures/sales-week/refunds.csv')]:
                self.assertEqual(package.read(name),(ROOT/path).read_bytes())
        self.assertGreater(o['native']['final']['last_seen'],o['native']['initial']['last_seen'])
        self.assertEqual(o['native']['computer'],o['ready']['computer'])
        self.assertTrue(o['ready']['im_online'] and o['ready']['heartbeat'])
        events = [o[f'sales_event_{i}'] for i in range(sum(k.startswith('sales_event_') for k in o))]
        turns = [e for e in events if e['stage']=='turn']
        total,regions = compute_week()
        calls = [c for turn in turns for c in turn['calls']]
        self.assertEqual([c['result'] for c in calls], [total,regions,total])
        self.assertEqual([c['view'] for c in calls], ['total','region','total'])
        self.assertTrue(all(t['sdk_exit']==0 and t['finish']=='completed' for t in turns))
        for c in calls:
            self.assertTrue(c['audit'][0]['allow'])
            self.assertTrue(all(r['revision']==o['ready']['revision'] and r['callId']==c['id'] for r in c['audit']))
        origin, question, decision, answer = o['worker_sql']['decisions'][0]
        self.assertEqual([e['stage'] for e in events[-6:]],['receive','posted','receive','turn','posted','posted'])
        self.assertEqual([events[-6]['mid'],events[-5]['rid'],events[-4]['mid'],events[-3]['mid'],events[-2]['rid']],
                         [origin,question,decision,decision,answer])
        self.assertEqual([events[i]['quote'] for i in (-2,-1)], [origin,decision])
        self.assertEqual([events[i]['room'] for i in (-5,-2,-1)], [o['native']['room'],o['peer_native']['room'],o['native']['room']])
        self.assertEqual(o['model']['paid_calls'],0)
        self.assertEqual(o['model']['origins'],[m['mid'] for m in o['model']['results']])
        ledger.dump(dest/'review.json',dict(version=rec['version'], mode='offline_no_replay',
            acceptance='D1-D3 local pilot; A-03 explicit refund basis; A-04 direct chats only',
            business_run=BUSINESS.name, interactive_run=ENTRY.name, service_sha256=ledger.digest(ARCHIVE),
            launcher_sha256=ledger.digest(ROOT/LAUNCHER),revision=o['ready']['revision'],
            independent_total=total, independent_regions=regions, tool_views=[c['view'] for c in calls],
            model_adapter_requests=rec['local_model']['accepted'], paid_calls=o['model']['paid_calls'],
            native_messages={k:len(v) for k,v in b['chats'].items()},
            quotes_and_history_verified=True,cleanup_confirmed=True,user_signoff=False,formal_M5=False))

if __name__=='__main__':
    unittest.main()
