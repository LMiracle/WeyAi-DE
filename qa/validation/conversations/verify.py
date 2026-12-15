"""Read-only audit: original timestamped CSVs -> SQL message identities -> SDK turns. No services/keys."""
import csv,datetime as dt,hashlib,json,re,sys
from pathlib import Path
H=Path(__file__).resolve().parent;R=H.parents[2];F=R/'qa/fixtures/sales-week';h=lambda s:hashlib.sha256(s.encode()).hexdigest()
def totals():
 lo=dt.datetime.fromisoformat('2026-11-30T00:00:00+08:00');hi=lo+dt.timedelta(days=7);by={};orders={}
 for k,col in [('sales','sold_at'),('refunds','refunded_at')]:
  with (F/(k+'.csv')).open(encoding='utf8',newline='') as f:
   for r in csv.DictReader(f):
    if k=='sales':orders[r['order']]=r['region']
    if lo<=dt.datetime.fromisoformat(r[col])<hi:by.setdefault(orders[r['order']],{'sales':0,'refunds':0})[k]+=int(r['cny'])
 for v in by.values():v['net']=v['sales']-v['refunds']
 return {k:sum(v[k] for v in by.values()) for k in ('sales','refunds','net')},by

def check(d):
 assert __debug__;p=Path(d);x=json.loads((p/'receipt.json').read_bytes());f=x['frames'];iso,mid,sel,done,final=[f[k] for k in ('isolation','mid','selected','handoff','final')];assert x['outcome']=='PASS' and x['namespaceExit']==x['remoteAttempts']==0 and x['model']=='local-scripted';checkpoint=json.loads((p/'before-selection.json').read_bytes());assert checkpoint=={'mid':mid,'handoffToolTurns':0};assert all(v['namespace']=='ns-'+x['nonce'] and v['sqlVerified'] and v['sql']['modelCalls']==v['sql']['agentRuns']==0 for v in f.values());assert len({v['sql']['pid'] for v in f.values()})==5
 dm=iso['dm'];members={'A-requester','A-peer','B-requester'};assert set(iso['items'])==members and len(set(dm.values()))==len(dm);assert {(v['actor'],v['target'],v['hits']) for v in iso['searches']}=={(a,b,int(a==b)) for a in members for b in members};assert {(v['actor'],v['target'],v['status']) for v in iso['hist']}=={(a,b,404) for a in members for b in members if a!=b}
 rows=final['sql']['rows'];db={r['id']:r for r in rows};assert len(rows)==len(db);assert final['noSendCount']==0 and iso['deny']=={'exit':1,'effects':0} and not any(r['dm']==iso['noSend'] for r in rows)
 for who,val in iso['items'].items():
  r=db[val['message']];marker=iso['markers'][who];assert (r['dm'],r['author'],r['attachments'],r['bodySha'],r['tenant'])==(dm[who],who,1,h(marker),who[0]);assert val['ownDownload']==200 and val['attachmentDigest']==h('附件内容 '+marker)
 assert mid['sql']['oldMembership']==0 and mid['sql']['oldDeparted'] and mid['stale']['decision']==mid['namesake']['decision']=={'action':'ignore'};assert mid['stale']['actor']=='A-old' and mid['stale']['quote'] in mid['oldQuestions'] and db[mid['oldDecisionId']]['quote']==mid['stale']['quote'];assert 'A-old' not in [i for i,n in mid['stale']['auth']['participants']] and mid['stale']['auth']['a']['ownerIsMember'] is False
 if x.get('rotationFirst'):
  replaced=mid['replaced'];assert replaced['actor']=='A-old' and replaced['auth']['binding']=='A-manager' and 'A-old' in [i for i,n in replaced['auth']['participants']] and replaced['decision']=={'action':'ignore'}
  scan=final['credentialScan'];assert scan['knownRunLocalSecrets']==2 and scan['controlDetected'] and set(scan['matchCounts'])=={'committedMessagePayloads','serviceStdoutStderr','postgresLog','redisLog'} and all(i==0 for i in scan['matchCounts'].values()) and all(i>0 for i in scan['bytes'].values())
 else:assert mid['stale']['auth']['binding']=='A-old'
 assert mid['namesake']['actor']=='A-peer' and {i for i,n in mid['namesake']['auth']['participants'] if n=='同名联系人'}>={'A-peer','A-manager'};assert mid['unclear']['decision']['action']=='clarify' and mid['unclear']['pending']==2;assert not any(r['author']=='A-sales' and r['dm'] in [dm['A-requester'],dm['A-peer'],iso['group']] for r in mid['sql']['rows']);assert all(db[q]['dm']==dm['A-manager'] and db[q]['author']=='A-sales' for q in mid['questions']);assert db[mid['clarifyId']]['quote']==mid['ambiguousId'];pick=sel['selected'];dec=pick['decision'];assert pick['actor']=='A-manager' and pick['auth']['a']=={'currentOwnerId':'A-manager','ownerIsMember':True,'employeeActive':True} and pick['pending']==1 and sel['replay']['decision']=={'action':'ignore'} and db[dec['decisionId']]['quote']==dec['questionId']==mid['questions'][0];assert dec['originDm']==dm['A-requester'] and dec['originId']==mid['origins'][0]['message_id'];assert len({mid['oldQuestions'][0],*mid['questions']})==3
 total,region=totals();assert (total,region)==({'sales':230,'refunds':30,'net':200},{'华东':{'sales':150,'refunds':20,'net':130},'华南':{'sales':80,'refunds':10,'net':70}});ht=x['handoffTurn'];assert ht['nativeValue']==total and ht['arguments']=={'dataset':'weekly-sales','view':'total'} and ht['source']['message_id']==dec['originId'];rr=db[done['effect']['id']];assert (rr['dm'],rr['quote'],rr['author'],rr['bodySha'])==(dec['originDm'],dec['originId'],'A-sales',ht['answerDigest']);gr=db[done['effect']['groupId']];assert gr['bodySha']==h('本周口径：按退款日扣除退款。') and gr['dm']==iso['group'] and gr['author']=='A-sales';assert done['disclosures']=={who:{'managerMarkerInOwn':who=='A-manager','reportInOwn':who=='A-requester','groupOnlyBasis':True} for who in ('A-manager','A-requester','A-group-member')}
 ts=x['weeklyTurns'];wr=x['weeklyReceipts'];assert len(ts)==len(wr)==3;assert [t['result'] for t in ts]==[None,total,region];wires=[w for t in ts for w in t['wires']];assert [''.join(s[0] for s in w['publicRoles']) for w in wires]==['u','uau','uauat','uauatau','uauatauat'];assert all(re.fullmatch('[a-f0-9]{64}',w['rawDigest']) for w in wires);assert len({ht['callId'],ts[1]['callId'],ts[2]['callId']})==3
 def audit(a,cid,sid):assert [v['type'] for v in a]==['decision','data-open','data-read','data-open','data-read','complete'] and all(v['callId']==cid and v['sessionId']==sid for v in a) and a[0]['allow'] and [v['file'] for v in a[1:5]]==['sales.csv','sales.csv','refunds.csv','refunds.csv']
 audit(ht['audit'],ht['callId'],ht['sid']);assert ht['remoteModelAttempts']==0
 for tv,i,text in zip(ts,wr,('你好','汇总本周销售','再按区域拆开')):
  inp=i['input'];ack=i['reply'];r=db[ack['id']];assert db[inp['message_id']]['bodySha']==h(text) and inp['text']==text and inp['author']=='A-group-member' and inp['conversation']==dm[inp['author']];assert tv['sid']==x['weeklySid']=='de-'+h(json.dumps(['A','A-sales',inp['conversation']]))[:24] and tv['ref']==inp['message_id']==r['quote'] and tv['answerDigest']==r['bodySha']==ack['answerDigest'] and r['author']=='A-sales' and r['dm']==inp['conversation'] and tv['completed'] and tv['finalMatchesPeer'];
  if tv['callId']:audit(tv['audit'],tv['callId'],tv['sid'])
  else:assert tv['audit']==[] and tv['stage']=='ask'
 return {'status':'PASS','replacementBeforeDeparture':bool(x.get('rotationFirst')),'oldDecision':mid['stale']['decision']['action'],'recipient':dec['requesterId'],'searchCells':len(iso['searches']),'attachmentOwnDownloads':len(iso['items']),'weeklyTools':[int(bool(t['callId'])) for t in ts],'total':total,'netByRegion':{k:v['net'] for k,v in region.items()},'realModelCalls':0}
if __name__=='__main__':print(json.dumps(check(sys.argv[1]),ensure_ascii=False))
