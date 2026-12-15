"""Offline join of the retained Docker onboarding evidence. Does not import product or test drivers."""
import argparse, hashlib, json, re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LANE = ROOT / 'qa/validation/docker-unpaired-flow'

def load(p): return json.loads(p.read_bytes())
def lines(p): return [json.loads(x) for x in p.read_bytes().splitlines()]
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def check(ok, name):
    if not ok: raise ValueError(name)

def verify(run):
    check(re.fullmatch('[a-f0-9]{16}', run), 'run_id')
    p = LANE / 'evidence' / run / 'e2e.json'; j = load(p)
    check(j['id'] == run and j['outcome']=='PASS' and j['exit']==0, 'original_disposition')
    a,b = [r for r in lines(LANE/'qa-journal.jsonl') if r['id']==run]
    check((a['outcome'],b['outcome'],b['exit'])==('RUNNING','PASS',0) and b['artifact_sha256']==sha(p), 'journal')
    image = j['images']['employee']; claim = load(LANE/'evidence'/('claim-'+image.removeprefix('sha256:')+'.json'))
    check(all(claim[k]==a[k]==b[k]==j[k] for k in ('id','gate','images','manifest_sha256','inputs_sha256','docker_run')), 'single_use_claim')
    prior = load(ROOT / 'qa/verification/adoptions' / (j['manifest_sha256']+'.json'))
    check(prior['image']==image==j['worker']['image'], 'accepted_target_image')
    before,after = j['before'],j['native_final']; target='A-sales'; other='A-finance'; member='A-backup'
    check(before['rooms']==before['devices']==before['native_ledger']==[] and all(before['employees'][e]['computer_id'] is None for e in (target,other)), 'unpaired_start')
    check(before['employees'][other]==after['employees'][other] and before['sibling_fingerprint']==after['sibling_fingerprint'], 'unaffected_sibling')
    device,=after['devices']; room,=after['rooms']; intent,=after['native_ledger']; cert=j['grant_after']['receipt']; boot=j['boot_after']['scope']; c=j['control_after']; binding,=c['binding']; log,=c['pair_intents']; entry,=c['entries']; job,=c['jobs']; start,=c['starts']
    check(log[6:8]==['verified',intent['request_id']] and cert['request_id']==intent['request_id'] and cert['owner']==intent['owner_id']==member, 'single_pair_request')
    check(j['native_wire'].count(['/api/de/employees/A-sales/pair',201])==1 and j['native_wire'].count(['/api/conversations/direct',201])==1 and ['/api/computers/heartbeat',200] in j['native_wire'], 'pair_room_heartbeat')
    check(datetime.fromisoformat(device['last_seen_at'])>datetime.fromisoformat(device['paired_at']) and device['status']=='online', 'fresh_heartbeat')
    check(entry[3]==boot['computer']==cert['computer']==intent['computer_id']==device['id']==after['employees'][target]['computer_id'], 'exclusive_device')
    check(entry[4]==boot['room']==cert['room']==room['id'] and sorted(room['members'])==sorted([member,target]), 'owner_room')
    check(binding['image_id']==image and cert['target']==boot['target'] and all(binding[k]==v for k,v in boot['target'].items()) and target==boot['target']['employee']==intent['employee_id'], 'loaded_employee')
    check(entry[2]==boot['digest']==cert['digest']==binding['digest']==job[3]==start[2] and job[4]=='config_installed' and start[-1]=='start_requested', 'loaded_revision')
    check(j['worker_mounts']['/boot-data']==[binding['boot_volume'],False] and binding['pair_volume'] not in [x[0] for x in j['worker_mounts'].values()] and j['boot_after']['files']['boot.json']==[0,0,0o600,1], 'private_grant_and_boot')
    browser,=[x for x in j['browser'] if x['event']=='result']; online,=[x for x in j['browser'] if x['event']=='online']; q,=browser['quotes']; ask,reply=j['message_sql'];h=j['native_history'];work=j['reconciled']['workspace'];
    check(online['detail']['docker']['container_id']==j['worker']['id'] and online['detail']['digest']==binding['digest'] and browser['dialogs']==1 and browser['posts'].count('/api/tenants/docker-tenant/employees/A-sales/onboard')==1 and browser['member']==member and browser['member_writes']==[q['question']], 'real_operator_member')
    check(ask['author']==member and reply['author']==target and ask['id']==q['id']==reply['quote'] and reply['id']==q['reply'] and ask['body']==q['question'] and reply['body']==q['answer'], 'quoted_message')
    check(all(x['room']==room['id'] for x in [ask,reply]) and [{k:v[k] for k in hist} for v,hist in zip((ask,reply),h,strict=True)]==h and work['claims']==[ask['id']] and work['anchor']==[reply['id'],reply['sequence']] and work['scope']==[boot['target'],device['id'],room['id'],member], 'history_sql_workspace')
    cp=lines(p.parent/'checkpoints.jsonl');check([i['stage'] for i in cp]==j['checkpoints']==['fresh_scene','onboard_armed','one_member_send_armed','native_send_accepted'] and cp[-1]['public']['id']==ask['id'] and cp[2]['public']['request_id']==cert['request_id'], 'single_send')
    cl=j['cleanup'];check(cl['verified'] is True and cl['remaining_labeled']==cl['cleanup_failures']==[] and cl['shared_unchanged'] and cl['shared_volume_ids_unchanged'] and j['scratch_removed'] and browser['profile_removed'] and j['member_entry']['closed'] and j['member_ws_remaining']==0,'cleanup')
    check(j['external_calls']==j['paid_calls']==0 and j['model_counts']==dict(accepted=1,rejected=0,requests=1),'model_scope')
    return dict(action='offline_join_no_replay',run=run,receipt=p.relative_to(ROOT).as_posix(),receipt_sha256=sha(p),original_exit=j['exit'],image=image,result='PASS',target=target,member=member,room=room['id'],question_id=ask['id'],reply_id=reply['id'],reply_text=reply['body'],unchanged_shared_containers=cl['shared_container_count'],checks_scope='retained evidence, not current live state')

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('run');print(json.dumps(verify(ap.parse_args().run),ensure_ascii=False))
