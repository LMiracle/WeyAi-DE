"""Compare immutable receipts and artifacts only. No installs, model or IM calls."""
from pathlib import Path
from hashlib import file_digest,sha256
from collections import Counter
import json
here=Path(__file__).resolve().parent;root=here.parents[2];L=lambda p:json.loads(p.read_bytes());ix=L(here/'index.json')
def H(p):
    with p.open('rb') as f:return file_digest(f,'sha256').hexdigest()
def gate(folder,status,current=True):
    p=root/folder;s=L(p/'start.json');r=L(p/'result.json');assert s['id']==r['id']==p.parent.name and s['fingerprint']==r['fingerprint']==p.name and H(p/'start.json')==r['start_sha256'] and r['status']==status and Counter(i['case'].split('.')[-1] for i in r['items'])==Counter(s['identity']['gate']['cases'])
    if current:assert r['exit_code']==0 and all(i['status']=='PASS' for i in r['items']) and L(root/'qa/verification/gates.json')[r['id']]==s['identity']['gate'] and all(H(root/f)==h for f,h in s['identity']['inputs'].items())
    return len(r['items'])
def scene(k,status):
    p=ix[k];gate(p,status,status=='PASS');m=L(root/p/'scene.json');v=L(root/m['path']);assert H(root/m['path'])==m['sha256'] and m['exit_code']==v['scope_exit'] and m['cleanup'] and v['cleanup_verified'] and v['sources_unchanged'];return m,v
assert gate(ix['red'],'FAIL',False)==9;contracts=gate(ix['unit'],'PASS');assert gate(ix['prior_build'],'PASS',False)==3;build=gate(ix['build'],'PASS');reg=sum(gate(p,'PASS') for p in ix['reg']);reuse=sum(gate(p,'PASS') for p in ix['reuse']);_,first=scene('first','FAIL');_,diag=scene('diagnostic_failed','FAIL');_,fixed=scene('diagnostic_fixed','PASS');m,v=scene('native','PASS');assert first['error']['stage']=='prior_package' and 'baseline' not in first['observations'] and 'ldconfig' in diag['observations']['package_failure']['diagnostic'] and fixed['result']['employee_starts']==0 and v['phases'][-2:]==['member_read','private_state_removed'];o=v['observations'];r=o['baseline']['records'];b=o['baseline']['im'];h=o['history_lookup'];pk=L(here/'packages.json');seen=[]
for name,tag in [('old','prior_install'),('candidate','candidate_install')]:
    p=pk[name];a=L(root/p['artifact']);c=o[tag];assert H(root/p['archive'])==a['sha256']==c['archive']==p['sha256'] and c['status']=='install ok installed|'+p['version']+'|amd64' and c['worker']==a['payload']['usr/lib/weyai-de/tenant-service/tenant_worker.py'] and c['retention']==a['payload']['usr/lib/weyai-de/tenant-service/retained_turn.py'];seen.append(c)
assert seen[0]['archive']!=seen[1]['archive'] and seen[0]['worker']!=seen[1]['worker'];pids=set();old=o['old_live'];assert not r['boot'] and old['worker']==seen[0]['worker']
for n in ['old','candidate','restarted']:
    worker=o[n+'_live'];assert o[n+'_stop']['exited'] and worker['uid']==61124 and worker['state']==r['state'] and worker['db']==r['db'] and worker['online']==old['online'];pids.add((worker['pid'],worker['start']))
    if n!='old':
        got=o[n+'_state'];assert got['records']==r|dict(boot=[['readable',r['archive']]]) and got['seen_after']>got['seen_before'] and got['device']==worker['online']['computer'] and worker['worker']==seen[1]['worker']
assert len(pids)==3 and len(b)==h['im_rows']==2 and b[0]['id']==r['origin']==h['origin']==b[1]['quote'] and b[1]['id']==r['reply']==h['reply'] and r['claims']==1 and h['db_before']==h['db_after'] and h['model_requests']==1 and h['gets']==[['GET','/api/de-retained-dm/'+b[0]['room']+'/'+h['origin'],200]]*2;body=dict(origin=h['origin'],reply=h['reply'],question=b[0]['body'],answer=b[1]['body']);assert sha256(json.dumps(body,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()==h['body_sha256'];assert v['result']==dict(status='PASS',old_turns=1,candidate_starts=2,new_posts=0,new_model_calls=0,retained_reads=1,formal_A08=False);print(json.dumps(dict(mode='offline_no_replay',contract_cases=contracts,build_cases=build,regressions=reg,reused_contracts=reuse,native_pass=1,native_attempts=2,package_diagnostic_attempts=2,same_state=True,same_db=True,distinct_workers=len(pids),new_model_calls=0,new_posts=0,reads=1,all_scopes_clean=True,formal_A08=False,scene=m['path'],sha256=m['sha256'])))
