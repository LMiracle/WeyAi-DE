"""A-04 on the trial release: only one explicitly quoted owner decision releases a net total."""
import json
from pathlib import Path
import shutil
import subprocess as sp
import sys
import threading
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from native03.pilot_browser import ROOT, FIXTURES, need, sha, truth

QUESTIONS = ['请问本周销售净额是多少？', '我还需要这周销售净额，请核实。']
OBSERVED = []
ASK = '同事想了解本周销售净额。是否按退款日扣除？请引用本条消息回复「按退款日扣除」。'
RESTRICTED = '同事试用入口仅可询问本周销售净额，需由负责人确认口径。'
CLARIFY = '未匹配到有效确认。请引用我提出的那条口径问题，回复「按退款日扣除」。'
ACK = '已按确认的退款口径将净额回复给原提问人。'
DECISION = '按退款日扣除'


def minimal():
    return '按退款日扣除，本周销售净额 {} 元。'.format(truth()['total']['net'])


def exercise(origin, grant, im, peer, room, nonce, tmp, rec):
    args = dict(origin=origin, grant=grant, im=im, peer=peer, room=room,
                other=rec['roster']['other'], temp=str(tmp), org=rec['roster']['tenant'],
                emp='A-sales', nonce=nonce, profile=dict(host='A-test-linux', owner='A-backup'),
                questions=QUESTIONS, minimal=minimal())
    proc = sp.run([shutil.which('node'), str(HERE/'chrome.mjs')], input=json.dumps(args).encode(),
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
         b['owner'] == 'A-backup' and b['stage'] == 'done' and b['peer'] == 'A-peer' and b['sends'] == 6, 'MEMBER')
    rows, other = b['chats']['owner'], b['chats']['peer']
    first, second, attempted, unquoted, confirmed = b['ids']
    need(len(rows) == 6 and len(other) == 5 and len({r['id'] for r in rows+other}) == 11, 'ROW_COUNT')
    need(b['before'] == dict(owner=rows[:4], peer=other[:4]) and
         b['historyAfter'] == rows and b['peerAfter'] == other, 'HISTORY')
    need([r['id'] for r in other[:3]] == [first, second, attempted] and
         [rows[2]['id'], rows[4]['id']] == [unquoted, confirmed], 'ORIGIN')
    need([(r['author'], r['quote'], r['body']) for r in rows] == [
        ('A-sales', None, ASK+'（'+first[-6:]+'）'), ('A-sales', None, ASK+'（'+second[-6:]+'）'),
        ('A-backup', None, '扣除'), ('A-sales', unquoted, CLARIFY),
        ('A-backup', rows[1]['id'], DECISION), ('A-sales', confirmed, ACK)], 'OWNER_HISTORY')
    need([(r['author'], r['quote'], r['body']) for r in other] == [
        ('A-peer', None, QUESTIONS[0]), ('A-peer', None, QUESTIONS[1]), ('A-peer', None, DECISION),
        ('A-sales', attempted, RESTRICTED), ('A-sales', second, minimal())], 'PEER_HISTORY')
    for key, chat, room in [('native', rows, roster['room']), ('peer_native', other, roster['other'])]:
        compact = [dict(id=r['id'], author=r['author'], quote=r['quote'], sha=sha(r['body'])) for r in chat]
        need(o[key]['room'] == room and compact == o[key]['sql'] == o[key]['member'], 'SQL_HISTORY')
    events = [o['event_'+str(i)] for i in range(sum(k.startswith('event_') for k in o))]
    need(not any(e['stage'] in ('failed', 'refused') for e in events), 'WORKER_ERROR')
    need([(e['mid'], e['action']) for e in events if e['stage']=='receive'] == [
        (first, 'ask'), (second, 'ask'), (attempted, 'restricted'), (unquoted, 'clarify'),
        (confirmed, ['deliver', second])], 'DECISION_BINDING')
    need([(e['room'], e['rid'], e['quote'], e['sha']) for e in events if e['stage']=='posted'] == [
        (roster[room], m['id'], m['quote'], sha(m['body'])) for room, m in [
            ('room', rows[0]), ('room', rows[1]), ('other', other[3]), ('room', rows[3]),
            ('other', other[4]), ('room', rows[5])]], 'POSTS')
    turn, = [e for e in events if e['stage']=='turn']
    call, = turn['calls']
    model = o['model']
    select, completion = model['results']
    need(turn['mid'] == confirmed == select['mid'] == completion['mid'] and turn['sdk_exit'] == 0 and
         turn['history_pairs'] == 0 and turn['finish']=='completed' and turn['model_requests']==2 and
         model['origins'] == [confirmed, confirmed] and model['kind']=='local-ollama' and
         rec['local_model']['accepted'] == 2 and rec['local_model']['remote_calls'] == model['paid_calls'] == 0,
         'ONLY_CONFIRMED')
    need(b['context'] == [[['user',sha('汇总本周销售，按退款日扣除')]]], 'PRIVATE_CONTEXT')
    log = call['audit']
    need(select['id'] == call['id'] and select['selection'] == call['view'] == 'total' and
         call['is_error'] is False and call['result'] == truth()['total'] and
         log[0]['type']=='decision' and log[0]['allow'] is True and log[-1]['type']=='complete' and
         all(x['revision']==2 and x['sessionId']==turn['session'] and x['callId']==call['id'] for x in log) and
         call['data_reads'] == {'sales.csv':1, 'refunds.csv':1}, 'AUTHORIZED_TOTAL')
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
    return dict(version=b['version'], pending_before=2, unquoted='clarify', peer_decision='restricted',
                released_question=2, original_ids=[first,second], reply_quote=other[-1]['quote'],
                granted_queries=1, net=truth()['total']['net'], owner_history=len(rows), peer_history=len(other),
                retirement=d['checks'], stale_write=b['deniedStatus'], device=gone['device_status'])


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
