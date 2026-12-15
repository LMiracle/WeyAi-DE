"""Reuse frozen amounts as independent oracle only in the verifier, not the scripted model."""
import json,hashlib,sys
from pathlib import Path
H=Path(__file__).resolve().parent;ROOT=H.parents[2]
def verify(p):
 assert __debug__;p=Path(p);o=json.loads((ROOT/'qa/fixtures/sales-week/expected.json').read_bytes());t=json.loads((p/'tests.json').read_bytes());assert t['redMissingModule']==t['redWronglyResumedQuotedNondecision']==t['bindingRed']==1 and all(t[k]['exit_code']==0 for k in ('green','bindingGreen','noPrematureDispatch'))
 for i in (0,1):
  page=json.loads((p/f'dsh-preflight-{i}.json').read_bytes());r=page['proof'];assert 'no Cumora or SQL' in page['scope'];assert r['remoteModelAttempts']==0 and r['nativeValue']==o[['total','byRegion'][i]] and r['arguments']=={'dataset':'weekly-sales','view':['total','region'][i]};assert r['answerDigest']==hashlib.sha256(page['answer'].encode()).hexdigest() and [q['type'] for q in r['sdkChain']]==['turn/start','assistant/message','tool/call','tool/result','assistant/message','turn/end'];assert all(a['sessionId']==r['sid'] and a['callId']==r['callId'] for a in r['audit']);assert [q['file'] for q in r['audit'] if q['type']=='data-read']==['sales.csv','refunds.csv'] and r['container']['network']=='none';assert all(hashlib.sha256((ROOT/'de-client/tools/weekly-sales'/k).read_bytes()).hexdigest()==v for k,v in r['product'].items());
 print('PASS: resolver red/green, dispatch guard and 2 isolated DSH preflights; not an IM checkpoint')
if __name__=='__main__':verify(sys.argv[1])
