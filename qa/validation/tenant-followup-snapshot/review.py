"""Offline audit of captured observations. No DB is opened, no capture is repeated."""
from pathlib import Path
from collections import Counter
from hashlib import file_digest,sha256
from datetime import datetime
import json
here=Path(__file__).resolve().parent;root=here.parents[2];L=lambda p:json.loads(p.read_bytes());ix=L(here/'review-input.json');defs=L(root/'qa/verification/gates.json')
def H(p):
    with p.open('rb') as f:return file_digest(f,'sha256').hexdigest()
def gate(rel,verdict,live=False):
    p=root/rel;s=L(p/'start.json');r=L(p/'result.json');assert s['id']==r['id']==p.parent.name and s['fingerprint']==r['fingerprint']==p.name and H(p/'start.json')==r['start_sha256'] and r['status']==verdict and r['exit_code']==int(verdict=='FAIL');assert Counter(i['case'].split('.')[-1] for i in r['items'])==Counter(s['identity']['gate']['cases']);
    if live:assert s['identity']['gate']==defs[r['id']] and all(H(root/f)==d for f,d in s['identity']['inputs'].items()) and all(i['status']=='PASS' for i in r['items'])
    return len(r['items'])
gate(ix['red'],'FAIL');gate(ix['intermediate'],'PASS');c=gate(ix['contract'],'PASS',True);reg=gate(ix['regression'],'PASS',True);n=gate(ix['native'],'PASS',True);scenes=[]
for i,rel in enumerate([*ix['failed'],ix['native']]):
    if i<2:gate(rel,'FAIL')
    m=L(root/rel/'scene.json');v=L(root/m['path']);assert H(root/m['path'])==m['sha256'] and v['sources_unchanged'] and m['cleanup'] and v['cleanup_verified'];scenes.append(v)
assert [s['scope_exit'] for s in scenes]==[2,2,0] and scenes[0]['error']['code']=='FileNotFoundError' and scenes[0]['phases']==['create_private_data'] and scenes[1]['error']['code']=='CHILD_EXIT_1' and set(scenes[1]['observations'])=={'first'};assert v['phases']==['dedicated_source','wal_before_cut','commit_while_reader_pinned','uncommitted_excluded','source_admission','private_state_removed'] and v['result']==dict(status='PASS',snapshots=2,setup_writes=3,restores=0,model_calls=0,employee_starts=0,formal_release=False)
o=v['observations'];proof=o['proof'];a,b=o['first'],o['second'];ids=proof['after_cut'];assert len(ids)==len(set(ids))==3 and proof['before_cut']==ids[:2] and proof['main_only']==ids[:1] and a['record_ids']==sorted(ids[:2]) and b['record_ids']==sorted(ids) and proof['uncommitted'] not in ids;assert proof['reader_uid']==61124 and proof['old_reader']==dict(before=2,current=3,matched=True) and proof['denials']==['CAPTURE_EXISTS','SOURCE_SET'] and proof['control_canary_unchanged'];assert a['manifest']['source']==b['manifest']['source'] and a['manifest']['binding']==b['manifest']['binding'] and a['receipt']['capture_id']!=b['receipt']['capture_id'] and a['receipt']['archive_sha256']!=b['receipt']['archive_sha256'];
for obj in (a,b):
    mf=obj['manifest'];r=obj['receipt'];assert obj['entry_names']==['business.sqlite','source.json'] and mf['rows']==len(obj['record_ids'])==r['rows'] and r['capture_id']==mf['capture_id'] and r['image_sha256']==mf['image_sha256'];assert mf['source']['journal_mode']=='wal' and mf['source']['kind']=='employee-followups-v1' and not mf['activation_allowed'] and not mf['restore_allowed'];assert mf['reader_sha256']==H(root/'de-client/group/followup-work.mjs') and sha256((json.dumps(mf,sort_keys=True,ensure_ascii=True,separators=(',',':'))+'\n').encode()).hexdigest()==r['manifest_sha256'];assert datetime.fromisoformat(mf['cut_not_before'])<=datetime.fromisoformat(mf['cut_not_after'])
p=proof['preflight'];assert p['before_sha256']==a['receipt']['image_sha256'] and p['current_sha256']==b['receipt']['image_sha256'] and (p['comparison'],p['snapshot_rows'],p['current_rows'],p['current_only'])==('retain_current',2,3,1) and not p['activation_allowed'] and not p['restore_allowed'];old=L(root/ix['previous']);assert H(root/old['scene'])==old['sha256'] and old['old_grant_rejected']=='REVOKED';print(json.dumps(dict(mode='offline_no_replay',contract_cases=c,isolated_cases=n,regression_cases=reg,isolated_attempts=len(scenes),final_archives=2,main_only_rows=len(proof['main_only']),first_rows=len(a['record_ids']),second_rows=len(b['record_ids']),uncommitted_excluded=True,recovery_writes=0,historical_preflight_replayed=False,all_private_scopes_clean=True,formal_release=False,scene=m['path'],sha256=m['sha256'])))
