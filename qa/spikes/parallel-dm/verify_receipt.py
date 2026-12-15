"""Offline replay of receipt and driver integrity. No model call, no env file access."""
import hashlib,json,sys
from pathlib import Path
p=Path(sys.argv[1]);root=Path(__file__).resolve().parents[3]
def get(name):return json.loads((p/name).read_bytes())
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
manifest=get('manifest.json');assert all(sha(root/k)==v for k,v in manifest['drivers'].items());assert all(sha(p/k)==v for k,v in manifest['receipts'].items());assert get('bounds.json')['redExit']!=0 and get('bounds.json')['greenExit']==0
real=get('real-1.json');assert real['exit']==0; x=real['observation'];assert x['scope']=='--live' and x['exit']==0;d=x['dsh'];im=x['im'];assert d['oneRuntimeInitialize'] and d['twoPendingBeforeAnyModelReply'] and d['providerRequests']==2 and d['http200']==[True,True] and d['modelRequestOverlapMs']>0 and len(set(d['issued']))==2 and d['completed']==d['issued'][::-1];assert [s['session'] for s in d['turns']]==d['completed']; assert all(len({r[k] for r in im['rows']})==2 for k in ('message_id','conversation','answer_id'));assert all(len({r[k] for r in d['turns']})==2 for k in ('message_id','conversation','sdk_message_id'));assert im['sqlVerified'] and im['employeePosts']==2 and im['messagesPerDM']==2 and im['memberHistory']==im['orgBOwnConversationHistory']==200 and im['otherHumanHistory']==im['orgBHistory']==404
for r in im['rows']:
 a=[s for s in d['turns'] if s['author']==r['author']];assert len(a)==1;a=a[0];assert a['org_id']=='A' and a['employee']=='A-sales' and a['conversation']==r['conversation'] and a['message_id']==r['message_id'] and a['finish']=='completed' and a['dshFinalMatchesModel'] and a['preprojectionOtherMarkerAbsent'] and a['otherMarkerAbsentFromSessionEvents'];assert a['session']=='de-'+hashlib.sha256(json.dumps(['A','A-sales',r['conversation']]).encode()).hexdigest()[:24]
assert get('dry-dsh-1.json')['observation']['requestsToProvider']==0 and get('im-fixture-1.json')['observation']['im']['sqlVerified']; print('PASS: independent receipt/hashes; 2 human+DSH bindings, reverse completion, SQL and authorized/unauthorized views')
