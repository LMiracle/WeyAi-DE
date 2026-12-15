"""Read-only receipt verifier. No model configuration, Docker or network calls."""
import argparse,hashlib,json,re
from collections import Counter
from pathlib import Path
from sdk import need,parse

QA=Path(__file__).resolve().parents[2];ROOT=QA.parent
CHAIN='turn/start step/start assistant/message tool/call tool/result step/end step/start assistant/message step/end turn/end'.split()

def verify(p):
    r=parse(p.read_bytes());mode=r['mode'];need(mode in ('offline','live') and r['outcome']=='PASS' and r['forcedToolChoice'] is False,'OUTCOME')
    cases=['total','region','unknown','revoked'] if mode=='offline' else ['total'];need([t['case'] for t in r['turns']]==cases,'CASES');need((r['providerAttempts'],r['localModelAttempts'])==((0,8) if mode=='offline' else (2,0)),'REQUESTS')
    c=r['container'];need(c['user']=='65534:65534' and c['network']=='none' and c['readOnlyRoot'] and c['noNewPrivileges'] and c['capDrop']==['ALL'] and c['dataMountFiles']==['refunds.csv','sales.csv'],'ISOLATION');hashes=r['productSha256'];need(set(hashes)=={'dsh.mjs','core.mjs','aggregate.mjs'},'PRODUCT_SET')
    for f,expected in hashes.items():need(hashlib.sha256((ROOT/'de-client/tools/weekly-sales'/f).read_bytes()).hexdigest()==expected,'PRODUCT_BYTES_CHANGED')
    oracle=parse((QA/'fixtures/sales-week/expected.json').read_bytes());seen=set();last=-1;rows=[]
    for i,t in enumerate(r['turns'],1):
        case=t['case'];pos=case in ['total','region'];w=t['wires'];need(len(w)==2 and [x['egressRoles'] for x in w]==[['user'],['user','assistant','tool']] and all(x['strictGate'] and x['httpStatus']==200 and x['media']=='text/event-stream' and x['tools']==['read_weekly_sales'] for x in w),'WIRE');need(t['turn']==i and t['completed'] and t['providerAnswerEqualsSDK'],'SDK_END');ev=t['sdkEvents'];need([v['type'] for v in ev]==CHAIN,'FLOW');seq=[v['seq'] for v in ev];need(seq[0]>last and seq==sorted(set(seq)),'SEQUENCE');last=seq[-1]
        cid=t['callId'];need(cid not in seen,'REUSED_CALL');seen.add(cid);need(t['modelSelected']=={'name':'read_weekly_sales','arguments':{'dataset':'other-sales' if case=='unknown' else 'weekly-sales','view':'region' if case=='region' else 'total'}},'MODEL_CALL');result=oracle['total' if case=='total' else 'byRegion'] if pos else 'ACCESS_DENIED';need(t['verifiedAnswer']==t['nativeToolResult']['content']==result and t['nativeToolResult']['isError'] is (not pos),'RESULT');aud=t['audit'];need(all(a['sessionId']==r['sessionId'] and a['callId']==cid for a in aud),'CORRELATION');need(aud[0]['allow'] is pos,'ALLOW')
        types=[a['type'] for a in aud];need(types==(['decision','data-open','data-read','data-open','data-read','complete'] if pos else ['decision']),'AUDIT');need(t['grantRevisionAtPrompt']==(2 if case=='revoked' else 1),'REVISION');need(case!='revoked' or t['atomicRevocationAfterPreviousTurn'] is True,'REVOKE');counts={'sales.csv':1,'refunds.csv':1} if pos else {};need(all(a.get('revision')==1 for a in aud) if pos else aud[0]['code']=='ACCESS_DENIED','POLICY');
        for k,field in [('data-open','dataOpenAttempts'),('data-read','dataReads')]:need(dict(Counter(a['file'] for a in aud if a['type']==k))==t[field]==counts,'FILE_COUNTS')
        need(t['sqlQueries']==0,'CSV_ONLY');rows.append({'case':case,'calls':1,'opens':sum(t['dataOpenAttempts'].values()),'reads':sum(t['dataReads'].values()),'sql':0})
    print(json.dumps({'receipt':p.parent.name,'verified':True,'cases':rows},ensure_ascii=False));return r
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('offline',type=Path);ap.add_argument('live',type=Path);a=ap.parse_args();one,two=verify(a.offline),verify(a.live);need(one['mode']=='offline' and two['mode']=='live' and two['offlinePreflight']==one['sessionId'] and two['sessionId']!=one['sessionId'] and one['productSha256']==two['productSha256'],'PAIR')
