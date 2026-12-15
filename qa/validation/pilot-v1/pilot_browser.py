import json,shutil,subprocess as sp,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
def check(ok,code):
    if not ok:raise ValueError(code)

def exercise(origin,grant,im,peer,room,nonce,tmp,rec):
    args=dict(origin=origin,grant=grant,im=im,peer=peer,room=room,other=rec['roster']['other'],temp=str(tmp),org=rec['roster']['tenant'],emp='A-sales',nonce=nonce,profile=dict(host='A-test-linux',owner='A-backup'))
    proc=sp.run([shutil.which('node'),str(Path(__file__).with_name('ui.mjs'))],input=json.dumps(args).encode(),capture_output=True,timeout=315)
    check(proc.stdout,'NO_BROWSER_RECEIPT');v=json.loads(proc.stdout);rec['browser']=v
    if proc.returncode or v.get('stage')!='done':raise ValueError(v.get('error','BROWSER_FAILED'))
    return v

def reconcile(rec):
    o,b=rec['private'],rec['browser'];win=rec['windows'];pin=rec['pin'];roster=rec['roster'];sha=lambda x:hashlib.sha256(x.encode()).hexdigest()
    check(o['ready']['digest']==pin==o['worker']['digest'] and o['ready']['computer']==roster['computer'] and o['ready']['room']==roster['room'] and o['ready']['revision']==2 and o['worker_gone'] and o['native']['heartbeats']>0,'INSTALLED_WORKER')
    check([c['op'] for c in win['calls'] if c['op'] in ('apply','activate','retire')]==['apply','activate','retire'] and win['control']['frozen']==[[roster['tenant'],'A-sales',2,pin]],'DEPLOYMENT')
    check(o['installed']['config_sha256']==pin and o['live_device']['last_seen']>o['native']['initial']['last_seen'],'LIVE_DEVICE')
    check(b['owner']=='A-backup' and b['checks'] and b['retireHTTP']==200 and b['deniedStatus']==410,'BROWSER_OPERATIONS')
    ids=b['ids'];a=b['chats']['owner']
    p=b['chats']['peer']
    check(len(set(ids))==len(ids)==6 and len(a)==11 and len(p)==2 and [r['author'] for r in a]==['A-backup','A-sales']*4+['A-sales','A-backup','A-sales'],'ORIGINS')
    check([r['id'] for r in a[:8:2]]==ids[:4]==[r['quote'] for r in a[1:8:2]],'NATIVE_QUOTES')
    check(b['peer']=='A-peer' and [r['author'] for r in p]==['A-peer','A-sales'] and p[0]['id']==p[1]['quote']==ids[4] and
          a[8]['id']==b['ask']==a[9]['quote'] and a[8]['quote'] is None and a[9]['id']==a[10]['quote']==ids[5] and
          a[9]['body']=='按退款日扣除' and a[10]['body']=='已按确认的退款口径将净额回复给原提问人。' and
          p[1]['body']=='按退款日扣除，本周销售净额 200 元。','LIMITED_FEEDBACK')
    check(b['historyAfter']==a and o['native']['sql']==o['native']['member']==[dict(id=r['id'],author=r['author'],quote=r['quote'],sha=sha(r['body'])) for r in a],'HISTORY')
    check(o['peer_native']['sql']==o['peer_native']['member']==[dict(id=r['id'],author=r['author'],quote=r['quote'],sha=sha(r['body'])) for r in p],'PEER_PRIVACY')
    events=[o['event_'+str(i)] for i in range(sum(k.startswith('event_') for k in o))]
    turns=[e for e in events if e['stage']=='turn']
    check([(t['mid'],t['history_pairs'],t['model_requests'],t['sdk_exit']) for t in turns]==[(ids[i],i,1 if i<2 else 2,0) for i in range(4)]+[(ids[5],0,2,0)],'EMPLOYEE_TURNS')
    check([e['rid'] for e in events if e['stage']=='posted']==[r['id'] for r in a[1:8:2]]+[a[8]['id'],p[1]['id'],a[10]['id']],'POST_ONCE')
    check(o['model']['origins']==[t['mid'] for t in turns for _ in range(t['model_requests'])],'MODEL_ORIGINS')
    results=o['model']['results'];marker='青禾'+roster['tenant'][-4:]
    for i in range(2):
        check(results[i]['text_sha']==sha(a[i*2+1]['body']) and marker in a[i*2+1]['body'],'UNSCRIPTED_MODEL_TEXT')
    check(marker not in a[2]['body'] and a[1]['body']!=a[0]['body'] and a[3]['body']!=a[2]['body'],'CONTEXT_FOLLOWUP')
    expected=json.loads((ROOT/'qa/fixtures/sales-week/expected.json').read_bytes())
    calls=[c for t in turns for c in t['calls']]
    check([c['result'] for c in calls]==[expected['total'],expected['byRegion'],expected['total']] and all(c['data_reads']=={'sales.csv':1,'refunds.csv':1} for c in calls),'REPORT_READBACK')
    check('销售 230 元，退款 30 元，净额 200 元' in a[5]['body'] and all(k in a[7]['body'] for k in ('华东：销售 150 元，退款 20 元，净额 130 元','华南：销售 80 元，退款 10 元，净额 70 元')),'AMOUNTS')
    check([r['id'] for r in results if 'selection' in r]==[c['id'] for c in calls] and rec['local_model']['remote_calls']==0,'SDK_CALL_ID')
    check(rec['local_model']['accepted']==8,'MODEL_COUNT')
    from pilot_bundle import PINS
    ops=[o['maintenance_'+str(i)] for i in range(1,5)]
    check([v['action'] for v in ops]==['pause','resume','upgrade','rollback'] and b['pausedHTTP']==423 and
          [v['state'] for v in b['maintenance']]==['paused','running','running','running'],'OPERATOR_UI')
    check(len({v['request_id'] for v in ops})==4 and [v['generation'] for v in ops]==[1,2,3,4],'CONTROL_CLAIMS')
    check([v['confirmed'] for v in ops]==[1,1,2,4] and [v['steps'] for v in ops]==[['stopped'],['started']]+[['stopped','installed','started','verified']]*2,'CONTROL_STEPS')
    check(len({v['after']['storage'] for v in ops})==1 and all(v['inodes']==ops[0]['inodes'] and v['inodes'][0]==o['worker']['state'] for v in ops),'STORAGE')
    for i,v in enumerate(ops):
        before,after=v['before'],v['after'];ver=['1.0.0','1.0.0','1.0.1','1.0.0'][i]
        check(after['package']==PINS[ver] and before['anchor']==after['anchor'] and before['storage']==after['storage'] and
              before['process']!=after['process'] and after['online']==(i!=0) and after['computer']==roster['computer'] and
              after['profile']==pin and after['target']['tenant']==roster['tenant'],'SLOT_READBACK')
        if i:check(ops[i-1]['after']['process']==before['process'],'SAME_EMPLOYEE')
    check(ops[0]['after']['anchor']==ops[1]['before']['anchor'] and len({v['after']['process'] for v in ops})==4,'NO_DUAL_START')
    check('按净额从高到低' in a[7]['body'] and a[7]['body'].index('华东')<a[7]['body'].index('华南'),'NEW_PROGRAM_BEHAVIOR')
    d,=win['departures'];r,=[c for c in o['receiver_calls'] if c['op']=='retire']
    check(r['signed'] and r['digest']==pin and d['request_id']==r['request_id']==r['ack']['request_id'] and d['employee']=='A-sales' and d['state']=='departed' and d['checks']==r['ack']['checks'] and len(d['checks'])==6 and all(d['checks'].values()),'SIGNED_RETIREMENT')
    p=o['retired_in_session'];check(p['device_status']==401 and p['history_count']==len(a) and all(p[k] is True for k in ('worker_gone','workspace_absent','install_absent','credential_absent','departed','device_revoked','history_equal','fence','shared_parents')),'CLEAN_BEFORE_EXIT')
    check(all(rec['cleanup'].values()) and rec['private_exit']==0 and all(rec[k]['closed'] and rec[k]['anonymous_denied'] for k in ('member_entry','peer_entry')),'CLEANUP')
