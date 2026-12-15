"""One-shot Docker unpaired admission. No write until release gate and unique claim."""
from contextlib import closing
import importlib.util
import inspect
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import traceback
from uuid import uuid4

from preflight import CANDIDATE, append, artifact, error, hashes, installed_cleanup, now, write
from unpaired_scene import (BASE_HOST, CTX, EMPTY_MODEL, Engine, HERE, IM, MANAGER, MIGRATION, OWNER, PATCH, PIN,
                            PREFIX, PRIOR, RELAY, ROOT, SIBLING, TARGET, UnpairedScene, native_peer, need, sha, wait)
from browser_overlay import prepare_browser

sys.path[:0] = [str(ROOT/'de-server/tenant'), str(HERE.parent/'tenant-single-console')]
# These modules are unchanged helpers, not the previous acceptance scenario.
prior_spec = importlib.util.spec_from_file_location('docker_prepaired_helpers', PRIOR/'run.py')
previous = importlib.util.module_from_spec(prior_spec)
prior_spec.loader.exec_module(previous)
from employees import Employees
from runtime_gate import RuntimeGate
from store import canon
from tenant_delivery import Delivery
from member_entry import entry
import live_web

ORG, WORKSPACE, ACTOR = previous.A, previous.W, previous.ACTOR
QUESTION, ANSWER = previous.QUESTIONS[0]
PY = '/usr/bin/python3'


class AdmissionEngine(Engine):
    def reserve_product(self, binding):
        super().reserve_product(binding)
        # Docker copies image labels into containers, even when the adapter
        # passes only target labels on create/run. Accept the exact variant only.
        for role in ('worker','helper'):
            self.product_labels[role][PREFIX+'image']='employee-pair-v1'
        self.product_labels['pair-helper'] = self.product_labels['helper'] | {PREFIX+'role':'pair-helper'}

    def collect_product(self):
        if self.product_names:
            filters = [v for k,value in self.instance_labels.items() for v in ('--filter',f'label={k}={value}')]
            for ident in self.raw('container','ls','-aq','--no-trunc',*filters).decode().split():
                if ident in self.old or ident in self.containers:
                    continue
                got = self.inspect(ident,optional=True)
                if got and got['labels'].get(PREFIX+'role') == 'pair-helper':
                    need(got['labels']==self.product_labels['pair-helper'],'PAIR_HELPER_NOT_OWNED')
                    self.containers[ident]=got['labels']
        super().collect_product()


