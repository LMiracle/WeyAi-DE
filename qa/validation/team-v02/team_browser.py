import json,shutil,subprocess as sp,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
def check(ok,code):
    if not ok:raise ValueError(code)

def exercise(origin,grant,im,peer,room,nonce,tmp,rec):
    args=dict(origin=origin,grant=grant,im=im,peer=peer,room=room,other=room,direct=rec['roster']['devices']['A-sales']['room'],temp=str(tmp),org=rec['roster']['tenant'],nonce=nonce,profile={})
    proc=sp.run([shutil.which('node'),str(Path(__file__).with_name('ui.mjs'))],input=json.dumps(args).encode(),capture_output=True,timeout=315)
    check(proc.stdout,'NO_BROWSER_RECEIPT');v=json.loads(proc.stdout);rec['browser']=v
    if proc.returncode or v.get('stage')!='done':raise ValueError(v.get('error','BROWSER_FAILED'))
    return v

def reconcile(rec):
    o,b=rec['private'],rec['browser'];win=rec['windows'];pins=rec['pins'];roster=rec['roster']
    sha=lambda x:hashlib.sha256(x.encode()).hexdigest()
    sales,finance='A-sales','A-finance';roles={sales,finance}
    check(set(pins)==set(o['ready'])==set(o['workers'])==set(b['online'])==roles and len(set(pins.values()))==2,'TWO_ONLINE')
    check(all(rec[key]['closed'] and rec[key]['anonymous_denied'] for key in ('member_entry','peer_entry')),'ENTRY_CLEANUP')
    check(all(rec['cleanup'].values()) and rec['private_exit']==0 and rec['member_entry']['port']!=rec['peer_entry']['port'],'CLEANUP')
    observed=b['chats']['owner'];ids=b['ids']
    q,a=b['greeting']
    check(q['author']=='A-backup' and q['body']=='您好！' and q['quote'] is None and
          a['author']==sales and a['quote']==q['id'] and bool(a['body'].strip()),'DM_PAIR')
    check(o['direct_history']==[dict(id=r['id'],author=r['author'],quote=r['quote'],sha=sha(r['body'])) for r in (q,a)] and
          not {q['id'],a['id']}.intersection(r['id'] for r in observed),'DM_SEPARATE')
    check([r['mid'] for r in o[sales+'_events'] if r['stage']=='direct' and r['rid']==a['id']]==[q['id']],'DM_POST')
    check([r for r in o['models'][sales]['results'] if r['mid']==q['id']]==[dict(mid=q['id'],text_sha=sha(a['body']))],'DM_MODEL')
    check(observed==b['chats']['peer'] and len(ids)==len(set(ids))==9 and len(observed)==16,'CHAT_COUNT')
    check(o['group_sql']==o['A-backup_history']==o['A-peer_history']==[dict(id=r['id'],author=r['author'],quote=r['quote'],sha=sha(r['body'])) for r in observed],'MEMBER_SQL')
    check([r['id'] for r in observed if r['author'] not in roles]==ids,'ORIGIN_ORDER')
    byid={r['id']:r for r in observed};expected=json.loads((ROOT/'qa/fixtures/sales-week/expected.json').read_bytes())['total']
    texts={sales:f"本周销售额{expected['sales']}元。",finance:f"本周退款额{expected['refunds']}元。"}
    clarify='这项工作需要销售还是财务处理？请指定一位。'
    checks=[{sales:texts[sales]},{finance:texts[finance]},{finance:texts[finance]},texts,{sales:clarify},{},{},{},{sales:clarify}]
    for mid,answers in zip(ids,checks,strict=True):
        replies=[r for r in observed if r['quote']==mid]
        check(len(replies)==len(answers) and {r['author']:r['body'] for r in replies}==answers,'QUOTED_ROLE')
    check(len(o['first'])==4 and {r[0] for r in o['first']}==set(ids[:4]),'TRANSITIONS')
    check(len({w['pid'] for w in o['workers'].values()})==2 and len({w['namespaces']['mnt'] for w in o['workers'].values()})==2 and
          len({w['state']['dev'] for w in o['workers'].values()})==2 and len({w['grant']['instance_id'] for w in o['workers'].values()})==2,'ISOLATION')
    check(o['heartbeats']>=2 and len({v['computer'] for v in o['final_devices'].values()})==2,'HEARTBEATS')
    for emp,work in ((sales,[0,3]),(finance,[1,2,3])):
        pin=pins[emp];w=o['workers'][emp];ready=o['ready'][emp];package=o[emp+'_package'];dev=roster['devices'][emp]
        check(w['readonly'] and w['digest']==pin==ready['digest']==package['installed']['config_sha256'] and package['group']==roster['group'] and
              ready['revision']==2 and ready['room']==dev['room'] and ready['computer']==dev['computer']==o['final_devices'][emp]['computer'] and
              o['final_devices'][emp]['last_seen']>(o['initial'][emp]['last_seen'] or 0) and o['gone'][emp],'DEVICE_READBACK')
        check([c['op'] for c in win['calls'] if c['employee']==emp and c['op'] in ('apply','activate') and c.get('ack')]==['apply','activate'] and
              [roster['tenant'],emp,2,pin] in win['control']['frozen'] and any(r[1:5]==[emp,2,pin,'config_installed'] for r in win['control']['jobs']),'ONE_INSTALL')
        events=o[emp+'_events'];turns=[e for e in events if e['stage']=='turn' and e['mid'] in ids]
        check([t['mid'] for t in turns]==[ids[i] for i in work] and all(t['sdk_exit']==0 and t['model_requests']==2 and len(t['calls'])==1 for t in turns),'REAL_TURNS')
        direct=[e for e in events if e['stage']=='turn' and e['mid'] not in ids]
        check([e['mid'] for e in direct]==([q['id']] if emp==sales else []) and
              all(not e['calls'] and e['model_requests']==1 and e['sdk_exit']==0 for e in direct),'GREETING_ONLY')
        check(o['models'][emp]['origins']==[e['mid'] for e in direct+turns for _ in range(e['model_requests'])],'EXACT_ORIGINS')
        results={sales:dict(sales=expected['sales'],refunds=0,net=expected['sales']),finance:dict(sales=0,refunds=expected['refunds'],net=-expected['refunds'])}
        proof=o['models'][emp];calls=[t['calls'][0] for t in turns]
        check(all(c['result']==results[emp] and not c['is_error'] and c['data_reads']=={'sales.csv':1,'refunds.csv':1} for c in calls),'DATA_PARTITION')
        check([i for i in proof['origins'] if i in ids]==[t['mid'] for t in turns for _ in range(2)] and
              [r['id'] for r in proof['results'] if 'selection' in r and r['mid'] in ids]==[c['id'] for c in calls],'MODEL_TOOL_LINK')
        check({r['mid'] for r in events if r['stage']=='yield' and r['mid'] in ids}=={mid for mid,answers in zip(ids,checks) if emp not in answers},'YIELD')
        check({r['rid'] for r in events if r['stage']=='posted' and r['mid'] in ids}=={r['id'] for r in observed if r['author']==emp},'WORKER_SQL')
        check({r['id'] for r in observed if r['author'] in roles} <= {r['mid'] for r in events if r['stage']=='skip'},'NO_FEEDBACK')
    check(rec['local_model']['accepted']==sum(len(m['origins']) for m in o['models'].values()) and not rec['local_model']['remote_calls'],'MODEL_COUNT')
    # Conflict tests run as an independent gate: never resend the browser questions on a guard failure.
    check(all(w['files'] for w in o['workers'].values()) and not rec['local_model'].get('channel_error'),'RUNTIME_BYTES')
