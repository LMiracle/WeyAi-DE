"""Offline cross-check of two full runs; never reads credentials, calls a model, or starts the services."""
from pathlib import Path
import copy,hashlib,json,sys
H=Path(__file__).resolve().parent;ROOT=H.parents[2];CASE=['total','region'];PEOPLE=['A-requester','A-peer','A-manager'];KEYS=['requester','peer','manager']
def sha(b):return hashlib.sha256(b).hexdigest()
def h(s):return sha(s.encode())
def trim(o):
 if isinstance(o,list):return [trim(v) for v in o]
 if not isinstance(o,dict):return o
 return {(k+'Sha256' if k in ('text','body') else k):(h(v) if k in ('text','body') else trim(v)) for k,v in o.items()}
def check(j,i):
 assert __debug__;assert j['caseIndex']==i and j['outcome']=='PASS' and j['at']=='done' and j['toolTurnsAtMidpoint']==j['remoteModelAttempts']==0
 m,d,f=j['mid'],j['resume'],j['final'];t,=j['turns'];proof=m['midpointReceipt'];path=ROOT/proof['path'];assert path.parent==(H/'im/evidence') and f['midpointReceipt']==proof
 raw=path.read_bytes();assert sha(raw)==proof['sha256'] and trim(json.loads(raw))=={k:v for k,v in m.items() if k!='midpointReceipt'};assert m['replyContextSha256']==sha((ROOT/'de-client/conversation/reply-context.mjs').read_bytes());assert m['sqlVerified'] and m['viewsVerified'] and d['sqlVerified'] and f['sqlVerified'] and f['viewsVerified'] and f['namespace']==m['namespace'] and f['midpointSqlAt']==m['sql']['at'];assert len({m['sql']['backendPid'],d['sqlBackendPid'],f['sql']['backendPid']})==3
 assert m['pendingCount']==2 and d['pendingCount']==f['pendingCount']==1;assert m['decision']==m['audit']['action']=='clarify' and d['action']==d['authorityAudit']['action']=='resume' and d['replay']['action']==d['replayAudit']['action']==f['replay']['action']=='ignore';a=m['audit']['event'];z=d['authorityAudit']['event'];assert a['quoteId'] is None and a['textSha256']==z['textSha256']==h('扣除') and a['dm']==z['dm']==m['managerDm'] and a['authorId']==z['authorId']=='A-manager';assert a['messageId']==m['ambiguousId'] and z['messageId']==d['decisionId'];assert d['replayAudit']['event']==z
 o=m['origins'][i]; q=m['questions'][i];assert d['questionId']==z['quoteId']==q and d['originDm']==o['conversation'] and d['originId']==o['message_id'] and d['requesterId']==o['author']==PEOPLE[i];assert f['resume']=={k:d[k] for k in ('decisionId','questionId','originId','originDm','requesterId','action')};assert f['origins']==m['origins'] and f['questions']==m['questions'];assert m['sql']['originEmployeeReplies']==dict.fromkeys(PEOPLE[:2],0) and f['sql']['originEmployeeReplies']=={p:int(p==o['author']) for p in PEOPLE[:2]}
 for side in (m,f):
  views=side['views'];sql=side['sql'];perm=side['permissions'];assert perm['memberHistory']==perm['orgBOwnHistory']==200 and sql['llmCalls']==sql['agentRuns']==0;assert {(v['reader'],v['dm'],v['status']) for v in perm['denied']}=={(p,views[k]['conversation'],404) for k,member in zip(KEYS,PEOPLE) for p in [*PEOPLE,'B-requester'] if p!=member} and len(perm['denied'])==9
  for n,k in enumerate(KEYS):
   v=views[k];hist=sql['histories'][v['conversation']];assert hist=={'members':sorted([PEOPLE[n],'A-sales']),'rows':v['rows']};assert len(v['rows'])==((4 if side is m else 5) if n==2 else (1+int(side is f and n==i)))
 assert f['views'][KEYS[1-i]]==m['views'][KEYS[1-i]];assert m['views']['manager']['rows'][-1]['quote']==a['messageId'] and m['views']['manager']['rows'][-1]['textSha256']==h('请引用你要确认的那条问题，再说明退款是否扣除。');assert f['views']['manager']['rows'][-1]['quote']==q and f['views']['manager']['rows'][-1]['id']==d['decisionId'];assert f['sql']['persistedOrder']==m['sql']['persistedOrder']+[d['decisionId'],f['finalReplyId']]
 s=t['source'];sid='de-'+h(json.dumps(['A','A-sales',o['conversation']]))[:24];assert s=={k:o[k] for k in s} and t['sid']==sid; assert t['arguments']=={'dataset':'weekly-sales','view':CASE[i]} and t['model']=='local-scripted' and t['remoteModelAttempts']==0 and len(t['modelWire'])==2 and t['container']['network']=='none';assert [v['type'] for v in t['sdkChain']]==['turn/start','assistant/message','tool/call','tool/result','assistant/message','turn/end'];au=t['audit'];assert all(v['callId']==t['callId'] and v['sessionId']==sid and v['revision']==1 for v in au) and au[0]['allow'];assert [v['type'] for v in au]==['decision','data-open','data-read','data-open','data-read','complete'] and [v['file'] for v in au[1:5]]==['sales.csv','sales.csv','refunds.csv','refunds.csv'];assert set(t['product'])=={'core.mjs','dsh.mjs','aggregate.mjs'} and all(sha((ROOT/'de-client/tools/weekly-sales'/k).read_bytes())==val for k,val in t['product'].items())
 truth=json.loads((ROOT/'qa/fixtures/sales-week/expected.json').read_bytes());oracle={'total':truth['total'],**truth['byRegion']};assert f['sql']['amounts']==oracle and t['nativeValue']==truth[['total','byRegion'][i]]
 dest=f['views'][KEYS[i]];ans=dest['rows'][-1];assert dest['conversation']==s['conversation'] and ans=={'id':f['finalReplyId'],'textSha256':t['answerDigest'],'quote':s['message_id'],'author':'A-sales'};assert f['effect']['messageId']==ans['id'] and f['effect']['quotedMessageId']==ans['quote'] and f['effect']['conversationId']==dest['conversation']
 return {sid,m['namespace'],t['callId'],t['promptId'],t['finalMessageId'],*f['sql']['persistedOrder'],*[v['conversation'] for v in f['views'].values()]}
