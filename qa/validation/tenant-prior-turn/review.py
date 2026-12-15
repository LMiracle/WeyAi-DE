"""Offline reconciliation; do not boot an employee, alter a membership or read a token."""
from collections import Counter
from hashlib import file_digest,sha256
from pathlib import Path
import json
here=Path(__file__).resolve().parent;root=here.parents[2];L=lambda p:json.loads(p.read_bytes());ix=L(here/'index.json');H=lambda b:sha256(b).hexdigest();enc=lambda x:json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
def digest(p):
    with p.open('rb') as f:return file_digest(f,'sha256').hexdigest()
def gate(folder,state,current=False):
    p=root/folder;s=L(p/'start.json');r=L(p/'result.json');assert digest(p/'start.json')==r['start_sha256'] and r['id']==s['id']==p.parent.name and r['fingerprint']==s['fingerprint']==p.name and r['status']==state and Counter(i['case'].split('.')[-1] for i in r['items'])==Counter(s['identity']['gate']['cases']);
    if current:assert r['exit_code']==0 and all(i['status']=='PASS' for i in r['items']) and L(root/'qa/verification/gates.json')[r['id']]==s['identity']['gate'] and all(digest(root/f)==h for f,h in s['identity']['inputs'].items())
    return len(r['items'])
assert gate(ix['red'],'FAIL')==7;unit=gate(ix['unit'],'PASS',True);native=gate(ix['native'],'PASS',True);gate(ix['failed'],'FAIL');pkg=gate(ix['package'],'PASS',True);reuse=gate(ix['reused'],'PASS',True);scenes=[]
for k in ('failed','native'):
    m=L(root/ix[k]/'scene.json');v=L(root/m['path']);assert digest(root/m['path'])==m['sha256'] and m['exit_code']==v['scope_exit'] and m['cleanup'] and v['cleanup_verified'] and v['sources_unchanged'];scenes.append((m,v))
assert scenes[0][0]['error']['code']=='WIRE_OLDER';m,v=scenes[-1];assert m['exit_code']==0 and m['error'] is None and v['phases'][-1]=='private_state_removed' and all(digest(root/x)==h for x,h in v['source_sha256'].items());o=v['observations'];s=o['seed'];reads=o['reads'];orig=s['origins'];rep=s['replies'];nonce=Path(m['path']).parent.name;q='复核测试条目 '+nonce;ans=['第一笔已记录 '+nonce,'第二笔已记录 '+nonce];assert len(set(orig+rep+[s['pending']]))==5 and [line[:3] for line in s['archive']]==[[orig[0],rep[0],2],[orig[1],rep[1],4]] and s['db_sha256']==o['after_sha256'];assert s['question_hash']==H(q.encode()) and s['answer_hashes']==[H(a.encode()) for a in ans];paths={'older':orig[0],'newer':orig[1],'neighbor':orig[0],'company_admin':orig[0],'pending':s['pending'],'reply_as_origin':rep[0],'revoked':orig[0]};assert reads.keys()==paths.keys()
for k,origin in paths.items():
    r=reads[k];path='/api/de-retained-dm/'+s['room']+'/'+origin;ok=k in ('older','newer');statuses=[200,200] if ok else [403 if k=='revoked' else 404];assert r['wire']==[['GET',path,n] for n in statuses];
    if ok:
        i=orig.index(origin);assert r['exit']==0 and r['fields']==['answer','origin','question','reply'] and r['body_sha256']==H(enc(dict(question=q,answer=ans[i],origin=origin,reply=rep[i])))
    else:assert r['exit']==2 and r['fields']==['error'] and r['body_sha256']==H(enc({'error':'unavailable'}))
assert o['room_rows']==5 and o['revocation_http']==200 and o['sdk_requests_after_reads']==2 and o['reader_gets']==sum(len(r['wire']) for r in reads.values())==9;assert [s['observations']['scripted_requests'] for m0,s in scenes]==[['accepted','accepted']]*2 and v['result']==dict(status='PASS',confirmed=2,pending=1,read_model_calls=0,read_messages_posted=0,formal_A08=False);archive=L(root/ix['package']/'artifact.json');assert digest(root/ix['package']/archive['filename'])==archive['sha256'];assert archive['payload']['usr/lib/weyai-de/tenant-service/prior_turn.py']==digest(root/'de-client/service/prior_turn.py') and archive['payload']['usr/share/doc/weyai-de-group-console/member-retained-dm-read.patch']==digest(root/'de-im/patches/member-retained-dm-read.patch');old=L(root/ix['previous']);assert old['exit_code']==0 and digest(root/old['scene'])==old['sha256'];print(json.dumps(dict(mode='offline_no_replay',contracts=unit,native_cases=native,native_attempts=len(scenes),package_cases=pkg,reused_contracts=reuse,successful_reads=2,denied_reads=5,final_read_gets=9,read_model_calls=0,read_posts=0,final_scripted_seed_calls=2,scopes_clean=True,formal_A08=False,scene=m['path'],sha256=m['sha256'])))
