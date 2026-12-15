"""Offline verifier: join authenticated view/SQL rows to native SDK outputs, per receipt; no processes/services."""
import copy,hashlib,json,re,sys
from pathlib import Path
H=Path(__file__).resolve().parent;R=H.parents[2];F=R/'qa/fixtures/sales-week';
def sha(b):return hashlib.sha256(b).hexdigest()
def h(s):return sha(s.encode())
def check(x):
 assert __debug__;assert [x[k] for k in ('mode','outcome','at','runtime','remoteModelAttempts','externalCredentialsLoaded','localResponses')]==['local-scripted-model','PASS','finished','deepseek-harness-sdk-runtime',0,False,5];data=json.loads((F/'expected.json').read_bytes());
 a,m,f=[x[k] for k in ('origin','manager','follow')];assert [r['author'] for r in [a,m,f]]==['A-requester','A-manager','A-requester'] and all((r['org_id'],r['employee'])==('A','A-sales') for r in [a,m,f]);assert a['conversation']==f['conversation']!=m['conversation'];sid='de-'+h(json.dumps(['A','A-sales',a['conversation']]))[:24];assert sid==x['sid'];assert x['managerChangesEntitlement'] is False and x['deploymentGrant']=={'source':'test_deployment','revision':1,'enabled':True,'when':'before_prompt'} and x['basisAcceptedFrom']==m['message_id'];assert x['question']==x['managerQuote'];c=x['container'];assert c['readOnlyRoot'] and c['network']=='none' and c['noNewPrivileges'] and c['user']=='65534:65534' and c['dataMountFiles']==['refunds.csv','sales.csv'];assert set(x['product'])=={'dsh.mjs','core.mjs','aggregate.mjs'} and all(sha((R/'de-client/tools/weekly-sales'/f).read_bytes())==val for f,val in x['product'].items())
 im=x['im'];r=im['views']['requester'];manager=im['views']['manager'];assert r['conversation']==a['conversation'] and manager['conversation']==m['conversation'] and im['views']['bOwn'] not in (r['conversation'],manager['conversation']);orig,tot,follow,reg=r['rows'];ask,confirm=manager['rows'];order=[orig,ask,confirm,tot,follow,reg];ids=[v['id'] for v in order];assert len(set(ids))==6 and im['persistedOrder']==ids;assert [v['author'] for v in order]==['A-requester','A-sales','A-manager','A-sales','A-requester','A-sales'];assert [v['quote'] for v in order]==[None,None,ask['id'],orig['id'],None,follow['id']];assert [v['message_id'] for v in (a,m,f)]==[ids[0],ids[2],ids[4]] and im['question_id']==im['reply_to']==x['question']==ids[1];assert im['privateManagerRowChecked'] and 'text' not in confirm and 'SYNTH-A-MANAGER-ONLY' not in json.dumps(x);assert [im[k] for k in ('memberHistory','sameOrgNonmemberHistory','orgBHistory','orgBOwnHistory','employeePosts','assignedDevices','cumoraLlmCalls','cumoraAgentRuns','sqlVerified','viewsVerified')]==[200,404,404,200,3,1,0,0,True,True];assert im['amountsCNY']=={'total':data['total'],**data['byRegion']}
 ts=x['turns'];assert len(ts)==3;assert [t['sid'] for t in ts]==[sid]*3;assert [t['ref'] for t in ts]==[a['message_id'],m['message_id'],f['message_id']];assert [t['stage'] for t in ts]==['ask','total','region'];assert [t['inputDigest'] for t in ts]==[h(orig['text']),h('负责人已确认：按退款日统计，退款单列。'),h(follow['text'])];assert [t['answerDigest'] for t in ts]==[h(v['text']) for v in (ask,tot,reg)];assert len(set(t['sdkPromptId'] for t in ts))==len(set(t['sdkAnswerId'] for t in ts))==3;assert ts[0]['audit']==[] and all(ts[0][k] is None for k in ('callId','args','toolResultId','tool','result'));call_ids=[t['callId'] for t in ts[1:]];assert len(set(call_ids))==2 and len({t['toolResultId'] for t in ts[1:]})==2
 expected_roles=['u','uau','uauat','uauatau','uauatauat'];wires=[w for t in ts for w in t['wires']];assert [w['wireSlot'] for w in wires]==list(range(1,6));assert [''.join(r[0] for r in w['publicRoles']) for w in wires]==expected_roles;seq=-1
 for i,t in enumerate(ts):
  assert all(re.fullmatch('[0-9a-f]{64}',w[k]) for w in t['wires'] for k in ('rawDigest','publicDigest'));assert t['seqTurn']==i+1 and t['completed'] and t['finalMatchesPeer'];s=[e['seq'] for e in t['chain']];assert s==sorted(set(s)) and s[0]>seq;seq=s[-1];assert [e['type'] for e in t['chain']]==['turn/start','step/start','assistant/message']+(['tool/call','tool/result','step/end','step/start','assistant/message'] if i else [])+['step/end','turn/end'];
  if not i:continue
  au=t['audit'];assert t['tool']=='read_weekly_sales' and t['args']=={'dataset':'weekly-sales','view':t['stage']} and t['result']==(data['total'] if i==1 else data['byRegion']);assert all(q['callId']==t['callId'] and q['sessionId']==sid and q['revision']==1 for q in au);assert [q['type'] for q in au]==['decision','data-open','data-read','data-open','data-read','complete'] and au[0]['allow'] and [q['file'] for q in au[1:5]]==['sales.csv','sales.csv','refunds.csv','refunds.csv'];
 return {sid,*ids,*call_ids,*[a['sdkAnswerId'] for a in ts],im['namespace']}

def verify(p):
 p=Path(p);man=json.loads((p/'manifest.json').read_bytes());assert all(sha((R/k).read_bytes())==v for k,v in man['drivers'].items()) and all(sha((p/k).read_bytes())==v for k,v in man['receipts'].items()); runs=[json.loads((p/('attempt-'+str(n)+'.json')).read_bytes()) for n in [2,3]];av,bv=map(check,runs);assert av.isdisjoint(bv);bad=[]
 for name in ['mixed_run','wrong_recipient','reused_call','foreign_confirmation','changed_money','changed_history','upgraded_grant']:
  r=copy.deepcopy(runs[0]);t=r['turns'][2];v=r['im']['views']['requester']['rows'];
  if name=='mixed_run':r['im']=runs[1]['im']
  if name=='wrong_recipient':v[3]['quote']=r['question']
  if name=='reused_call':t['callId']=r['turns'][1]['callId']
  if name=='foreign_confirmation':r['managerQuote']=r['origin']['message_id']
  if name=='changed_money':t['result']['华东']['net']+=1
  if name=='changed_history':t['wires'][0]['publicRoles']=['user']
  if name=='upgraded_grant':t['audit'][0]['revision']=2
  try:check(r)
  except AssertionError:bad.append(name)
  else:raise AssertionError(name+' accepted')
 print(json.dumps({'verifiedRuns':2,'perRun':{'requesterMessages':4,'managerMessages':2,'clarificationToolCalls':0,'nativeToolCalls':2,'localModelResponses':5,'remoteModelAttempts':0},'negativeControlsRejected':bad},ensure_ascii=False))
if __name__=='__main__':verify(sys.argv[1])
