"""External Chrome operator for A-03. Loaded only by the fresh extraction's test entry."""
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess as sp
import sys
import threading
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
FIXTURES = ROOT / 'qa/fixtures/sales-week'
QUESTIONS = ['你好', '汇总本周销售', '再按区域拆开']
OBSERVED = []


def need(ok, code):
    if not ok:
        raise ValueError(code)


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def truth():
    # Independent aggregation: refund time controls inclusion, even on a prior-week order.
    def rows(name):
        with (FIXTURES/name).open(encoding='utf-8', newline='') as f:
            return list(csv.DictReader(f))

    sales = rows('sales.csv')
    region = {s['order']: s['region'] for s in sales}
    values = {name: dict(sales=0, refunds=0) for name in set(region.values())}
    for items, field, when in [(sales, 'sales', 'sold_at'), (rows('refunds.csv'), 'refunds', 'refunded_at')]:
        for item in items:
            if '2026-11-30' <= item[when][:10] < '2026-12-07':
                values[region[item['order']]][field] += int(item['cny'])
    for row in values.values():
        row['net'] = row['sales'] - row['refunds']
    result = dict(basis='refund_at_in_window', byRegion=values,
                  total={k: sum(row[k] for row in values.values()) for k in ('sales', 'refunds', 'net')})
    need(result == json.loads((FIXTURES/'expected.json').read_bytes()), 'FIXTURE_MISMATCH')
    return result


def expected(result):
    def amounts(row):
        return '销售 {sales} 元，退款 {refunds} 元，净额 {net} 元。'.format(**row)
    return ['本周按退款日扣除：' + amounts(result['total']),
            '本周按退款日扣除：'+''.join('\n'+k+'：'+amounts(result['byRegion'][k]) for k in ('华东', '华南'))]


def exercise(origin, grant, im, peer, room, nonce, tmp, rec):
    args = dict(origin=origin, grant=grant, im=im, peer=peer, room=room,
                other=rec['roster']['other'], temp=str(tmp), org=rec['roster']['tenant'],
                emp='A-sales', nonce=nonce, profile=dict(host='A-test-linux', owner='A-backup'),
                expected=expected(truth()))
    proc = sp.run([shutil.which('node'), str(HERE/'owner.mjs')], input=json.dumps(args).encode(),
                  capture_output=True, timeout=295)
    need(proc.stdout, 'NO_BROWSER_RECEIPT')
    b = rec['browser'] = json.loads(proc.stdout)
    b['context'] = list(OBSERVED)
    need(proc.returncode == 0 and b.get('stage') == 'done', b.get('error', 'BROWSER_FAILED'))
    return b


