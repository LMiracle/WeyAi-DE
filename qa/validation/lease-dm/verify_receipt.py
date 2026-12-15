"""Read-only replay of the lease-DM observer; never contacts the manager, IM or model."""
import argparse,hashlib,json,re
from pathlib import Path
R=Path(__file__).resolve().parents[3]
def require(v,label):
 if not v:raise ValueError(label)
def verify(p):
 o=json.loads(p.read_bytes());fs=o['frames'];require(o['result']=='PASS_FIXTURE' and o['externalModelAttempts']==o['dshExit']==o['imExit']==0,'execution');require([f['event'] for f in fs]==['model']*3+['views','observed'] and '@signer_exited' in o['markers'],'phases');v,b=fs[-2:];m,closed=b['manager'];require(m['stage']=='issued' and closed=={'stage':'managerSocketClosed'} and v['release']==m['digest'] and v['expiry']==m['expiry'],'manager binding');exp=m['expiry'];require(m['start']<exp and m['target']['employee']==m['target']['im']=='A-sales','authority identity');
 ops=v['ops'];expected=[(1,'begin',True),(1,'finish',True),(2,'begin',True),(2,'finish',True),(3,'begin',True),(3,'finish',False),(4,'begin',False)];require([(x['i'],x['phase'],x['ok']) for x in ops]==expected,'operation order');require(all(x.get('failure')=='ECONNREFUSED' for x in ops if x['phase']=='begin'),'manager reachable');require(all((m['start']<=x['at']<exp if x['ok'] else (x['reason']=='EXPIRED' and x['at']>=exp)) for x in ops),'deadline');require([(x['at'],'ALLOW' if x['ok'] else x['reason']) for x in ops]==[(x['ms'],x['result']) for x in b['localChecks'][1:]],'local process');
 rows=v['rows'];require(rows==b['rows'] and b['upstreamCloud']==[0,0],'sql');answers=[r for r in rows if r['author']=='A-sales'];humans=[r for r in rows if r['author']=='A-requester'];require(len(rows)==6 and len(humans)==4 and len(answers)==2 and v['origins']==[r['id'] for r in humans] and len(set(r['id'] for r in rows))==6,'row totals');require(v['answers']==[r['id'] for r in answers] and [r['quote'] for r in answers]==v['origins'][:2],'quotes');turns=o['turns'];require(len(turns)==3 and len(set(t['answer'] for t in turns))==3 and [t['priorAssistantTurns'] for t in turns]==[0,1,2],'sdk');
 for i,(req,t) in enumerate(zip(fs[:3],turns)):
  req=req['input'];require(v['dm']==req['room']==t['dm'] and req['id']==t['origin']==v['origins'][i] and humans[i]['body']==req['text'] and t['source']=='model','input join');require((t['text']==answers[i]['body']) if i<2 else not any(r['body']==t['text'] for r in rows),'output join')
 for rel,h in o['sources'].items():
  path=(R/rel).resolve();require(path.is_relative_to(R) and re.fullmatch('[0-9a-f]{64}',h) and hashlib.sha256(path.read_bytes()).hexdigest()==h,'source')
 return dict(technical='PASS',formal='NOT_RUN',dm=v['dm'],org=m['target']['tenant'],employee=m['target']['employee'],managerUnavailableChecks=sum(x['phase']=='begin' for x in ops),inputs=len(humans),sdkTurns=len(turns),storedReplies=len(answers),expiryToRefusedSendMs=ops[-2]['at']-exp,expiryToRefusedNewTurnMs=ops[-1]['at']-exp,matchingInputs=len(o['sources']),remoteModelCalls=o['externalModelAttempts'])
if __name__=='__main__':
 a=argparse.ArgumentParser();a.add_argument('receipt',type=Path);print(json.dumps(verify(a.parse_args().receipt),ensure_ascii=False))
