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
    check([c['op'] for c in win['calls'] if c['op'] in ('apply','activate')]==['apply','activate'] and win['control']['frozen']==[[roster['tenant'],'A-sales',2,pin]],'APPROVED_ONCE')
    for role,key in [('owner','native'),('peer','peer_native')]:
        check(rec['member_entry' if role=='owner' else 'peer_entry']['closed'],'ENTRY_CLEANUP')
        rows=b['chats'][role]
        check(o[key]['sql']==o[key]['member']==[dict(id=r['id'],author=r['author'],quote=r['quote'],sha=sha(r['body'])) for r in rows],'HISTORY')
    a=b['chats']['owner'];p=b['chats']['peer'];ids=b['ids'];check(len(ids)==len(set(ids))==5 and len(a)==9 and len(p)==2,'COUNTS')
    check([a[i]['id'] for i in (0,2,4)]+[p[0]['id'],a[7]['id']]==ids and [r['author'] for r in a]==['A-backup','A-sales']*3+['A-sales','A-backup','A-sales'] and [r['author'] for r in p]==['A-peer','A-sales'],'ORIGINS')
    check([a[i]['body'] for i in (0,2,4)]+[p[0]['body'],a[7]['body']]==['你好','汇总本周销售，按退款日扣除','再按区域拆开','本周销售净额是多少？','按退款日扣除'],'QUESTIONS')
    check([a[i]['quote'] for i in (1,3,5,6,7,8)]==ids[:3]+[None,b['ask'],ids[4]] and a[6]['id']==b['ask'] and p[1]['quote']==ids[3],'QUOTES')
    check(a[8]['body']=='已按确认的退款口径将净额回复给原提问人。' and p[1]['body']=='按退款日扣除，本周销售净额 200 元。','LIMITED_FEEDBACK')
    check(o['worker_sql']['decisions']==[[ids[3],b['ask'],ids[4],p[1]['id']]] and sorted(x[0] for x in o['worker_sql']['claims'])==sorted(ids),'DECISIONS')
    events=[o['sales_event_'+str(i)] for i in range(sum(k.startswith('sales_event_') for k in o))]
    turns=[e for e in events if e['stage']=='turn'];check([(t['mid'],t['history_pairs'],t['model_requests']) for t in turns]==[(ids[0],0,1),(ids[1],1,2),(ids[2],2,2),(ids[4],0,2)],'TURN_ORDER')
    expected=json.loads((ROOT/'qa/fixtures/sales-week/expected.json').read_bytes())
    calls=[c for t in turns for c in t['calls']];check([c['result'] for c in calls]==[expected['total'],expected['byRegion'],expected['total']] and all(c['data_reads']=={'sales.csv':1,'refunds.csv':1} and c['is_error'] is False for c in calls),'DATA_READ')
    check('销售 230 元，退款 30 元，净额 200 元' in a[3]['body'] and all(k in a[5]['body'] for k in ('华东：销售 150 元，退款 20 元，净额 130 元','华南：销售 80 元，退款 10 元，净额 70 元')),'AMOUNTS')
    check(o['model']['origins']==[t['mid'] for t in turns for _ in range(t['model_requests'])] and o['model']['results'][0]['text_sha']==sha(a[1]['body']) and [r['id'] for r in o['model']['results'] if 'selection' in r]==[c['id'] for c in calls] and rec['local_model']['accepted']==7 and not rec['local_model']['remote_calls'],'MODEL')
    check(all(rec['cleanup'].values()) and rec['private_exit']==0 and rec['member_entry']['port']!=rec['peer_entry']['port'],'CLEANUP')
