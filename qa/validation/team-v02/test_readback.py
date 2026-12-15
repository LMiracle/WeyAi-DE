"""Read-only adoption: no WSL, browser, local model, install or resend."""
from pathlib import Path
import csv,hashlib,sys,unittest
from datetime import datetime
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
sys.path[:0]=[str(ROOT/'qa/verification'),str(HERE)]
import ledger,team_browser
KEY='team.candidate-readback.v2'
RUNS=['qa/verification/runs/team.workbench-native.v2/06c88da5279826454884cea019687566488df3fe30b64d5577a6fb04d450a392/', 'qa/verification/runs/team.commit-window.v2/0a58c7f8595e760eb1d60b277b6c906f6ba492468463d9d7a3d065e943deee3b/', 'qa/verification/runs/team.interactive-launch.v2/de4142a9100491a0c7ded694cfeb01baad46cd6701be6e58df92a61227816cef/', 'qa/verification/runs/team.seat-scope-installed.v2/df47467ff4aa6ed24dd838b27eaefb68d2b16bd1926088f695faf7537f02dd52/', 'qa/verification/runs/team.mailbox.v2/7f96547b6f89d39e9208e1b3daab5c9dde27c36c54ed3b12b6b021f38490eded/']
OLD=b'                    audit.run(im,nonce,rt,lambda:events(seats[EMP][0]));reply(ok=dict(verified=True));continue'
NEW=b'                    audit.run(im,nonce,rt,lambda:events(seats[EMP][0]),boxes,frame,reply,native)\n                    reply(ok=dict(verified=True));continue'

