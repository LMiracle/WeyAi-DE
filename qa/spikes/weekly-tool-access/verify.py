"""Offline receipt verification; no network, env, tracing or DSH process."""
import hashlib,json,sys
from pathlib import Path
H=Path(__file__).resolve().parent;R=H.parents[2];P=R/'de-client/tools/weekly-sales';F=R/'qa/fixtures/sales-week'
def check(receipt):
 assert __debug__;j=receipt;assert j['readOnlyMounts'] and j['node']=='v24.14.1';assert all(hashlib.sha256((P/k).read_bytes()).hexdigest()==v for k,v in j['production'].items()) and set(j['production'])=={'core.mjs','aggregate.mjs'};r=j['rows'];t=j['syscalls'];assert len(r)==len(t)==9 and [v['n'] for v in r]==[v['n'] for v in t]==list(range(1,10));assert len({v['pid'] for v in r[:7]})==1 and all(v['uid']==65534 for v in r);oracle=json.loads((F/'expected.json').read_bytes());allowed={1:oracle['total'],6:oracle['byRegion'],8:dict(sales=233,refunds=30,net=203)};labels=['allowed-total','other-dataset','foreign-session','revoked-after-success','rebound-to-other-org','restored-region','invalid-view','B-allowed-control','A-session-on-B'];
 for row,trace,label in zip(r,t,labels):
  n=row['n'];assert label==row['case'];opens=trace['actualOpenSyscalls'];org='A' if n<=7 else 'B';assert row['org']==org;events=row['events'];kind=[q['type'] for q in events];assert all(q['callId']=='os-call-'+str(n) for q in events)
  if n in allowed:
   assert row['ok'] and row['value']==allowed[n] and kind==['decision','data-open','data-read','data-open','data-read','complete'];assert events[0]['allow'] is True and events[0]['revision']==(4 if n==6 else 1) and events[0]['org_id']==org;assert opens==[dict(org=org,file=k,readOnlyFlag=True,noFollow=True) for k in ('sales.csv','refunds.csv')]; assert [q['file'] for q in events if q['type']=='data-open']==[o['file'] for o in opens]
  else:
   assert not row['ok'] and 'value' not in row and row['code']==('BAD_ARGUMENT' if n==7 else 'ACCESS_DENIED');assert opens==[] and kind==['decision'] and events[0]['allow'] is False
 return {'cases':len(r),'allowed':len(allowed),'denied':sum(not v['ok'] for v in r),'deniedDataOpenAttempts':sum(len(t[i]['actualOpenSyscalls']) for i,v in enumerate(r) if not v['ok'])}
if __name__=='__main__':
 p=Path(sys.argv[1]);m=json.loads((p/'manifest.json').read_bytes());assert all(hashlib.sha256((R/k).read_bytes()).hexdigest()==v for k,v in m['sha256'].items());a,b=[json.loads((p/n).read_bytes()) for n in ['os-1.json','os-2.json']];av,bv=check(a),check(b);assert av==bv and a['syscalls']==b['syscalls'];assert a['sourceNodeSha256']==b['sourceNodeSha256'];u=json.loads((p/'tests.json').read_bytes());assert u['red']['exit']==1 and 'ERR_MODULE_NOT_FOUND' in u['red']['observation'] and u['green']['exit']==0 and 'pass 7' in u['green']['observation'];print(json.dumps({'status':'PASS','coldRuns':2,**av},ensure_ascii=True))