class Browser(previous.Browser):
    def __init__(self, tmp, config, record, env):
        # Same Chrome/CDP controller, with an isolated generated driver.
        from queue import Queue
        from threading import Thread
        script = prepare_browser(tmp)
        node = shutil.which('node')
        chrome = Path('C:/Program Files/Google/Chrome/Application/chrome.exe')
        need(node and chrome.is_file(),'WINDOWS_CHROME_NODE_REQUIRED')
        self.queue = Queue(); self.record = record
        self.proc = subprocess.Popen([node,str(script)],cwd=ROOT,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        def pump():
            try:
                for line in self.proc.stdout:
                    if len(line)>32768: break
                    self.queue.put(json.loads(line))
            finally:
                self.queue.put(None)
        self.reader=Thread(target=pump,daemon=True); self.reader.start()
        self.send(config|{'temp':str(tmp),'chrome':chrome.as_posix()})


def control(store):
    data = previous.sql(store)
    import sqlite3
    with closing(sqlite3.connect(store.path.as_uri()+'?mode=ro',uri=True)) as db:
        data['pair_intents'] = [list(r) for r in db.execute('SELECT org,employee,digest,revision,owner,origin,state,request_id,actor FROM pair_intents')]
        data['grants'] = [list(r) for r in db.execute('SELECT org,employee,engine_id,volume FROM docker_pair_grants')]
    return data


OBSERVE = """import json,os,pathlib,stat,sys
root=pathlib.Path('/observe'); mode=sys.argv[1]; result={}
def stat_leaf(p):
 s=p.lstat();return [s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode),s.st_nlink]
if mode=='grant':
 s=root.stat();result['root']=[s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode)];result['files']={p.name:stat_leaf(p) for p in root.iterdir()};
 p=root/'done.json'
 if p.is_file():
  item=json.loads(p.read_bytes())['receipt'];result['receipt']={k:item[k] for k in ('format','target','revision','digest','owner','request_id','computer','room')}
elif mode=='boot':
 result['files']={p.name:stat_leaf(p) for p in root.iterdir()}
 p=root/'boot.json'
 if p.is_file():
  item=json.loads(p.read_bytes());result['scope']={k:item[k] for k in ('target','revision','digest','public','computer','room','im_base','model_base')};result['credential_present']=isinstance(item.get('device_token'),str) and len(item['device_token'])==43
print(json.dumps(result))
"""


def observe_volume(d, volume, kind):
    d.check_volume(volume)
    cid=d.create(f'observe-{kind}-{uuid4().hex[:8]}',RELAY,['--user','0:0',*d.mount(volume,'/observe',True),'--entrypoint',PY],['-IB','-c',OBSERVE,kind])
    try:
        return json.loads(d.raw('start','-a',cid))
    finally:
        d.remove(cid)


def provision(d,s,image,boot,grant,fields):
    # The original fixture's generated sessions only. The captured bytes go
    # straight into the root-only product stdin; neither process prints them
    # to a terminal, nor do they enter the console, filesystem or argv.
    script = """const fs=require('node:fs');
const m=JSON.parse(fs.readFileSync('/state/app/sessions.json','utf8'));
const v={manage_session:m['test-owner'],member_session:m['A-backup']};
if(!Object.values(v).every(x=>typeof x==='string'&&/^[A-Za-z0-9_-]{43}$/.test(x))||v.manage_session===v.member_session)process.exit(3);
process.stdout.write(JSON.stringify(v));"""
    need(d.check_container(s.im),'SYNTHETIC_IM_SCOPE')
    d.check_volume(boot); d.check_volume(grant)
    result=d.raw('exec','--user','11001:11001',s.im,'/usr/bin/node','-e',script)
    secrets=json.loads(result)
    need(set(secrets)=={'manage_session','member_session'},'SYNTHETIC_SESSION_SHAPE')
    frame=canon(fields|secrets).encode()
    del result,secrets
    cid=d.create('grant-provision',image,['-i','--log-driver','none','--no-healthcheck','--user','0:0',
                *d.mount(boot,'/boot-data',True),*d.mount(grant,'/pair-grant')],['provision-pair'],
                labels=d.labels()|{PREFIX+'image':'employee-pair-v1'})
    try:
        # Log driver none keeps no copy; attach stdout is only its fixed public acknowledgment.
        need(json.loads(d.raw('start','-ai',cid,data=frame))=={'provisioned':True},'PAIR_GRANT_PROVISION')
    finally:
        del frame
        d.remove(cid)


def native_join(s,before,ctl,target,pin,origin,proof):
    fresh=s.snapshot()
    proof['native_paired']=fresh
    need(len(fresh['native_ledger'])==len(fresh['devices'])==len(fresh['rooms'])==1,'TARGET_NATIVE_CARDINALITY')
    led,dev,room=fresh['native_ledger'][0],fresh['devices'][0],fresh['rooms'][0]
    computer=dev['id']; room_id=room['id']; rid=led['request_id']
    need(re.fullmatch('[a-f0-9]{32}',rid) and led==dict(company_id=WORKSPACE,employee_id=TARGET,owner_id=OWNER,actor_id=MANAGER,
            host=target['host'],instance=target['instance'],computer_id=computer,request_id=rid,created_at=led['created_at']), 'NATIVE_LEDGER_JOIN')
    need(dev['id']==fresh['employees'][TARGET]['computer_id'] and fresh['employees'][TARGET]['engine']=='claude' and
         fresh['employees'][TARGET]['runtime_assignment_id']!=before['employees'][TARGET]['runtime_assignment_id'] and
         dev['company_id']==WORKSPACE and dev['owner_user_id']==OWNER and dev['name']=='de-seat-'+sha(target['instance'].encode()) and
         dev['kind']=='local' and dev['available_engines']==['claude'] and dev['credential_present'] and dev['no_pair_code'] and
         dev['status']=='online' and dev['revoked_at'] is None and dev['daemon_version']=='weyai-tenant/1' and dev['last_seen_at']>before['db_now'], 'NATIVE_DEVICE_AND_HEARTBEAT_JOIN')
    need(room==dict(id=room_id,company_id=WORKSPACE,kind='direct',members=sorted([OWNER,TARGET])) and
         fresh['workspace_no_pair_codes'] and fresh['prior_placements']==[] and fresh['employees'][SIBLING]==before['employees'][SIBLING] and
         fresh['sibling_fingerprint']==before['sibling_fingerprint'],'NATIVE_ROOM_OR_SIBLING_DRIFT')
    need(ctl['entries']==[[ORG,TARGET,pin,computer,room_id,origin]] and ctl['pair_intents']==[[ORG,TARGET,pin,1,OWNER,origin,'verified',rid,ACTOR]] and
         ctl['starts']==[[ORG,TARGET,pin,ACTOR,'start_requested']] and ctl['jobs']==[[ORG,TARGET,1,pin,'config_installed']] and not ctl['replacements'], 'CONTROL_LEDGER_JOIN')
    wire=s.wire_events(); proof['native_wire']=wire
    routes=[p for p,c in wire]
    p=f'/api/de/employees/{TARGET}/pair'; dm='/api/conversations/direct'; hb='/api/computers/heartbeat'
    need([r for r in wire if r[0]!=hb]==[[p,201],[dm,201]] and [hb,200] in wire and routes[:2]==[p,dm], 'EXACT_NATIVE_PAIR_DM_HEARTBEAT')
    return computer,room_id,rid


def transcript(d,s,worker,question,answer,target,computer,proof,*,ui=None):
    # Reconcile from readback only, even if the browser observer did not capture
    # its final frame. Never recreate the room or issue another member POST.
    sql=s.audit(); history=s.im_json('history',OWNER,s.room)
    proof['native_history']=history
    proof['message_sql']=sql['messages']
    proof['model_counts']=s.model()
    if len(history)!=2:
        return False
    first,reply=history
    if (first['author'],first['body'],first['quote'],reply['author'],reply['body'],reply['quote']) != (OWNER,question,None,TARGET,answer,first['id']):
        return False
    q=[dict(id=first['id'],reply=reply['id'],question=question,answer=answer)]
    if ui is not None:
        need(ui==[q[0]|{'http':202}],'UI_TO_NATIVE_MESSAGE_JOIN')
    proof['reconciled']=previous.reconcile(d,s,worker,q,target,computer)
    return True


def scenario(d,s,tmp,image,proof,checkpoint):
    prev_sql=proof['before']=s.start_empty(proof)
    store=Employees(tmp/'tenant.sqlite'); delivery=Delivery(store); gate=RuntimeGate(delivery)
    host=d.name('host')
    store.provision(ORG,'隔离 Docker 定向入职', WORKSPACE, ACTOR)
    store.resource(ORG,'owner',OWNER,'普通成员 A-backup')
    store.resource(ORG,'host',host,'本轮 Docker Desktop')
    delivery.register_docker_host(ACTOR,ORG,host,CTX,d.id)
    profile=dict(name='合成金额核对助手',owner=OWNER,host=host,soul='只汇总给出的合成金额。',agent='',memory='',rules='',groups=[],skills=[],plugins=[])
    peer=native_peer(s); proof.update(browser=[],member_entry={})
    worker=computer=target=None
    try:
        with entry(peer,proof['member_entry']) as member,previous.server(store,proof) as (admin_origin,admin_grant):
            origin=member.origin+'/'
            browser=Browser(tmp,dict(origin=admin_origin,grant=admin_grant,actor=ACTOR,org=ORG,workspace=WORKSPACE,emp=TARGET,profile=profile,
                                    im=member.origin,member_cookie=member.cookie,index_sha=proof['member_entry']['index_sha256']),proof['browser'],d.proc_env)
            try:
                frozen=browser.get('frozen',45); pin=frozen['digest'];need(re.fullmatch('[a-f0-9]{64}',pin),'BROWSER_DIGEST')
                keys=delivery.docker.seat_info(ACTOR,ORG,TARGET,pin)
                target,public=keys['target'],keys['public']
                need(keys==dict(target=target,revision=1,digest=pin,public=public) and
                     {k:target[k] for k in ('tenant','workspace','employee','host')}==dict(tenant=ORG,workspace=WORKSPACE,employee=TARGET,host=host),'FROZEN_APPROVAL_SCOPE')
                d.instance_labels={PREFIX+k:target[k] for k in ('tenant','employee','instance')}
                relay=s.bridge(); boot=d.volume('boot','boot'); grant=d.volume('pair','pair')
                binding=target|dict(revision=1,digest=pin,context=CTX,engine_id=d.id,image_id=image,relay_id=relay,boot_volume=boot,pair_volume=grant,pair_owner=OWNER)
                d.reserve_product(binding)
                provision(d,s,image,boot,grant,keys|dict(owner=OWNER,im_base='http://127.0.0.1:18443',model_base='http://127.0.0.1:18444/v1'))
                proof['grant_before']=observe_volume(d,grant,'grant');proof['boot_before']=observe_volume(d,boot,'boot')
                need(proof['grant_before']=={'root':[0,0,0o700],'files':{k:[0,0,0o600,1] for k in ('approval.json','sessions.json')}} and
                     proof['boot_before']=={'files':{}},'PROVISION_PERMISSIONS')
                approval=delivery.authorize_docker(ACTOR,ORG,TARGET,pin,image,relay,boot,pair_volume=grant)
                need(approval==dict(target=target,revision=1,authorized=pin,public=public),'AUTHORIZATION_RECEIPT')
                gate.pairing.allow(ACTOR,ORG,TARGET,pin,origin)
                pre=proof['control_before']=control(store)
                need(pre['binding']==[binding] and pre['grants']==[[ORG,TARGET,d.id,grant]] and
                    pre['pair_intents']==[[ORG,TARGET,pin,1,OWNER,origin,'allowed',None,None]] and not any(pre[k] for k in ('entries','starts','replacements')) and
                    not s.wire_events() and s.model()==EMPTY_MODEL and s.snapshot()['native_ledger']==[], 'PRECONFIRM_NOT_UNPAIRED')
                checkpoint('onboard_armed',{'binding':binding,'control_before':pre})
                browser.send({'op':'authorized'})  # Browser will click a single confirmation.
                online=browser.get('online',170); dock=online['detail']['docker']; worker=dock['container_id'];vol=dock['state_volume']
                proof['worker']=previous.record_launch(d,worker,vol,image,relay,boot,target)
                mounts=d.check_container(worker)['mounts']; proof['worker_mounts']={m['Destination']:[m['Name'],m['RW']] for m in mounts}
                need(len(mounts)==4 and all(m['Name']!=grant for m in mounts) and proof['worker_mounts']['/boot-data']==[boot,False],'GRANT_MOUNTED_TO_WORKER')
                proof['control_after']=control(store)
                computer,s.room,rid=native_join(s,prev_sql,proof['control_after'],target,pin,origin,proof)
                peer.im.rooms[OWNER]=s.room
                proof['boot_after']=observe_volume(d,boot,'boot');proof['grant_after']=observe_volume(d,grant,'grant')
                need(proof['boot_after']==dict(files={'boot.json':[0,0,0o600,1]},credential_present=True,scope=keys|
                     dict(computer=computer,room=s.room,im_base='http://127.0.0.1:18443',model_base='http://127.0.0.1:18444/v1')) and
                     proof['grant_after']['receipt']==dict(format='de-paired/1',target=target,revision=1,digest=pin,owner=OWNER,request_id=rid,computer=computer,room=s.room) and
                     proof['grant_after']['root']==[0,0,0o700] and proof['grant_after']['files']=={k:[0,0,0o600,1] for k in ('approval.json','sessions.json','attempt.json','done.json')},'GRANT_BOOT_JOIN')
                need(s.im_json('history',OWNER,s.room)==[] and s.model()==EMPTY_MODEL,'ROOM_NOT_EMPTY_BEFORE_USER')
                browser.send({'op':'native','room':s.room}); ready=browser.get('member_ready',70)
                expected=live_web._assets(); match=ready['assets']
                need(ready['member']==OWNER and match.get('/')==proof['member_entry']['index_sha256'] and sum(x.endswith('.js') for x in match)>0 and
                     all(sha(expected[k.lstrip('/') or 'index.html'])==v for k,v in match.items()) and wait(lambda:peer.ws_open_count,'MEMBER_WS',12),'ORIGINAL_WEB_AUTH_AND_BYTES')
                checkpoint('one_member_send_armed',{'room':s.room,'computer':computer,'request_id':rid})
                peer.arm(QUESTION); browser.send(dict(op='turn',question=QUESTION,answer=ANSWER))
                accepted=browser.get('accepted',45)
                need(accepted['http']==202 and peer.sends==[(202,accepted['id'])],'ONE_ORIGINAL_MEMBER_SEND')
                checkpoint('native_send_accepted',accepted)
                quotes=browser.get('turn',115)['quotes']
                need(transcript(d,s,worker,QUESTION,ANSWER,target,computer,proof,ui=quotes),'QUOTED_TRANSCRIPT_NOT_PROVEN')
                final=browser.get('result',25)
                need(final['stage']=='done' and final['dialogs']==1 and final['profile_removed'] and final['denied']==0 and
                     len(final['member_writes'])==1 and sum(p.endswith('/onboard') for p in final['posts'])==1,'BROWSER_FINAL')
                last=s.snapshot(); proof['native_final']=last
                need(last['native_ledger']==proof['native_paired']['native_ledger'] and last['rooms']==proof['native_paired']['rooms'] and
                     last['sibling_fingerprint']==prev_sql['sibling_fingerprint'] and last['messages']==2,'FINAL_NATIVE_SCOPE_DRIFT')
            finally:
                browser.close()  # Drain browser; the server context then drains admitted control handlers.
    except Exception:
        # Persist narrow evidence before resource teardown; do not resubmit.
        for k,observe in [('control_reconciled',lambda:control(store)),('native_reconciled',s.snapshot),('native_wire_reconciled',s.wire_events)]:
            try: proof[k]=observe()
            except Exception as exc: proof[k+'_error']=error(exc)
        proof['member_send_receipts']=peer.sends
        if worker and s.room and computer:
            try: proof['delivery_reconciled_without_resend']=transcript(d,s,worker,QUESTION,ANSWER,target,computer,proof)
            except Exception as exc: proof['delivery_readback_error']=error(exc)
        raise
    finally:
        peer.close(); proof['member_ws_remaining']=len(peer.sockets)
        need(not peer.sockets and not peer.processes,'MEMBER_WS_NOT_CLOSED')


def admitted(d):
    raw=CANDIDATE.read_bytes(); m=json.loads(raw); image=m.get('image_id')
    need(m.get('state') in ('smoke_passed','verified') and m.get('context')==CTX and m.get('engine_id')==d.id and m.get('platform')=='linux/amd64' and
         m.get('image_version')=='employee-pair-v1','CANDIDATE_NOT_VERIFIED')
    d.image(image)
    data=d.raw('image','inspect','--format','{{json (index .Config.Labels "com.weyai.de.image")}} {{json .Config.Entrypoint}} {{json .Config.ExposedPorts}}',image).decode().strip()
    need(data=='"employee-pair-v1" ["/usr/bin/python3","-IB","/opt/weyai-de/employee/seat.py"] null' or
         data=='"employee-pair-v1" ["/usr/bin/python3","-IB","/opt/weyai-de/employee/seat.py"] {}','CANDIDATE_NOT_TARGETED_IMAGE')
    need('pair_volume' in inspect.signature(Delivery.authorize_docker).parameters,'CONTROL_PAIR_INTERFACE_MISSING')
    return image,sha(raw)


def main():
    need(os.name=='nt' and len(sys.argv)==2 and sys.argv[1]=='--once','USAGE_DOCKER_UNPAIRED_ONCE')
    # Read-only gate first. No scene, volume, provisioning, browser or thread
    # can start from a missing/unverified candidate, or a previously claimed ID.
    d=AdmissionEngine()
    image,manifest=admitted(d)
    lane=HERE/'evidence'; lane.mkdir(exist_ok=True)
    lock=lane/('claim-'+image.removeprefix('sha256:')+'.json')
    nonce=uuid4().hex[:16]; evidence=lane/nonce/'e2e.json'; points=lane/nonce/'checkpoints.jsonl'
    command='python -B qa/validation/docker-unpaired-flow/e2e.py --once'
    inputs=hashes((HERE/'e2e.py',HERE/'unpaired_scene.py',HERE/'preflight.py',HERE/'browser_overlay.py',
                   PRIOR/'run.py',PRIOR/'isolated.py',PRIOR/'scene.py',PRIOR/'member-in-im.cjs',PRIOR/'browser.mjs',BASE_HOST,PATCH,MIGRATION,
                   ROOT/'de-server/tenant/docker_target.py', ROOT/'de-server/tenant/docker_control.py',ROOT/'de-server/tenant/runtime_gate.py',
                   ROOT/'de-server/tenant/tenant_delivery.py',ROOT/'de-server/tenant/pairing_control.py',ROOT/'de-server/tenant/app.js'))
    header=dict(gate='docker-unpaired.browser-native-once.v1',id=nonce,command=command,started_at=now(),inputs_sha256=inputs,
                context=CTX,engine=d.id,docker_run=d.run_id,images=dict(employee=image,im=IM,relay=RELAY),
                manifest_sha256=manifest,artifacts=[artifact(p) for p in (lock,evidence,points)])
    write(lock,header|{'outcome':'RUNNING','exit':None})
    evidence.parent.mkdir(exist_ok=False)
    append(header|{'outcome':'RUNNING','exit':None,'cleanup':'UNKNOWN'})
    stages=[]
    def checkpoint(stage, public):
        entry=dict(at=now(),stage=stage,public=public)
        with points.open('a',encoding='utf8',newline='\n') as f:
            f.write(json.dumps(entry,sort_keys=True)+'\n'); f.flush(); os.fsync(f.fileno())
        stages.append(stage)
    proof=header|dict(cumora_commit=PIN,external_calls=0,paid_calls=0)
    tmp=None;rc=1;status='FAIL'
    try:
        scratch=Path(os.environ['LOCALAPPDATA']).resolve()/'hermes/cache/scratch'
        need(scratch.is_dir() and scratch.resolve()==scratch,'HERMES_SCRATCH_REQUIRED')
        with TemporaryDirectory(prefix=d.run_id+'-',dir=scratch) as raw:
            tmp=Path(raw)
            try:
                checkpoint('fresh_scene',{})
                scene=UnpairedScene(d,tmp,proof)
                scenario(d,scene,tmp,image,proof,checkpoint)
            finally:
                proof['cleanup']=installed_cleanup(d)
                need(proof['cleanup']['verified'],'OWNED_CLEANUP_NOT_VERIFIED')
        need(not tmp.exists(),'SCRATCH_CLEANUP_NOT_VERIFIED'); rc=0; status='PASS'
    except Exception as exc:
        proof['error']=error(exc)
        proof['sites']=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(exc.__traceback__)[-8:]]
        if not proof.get('cleanup',{}).get('verified') or 'onboard_armed' in stages:
            # Persist verified sub-observations, but do not upgrade a missing
            # browser or admission observation to a completed business gate.
            status='UNKNOWN'
    proof.update(outcome=status,exit=rc,completed_at=now(),scratch_removed=tmp is not None and not tmp.exists(),checkpoints=stages)
    write(evidence,proof)
    append(header|{k:proof[k] for k in ('outcome','exit','completed_at')}|dict(
        cleanup='VERIFIED' if proof['scratch_removed'] and proof.get('cleanup',{}).get('verified') else 'UNKNOWN',
        artifact_sha256=sha(evidence.read_bytes()),error=proof.get('error')))
    print(json.dumps({k:proof[k] for k in ('outcome','exit','error','sites','artifacts') if k in proof}))
    return rc


if __name__=='__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print(json.dumps(dict(outcome='NOT_RUN',error=error(exc))))
        sys.exit(2)