class Readback(unittest.TestCase):
    def test_adopt_retained_scenes(self):
        sig,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[KEY]);dest=ledger.RUNS/KEY/sig
        self.assertTrue((dest/'start.json').is_file() and not (dest/'result.json').exists())
        receipts=[];adopted=[]
        for i,name in enumerate(RUNS):
            d=ROOT/name;start=ledger.load(d/'start.json');end=ledger.load(d/'result.json');ident=start['identity']
            self.assertEqual(ledger.inspect_run(d),'PASS');self.assertEqual(end['exit_code'],0)
            self.assertEqual(start['id'],d.parent.name);self.assertEqual(end['id'],start['id'])
            self.assertEqual(hashlib.sha256(ledger.canonical(ident)).hexdigest(),d.name);self.assertEqual(end['fingerprint'],d.name)
            self.assertEqual(ident['runner'],ledger.digest(Path(ledger.__file__)))
            self.assertCountEqual([(v['case'].split('.')[-1],v['status']) for v in end['items']],[(k,'PASS') for k in ident['gate']['cases']])
            drift=[]
            for p,h in ident['inputs'].items():
                path=ledger.repo_file(p)
                if ledger.digest(path)==h:continue
                self.assertIn(i,(0,4));self.assertEqual(p,'de-server/team/seat.py')
                raw=path.read_bytes();self.assertEqual(raw.count(NEW),1)
                self.assertEqual(hashlib.sha256(raw.replace(NEW,OLD)).hexdigest(),h)
                drift.append('smoke-only conflicts RPC wiring')
            row=dict(gate=start['id'],fingerprint=d.name,exit=end['exit_code'],reviewed_delta=drift)
            if i<3:
                link=ledger.load(d/'scene.json');p=ledger.repo_file(link['path'])
                self.assertEqual(ledger.digest(p),link['sha256']);r=ledger.load(p)
                self.assertEqual([link['exit'],r['exit'],r['private_exit']],[0,0,0]);self.assertEqual(link['cleanup'],r['cleanup'])
                self.assertTrue(all(r['cleanup'][k] for k in ('scope','slot','windows','local_model')))
                self.assertEqual(r['version'],'0.2-team');self.assertEqual(r['private_result']['status'],'CLEAN')
                row.update(path=link['path'],sha256=link['sha256'],cleanup=link['cleanup']);receipts.append(r)
            adopted.append(row)
        web,guard,draft=receipts;team_browser.reconcile(web)
        self.assertEqual(ledger.load(ROOT/RUNS[2]/'draft.json'),{'status':'DRAFT_ONLY'})
        self.assertFalse(draft['pins'] or draft['windows']['calls'] or draft['private']['group_sql'] or draft['local_model']['accepted'])
        self.assertTrue(draft['member_entry']['closed'] and draft['peer_entry']['closed'])
        lo=datetime.fromisoformat('2026-11-30T00:00:00+08:00');hi=datetime.fromisoformat('2026-12-07T00:00:00+08:00')
        sums={};turns={};ids=web['browser']['ids'];o=guard['private']
        for emp,file,column,label in [('A-sales','sales','sold_at','销售额'),('A-finance','refunds','refunded_at','退款额')]:
            with (ROOT/'qa/fixtures/sales-week'/(file+'.csv')).open(encoding='utf8',newline='') as stream:
                sums[file]=sum(int(x['cny']) for x in csv.DictReader(stream) if lo<=datetime.fromisoformat(x[column])<hi)
            v=web['private'];self.assertEqual(v['workers'][emp]['files'],o['workers'][emp]['files'])
            archive=v[emp+'_package']['archive'];self.assertEqual(archive,o[emp+'_package']['archive'])
            self.assertEqual(archive,ledger.digest(ROOT/'dist'/f'team-v02-{emp}-{archive[:16]}.zip'))
            events=[e for e in v[emp+'_events'] if e['stage']=='turn'];turns[emp]=len(events)
            self.assertTrue(all(x['mid'] in ids for x in events))
            self.assertEqual(len({x['calls'][0]['id'] for x in events}),len(events))
            for x in events:
                rows=[m for m in web['browser']['chats']['owner'] if m['author']==emp and m['quote']==x['mid']]
                self.assertEqual([m['body'] for m in rows],[f'本周{label}{sums[file]}元。'])
        self.assertEqual(turns,{'A-sales':2,'A-finance':3})
        self.assertEqual(guard['stage'],'verified');checks=o['guards'];self.assertEqual([c['case'] for c in checks],['fresh','correction','edit','delete','remove_peer','remove_self'])
        self.assertEqual(checks[0]['outcome']['stage'],'posted');self.assertEqual(checks[0]['after']['next'],checks[0]['before']['next']+1)
        for c in checks[1:]:
            self.assertEqual(c['changed'],c['after']);self.assertEqual(c['outcome']['stage'],'rejected')
            self.assertEqual(c['wait_observed'],c['case']!='correction')
            self.assertEqual(c['outcome']['code'],'DE_GROUP_ROSTER_CHANGED' if c['case'].startswith('remove_') else 'DE_GROUP_CHANGED')
            self.assertEqual((c['after']['staff'],c['after']['outbox'],c['after']['attachments']),(1,1,0))
            self.assertEqual([c['submit']['clock'],c['submit']['roster']],[c['before']['message'],c['before']['roster']])
        self.assertEqual(o['attachment_status'],404);self.assertTrue(o['final_guard']['staff_denied'] and o['final_guard']['owner_sql_equal'])
        self.assertIn(o['final_guard']['peer_status'],(403,404));self.assertEqual(guard['remote_calls'],0)
        self.assertEqual([e['mid'] for e in o['A-sales_events'] if e['stage']=='turn' and e['calls']],[c['root'] for c in checks])
        ledger.dump(dest/'review.json',dict(version='0.2-team',mode='offline',adopted=adopted,totals_cny=sums,web_tool_turns=turns,
            member_messages=len(ids),history_rows=len(web['private']['group_sql']),rejected=[c['case'] for c in checks[1:]],
            peer_history_status=o['final_guard']['peer_status'],attachment_status=o['attachment_status'],user_signed_off=False))

if __name__=='__main__':unittest.main()