def audit(rec):
    b, o, win = rec['browser'], rec['private'], rec['windows']
    roster, pin, ready = rec['roster'], rec['pin'], o['ready']
    native = o['native']
    need(o['worker']['readonly'] and ready['im_online'] and ready['heartbeat'] and
         ready['digest'] == pin == o['installed']['config_sha256'] == o['worker']['digest'] and
         ready['tenant'] == roster['tenant'] and ready['employee'] == 'A-sales' and ready['revision'] == 2 and
         win['control']['frozen'] == [[roster['tenant'], 'A-sales', 2, pin]] and
         ready['room'] == roster['room'] == native['room'] and
         ready['computer'] == roster['computer'] == native['computer'] and native['heartbeats'] > 0 and
         o['live_device']['last_seen'] > native['initial']['last_seen'], 'LIVE_INSTALL')
    need([c['op'] for c in win['calls'] if c['op'] in ('apply', 'activate', 'retire')] ==
         ['apply', 'activate', 'retire'] and not any(k.startswith('maintenance_') for k in o) and
         '程序 1.0.0' in b['version'], 'DEFAULT_PROGRAM')
    need(native['member_identity'] == dict(id='A-backup', workspace='A', role='member') and
         b['owner'] == 'A-backup' and b['stage'] == 'done' and b['sends'] == 4, 'MEMBER')
    rows, ids = b['chats']['owner'], b['ids']
    need(len(rows) == len({r['id'] for r in rows}) == 6 and len(ids) == 3 and
         [r['author'] for r in rows] == ['A-backup', 'A-sales']*3 and
         all(r['quote'] is None for r in rows[::2]) and [r['body'] for r in rows[::2]] == QUESTIONS and
         [r['id'] for r in rows[::2]] == ids == [r['quote'] for r in rows[1::2]], 'NATIVE_QUOTES')
    compact = [dict(id=r['id'], author=r['author'], quote=r['quote'], sha=sha(r['body'])) for r in rows]
    need(b['historyAfter'] == rows and native['sql'] == native['member'] == compact and
         o['peer_native']['member'] == o['peer_native']['sql'] == [], 'MEMBER_SQL')
    events = [o['event_'+str(i)] for i in range(sum(k.startswith('event_') for k in o))]
    need(not any(e['stage'] in ('failed', 'refused') for e in events), 'WORKER_ERROR')
    turns = [e for e in events if e['stage'] == 'turn']
    need([(t['mid'], t['history_pairs'], t['model_requests'], t['sdk_exit']) for t in turns] ==
         [(ids[i], i, 2 if i else 1, 0) for i in range(3)] and
         all(t['finish'] == 'completed' and t['runtime_name'] == 'deepseek-harness-sdk-runtime' for t in turns), 'TURNS')
    need([(e['room'], e['quote'], e['rid'], e['sha']) for e in events if e['stage'] == 'posted'] ==
         [(ready['room'], r['quote'], r['id'], r['sha']) for r in compact[1::2]], 'POSTED_ONCE')
    context = [['user' if i%2 == 0 else 'assistant', r['sha']] for i, r in enumerate(compact)]
    need(b['context'] == [context[:n] for n in (1, 3, 5)], 'MODEL_HISTORY')
    model = o['model']
    origins = [ids[0], ids[1], ids[1], ids[2], ids[2]]
    answers = model['results']
    need(model['kind'] == 'local-ollama' and model['name'] == 'qwen2.5:1.5b' and
         rec['local_model']['accepted'] == len(origins) and model['paid_calls'] == rec['local_model']['remote_calls'] == 0 and
         model['origins'] == origins == [item['mid'] for item in answers], 'MODEL_ORIGINS')
    need(not turns[0]['calls'] and answers[0]['text_sha'] == compact[1]['sha'] and
         rows[1]['body'].strip() and '本次未能核实结果' not in rows[1]['body'], 'GREETING')
    result = truth()
    need([row['body'] for row in rows[3::2]] == expected(result), 'DISPLAYED_AMOUNTS')
    calls = []
    for i, (view, key) in enumerate([('total', 'total'), ('region', 'byRegion')], 1):
        turn = turns[i]
        call, = turn['calls']
        selection = answers[2*i-1]
        need(selection['id'] == call['id'] and selection['selection'] == call['view'] == view and
             call['is_error'] is False and call['result'] == result[key], 'TOOL_RESULT')
        log = call['audit']
        need(log[0]['type'] == 'decision' and log[0]['allow'] is True and log[-1]['type'] == 'complete' and
             all(x['revision'] == 2 and x['sessionId'] == turn['session'] and x['callId'] == call['id'] for x in log) and
             sorted((e['type'], e['file']) for e in log[1:-1]) ==
             sorted((op, f) for op in ('data-open', 'data-read') for f in ('sales.csv', 'refunds.csv')) and
             call['data_reads'] == {'sales.csv': 1, 'refunds.csv': 1}, 'GRANTED_READS')
        calls.append(call['id'])
    need(len(set(calls)) == 2, 'CALL_REUSE')
    d, = win['departures']
    r, = [c for c in o['receiver_calls'] if c['op'] == 'retire']
    need(r['signed'] and r['digest'] == pin and d['request_id'] == r['request_id'] == r['ack']['request_id'] and
         d['employee'] == 'A-sales' and d['state'] == 'departed' and d['checks'] == r['ack']['checks'] and
         len(b['checks']) == len(d['checks']) == 6 and all(d['checks'].values()), 'DEPARTURE')
    gone = o['retired_in_session']
    need(b['retireHTTP'] == 200 and b['deniedStatus'] == 410 and gone['device_status'] == 401 and
         gone['history_count'] == len(rows) and all(gone[k] is True for k in ('worker_gone','workspace_absent',
         'install_absent','credential_absent','departed','device_revoked','history_equal','fence','shared_parents')), 'RETIREMENT')
    need(o['worker_gone'] and rec['closed'] and rec['exit'] == rec['private_exit'] == 0 and
         all(rec['cleanup'][k] for k in ('scope', 'slot', 'windows', 'local_model')) and
         all(rec[k]['closed'] and rec[k]['anonymous_denied'] for k in ('member_entry','peer_entry')), 'CLEANUP')
    return dict(version=b['version'], questions=QUESTIONS, model_history_pairs=[t['history_pairs'] for t in turns],
                quotes=len(ids), quote_preview=b['quoteVisible'], calls=len(calls), totals=result,
                history=gone['history_count'], retirement=d['checks'], stale_write=b['deniedStatus'], device=gone['device_status'])


def reconcile(rec):
    audit(rec)


if __name__ == '__main__':
    # Only substitute the external QA operator; all product imports resolve to the pinned extraction.
    base = Path.cwd().resolve()
    need(base.parent == ROOT.parent and base.name.startswith('WeyAi-DE-check-'), 'NOT_ISOLATED')
    sys.path.insert(0, str(base/'de-server/pilot'))
    import launch
    need(launch.ROOT == base and launch.payload.DIGEST == launch.payload.PINS['1.0.0']['sha256'], 'DEFAULT')
    with zipfile.ZipFile(base/'dist'/('pilot-v1-'+launch.payload.DIGEST[:16]+'.zip')) as package:
        for name in ('sales.csv', 'refunds.csv'):
            need(package.read(name) == (FIXTURES/name).read_bytes(), 'PACKAGED_CSV')
    truth()
    # Only record role + hash at the actual inference boundary, never prompt data or credentials.
    code = launch.model.infer.__code__
    def observe(frame, event, arg):
        if event == 'call' and frame.f_code is code:
            messages = frame.f_locals['messages']
            if messages[-1]['role'] == 'user':
                OBSERVED.append([[m['role'], sha(m['content'])] for m in messages[1:]])
    sys.modules['pilot_browser'] = sys.modules[__name__]
    threading.setprofile(observe)
    try:
        raise SystemExit(launch.run(smoke=True))
    finally:
        threading.setprofile(None)