def main(e):
 man=json.loads((e/'joined-manifest.json').read_bytes());assert all(sha((ROOT/k).read_bytes())==v for k,v in man['sha256'].items());rs=[json.loads((e/f'joined-{k}-1.json').read_bytes()) for k in CASE];sa,sb=[check(v,i) for i,v in enumerate(rs)];assert sa.isdisjoint(sb);bad=[]
 for kind in ('foreign_run','premature_dispatch','wrong_quote','different_recipient','wrong_call','wrong_money','extra_message'):
  x=copy.deepcopy(rs[0]);m=x['mid'];d=x['resume'];f=x['final'];t=x['turns'][0]
  if kind=='foreign_run':x['final']=rs[1]['final']
  elif kind=='premature_dispatch':x['toolTurnsAtMidpoint']=1
  elif kind=='wrong_quote':d['questionId']=m['questions'][1]
  elif kind=='different_recipient':d['requesterId']='A-peer'
  elif kind=='wrong_call':t['audit'][1]['callId']='wrong'
  elif kind=='wrong_money':t['nativeValue']['net']+=1
  else:f['views']['peer']['rows'].append(f['views']['requester']['rows'][-1])
  try:check(x,0)
  except AssertionError:bad.append(kind)
  else:raise AssertionError(kind+' accepted')
 print(json.dumps({'status':'PASS','selected':[r['resume']['requesterId'] for r in rs],'midpointToolTurns':[r['toolTurnsAtMidpoint'] for r in rs],'finalToolTurns':[len(r['turns']) for r in rs],'recipientPosts':[r['final']['sql']['originEmployeeReplies'] for r in rs],'negativeControlsRejected':bad},ensure_ascii=False))
if __name__=='__main__':main(Path(sys.argv[1]))
