"""Same-run Docker acceptance; all business sends come from original Cumora Web."""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import traceback

from isolated import CTX, Engine, HEX, PREFIX, RELAY, ROOT, need, wait
from scene import Scene, native_peer

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT/'de-server/tenant'), str(HERE.parent/'tenant-single-console'), str(ROOT/'demo')]
A, W, EMP, OWNER, ACTOR = 'docker-tenant', 'A', 'A-sales', 'A-backup', 'qa-operator'
QUESTIONS = [('请汇总两笔合成金额：104元和207元，只返回合计。','合计311元。'),
             ('请汇总两笔合成金额：315元和409元，只返回合计。','合计724元。')]
PY = '/usr/bin/python3'
STATE_SQL = """import json,sqlite3
from contextlib import closing
with closing(sqlite3.connect('file:/state/worker/progress.sqlite?mode=ro',uri=True)) as d:
 print(json.dumps(dict(scope=json.loads(d.execute('SELECT binding FROM scope WHERE k=1').fetchone()[0]), claims=[r[0] for r in d.execute('SELECT id FROM claims ORDER BY rowid')], anchor=d.execute('SELECT id,seq FROM anchor WHERE k=1').fetchone())))
"""
BOOT_WRITER = """import json,os,pathlib,stat,sys
p=pathlib.Path('/boot'); d=p.stat(); assert (d.st_uid,d.st_gid)==(0,0) and not (d.st_mode & 0o022) and not list(p.iterdir())
raw=sys.stdin.buffer.read(8193); assert len(raw)<=8192 and isinstance(json.loads(raw),dict)
with open(os.open(p/'boot.json', os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),'wb') as out:
 out.write(raw);out.flush();os.fsync(out.fileno());s=os.fstat(out.fileno());assert (s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode),s.st_nlink)==(0,0,0o600,1)
print('{"boot_uid":0,"boot_gid":0,"boot_mode":"0600"}')
"""


def code(e):
    text = getattr(e, 'code', str(e))
    return text if re.fullmatch('[A-Z0-9_]{3,80}', text) else type(e).__name__


class Browser:
    def __init__(self, tmp, config, record, env):
        node = shutil.which('node')
        chrome = Path('C:/Program Files/Google/Chrome/Application/chrome.exe')
        need(node and chrome.is_file(), 'WINDOWS_CHROME_NODE_REQUIRED')
        self.queue = Queue()
        self.record = record
        self.proc = subprocess.Popen([node, str(HERE/'browser.mjs')], cwd=ROOT, env=env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        def pump():
            try:
                for line in self.proc.stdout:
                    if len(line) > 32768:
                        break
                    self.queue.put(json.loads(line))
            finally:
                self.queue.put(None)
        self.reader = Thread(target=pump, daemon=True); self.reader.start()
        self.send(config | {'temp':str(tmp),'chrome':chrome.as_posix()})

    def send(self, value):
        self.proc.stdin.write(json.dumps(value).encode()+b'\n'); self.proc.stdin.flush()

    def get(self, event, timeout=90):
        try: got = self.queue.get(timeout=timeout)
        except Empty: raise RuntimeError('BROWSER_EVENT_TIMEOUT') from None
        need(isinstance(got,dict), 'BROWSER_PIPE_EOF')
        label = got.pop('event',None)
        need(isinstance(label,str) and label not in ('member_cookie','grant'),'BROWSER_EVENT')
        self.record.append(got | {'event':label})
        if label == 'result' and got.get('error'):
            raise RuntimeError(got['error'])
        need(label == event, 'BROWSER_EVENT_ORDER')
        return got

    def close(self):
        if not self.proc.stdin.closed:
            self.proc.stdin.close()
        try: self.proc.wait(12)
        except subprocess.TimeoutExpired:
            self.proc.kill(); self.proc.wait(5)
        self.reader.join(5)
        self.proc.stdout.close()
        while not self.queue.empty():
            msg = self.queue.get_nowait()
            if msg and msg.get('event') == 'result': self.record.append(msg)
        need(not self.reader.is_alive(),'CHROME_PIPE_DRAIN')


@contextmanager
def server(store, proof):
    from web import make_server
    http, grant = make_server(store, ACTOR, 0)  # Normal production resolver; no injected delivery or target.
    http.daemon_threads = False  # Let admitted requests settle before cleaning resources.
    th = Thread(target=http.serve_forever, daemon=True); th.start()
    addr, port = http.server_address
    need(addr == '127.0.0.1', 'ADMIN_HTTP_NOT_LOCAL')
    try:
        with closing(HTTPConnection(addr,port,timeout=5)) as h:
            h.request('GET',f'/api/tenants/{A}/employees/{EMP}')
            r=h.getresponse(); need(r.status==401 and json.loads(r.read())=={'error':'SIGN_IN'}, 'ANONYMOUS_TENANT_PROTECTION')
        proof['anonymous_tenant_http'] = 401
        yield f'http://{addr}:{port}', grant
    finally:
        http.shutdown(); th.join(6); http.server_close()


def sql(store):
    with closing(sqlite3.connect(store.path.as_uri()+'?mode=ro',uri=True)) as d:
        need(d.execute('PRAGMA integrity_check').fetchone()==('ok',), 'CONTROL_SQL_INTEGRITY')
        read = lambda q: [list(r) for r in d.execute(q)]
        result = dict(hosts=read('SELECT org,host,context,engine_id FROM docker_hosts'),
                      frozen=read('SELECT org,id,rev,sha,actor FROM candidates'),
                      jobs=read('SELECT org,employee,rev,sha,state FROM profile_jobs'),
                      entries=read('SELECT org,employee,digest,computer,room,origin FROM runtime_entries'),
                      starts=read('SELECT org,employee,digest,actor,state FROM runtime_starts'),
                      replacements=read('SELECT org,employee,digest,old_id,actor,state,new_id FROM docker_replacements'),
                      binding=[json.loads(r[0]) for r in read('SELECT binding FROM docker_seats')])
        return result


def device(scene, info, *, ever=False, after=None):
    v = scene.audit()
    need(len(v['devices'])==len(v['assignments'])==1,'IM_DEVICE_CARDINALITY')
    d, a = v['devices'][0], v['assignments'][0]
    need((d['id'],a['agent'],a['computer'],a['engine'])==(info,EMP,info,'claude') and not d['revoked_at'] and
         bool(a['assignment_generation']) and any(x=={'id':OWNER,'kind':'human','role':'member'} for x in v['members']), 'IM_SCOPE')
    if ever and not (d['status']=='online' and d['daemon_version']=='weyai-tenant/1' and d['last_heartbeat'] and
                     (after is None or d['last_heartbeat']>after)):
        return None
    return {'device':d,'assignment':a,'db_now':v['db_now']}


def worker_state(d, cid):
    need(d.check_container(cid),'WORKSPACE_EXACT_CONTAINER')
    raw=d.raw('exec','--user','65534:65534',cid,PY,'-IB','-c',STATE_SQL)
    return json.loads(raw)


@contextmanager
def old_lifecycle(d,cid):
    # Subscribe before the click. Shared healthchecks can overwrite Docker's
    # bounded global event backlog while the product waits on its many reads.
    need(d.check_container(cid),'OLD_DOCKER_EVENT_SCOPE')
    since=datetime.now(timezone.utc).isoformat().replace('+00:00','Z')
    selector=['events','--since',since,'--filter','type=container','--filter','container='+cid,
              '--filter','event=stop','--filter','event=destroy','--format','{{.Action}} {{.Actor.ID}} {{.TimeNano}}']
    proc=subprocess.Popen(d.cli+selector,cwd=ROOT,env=d.proc_env,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    q=Queue()
    def gather():
        for line in proc.stdout:
            q.put(line)
    thread=Thread(target=gather,daemon=True);thread.start()
    def observed():
        events=[]
        for _ in range(2):
            try: line=q.get(timeout=8)
            except Empty: break
            action, ident, at=line.decode().split()
            need(ident==cid and at.isnumeric(),'DOCKER_EVENT_SCOPE')
            events.append([action,int(at)])
        return events
    try: yield observed
    finally:
        proc.terminate();proc.wait(8);thread.join(5);proc.stdout.close()


def failure_readback(d, scene, store, proof):
    proof['failed_control_sql']=sql(store)
    proof['failed_im']=scene.audit()
    if not d.product_names:
        return
    worker=d.raw('container','inspect','--format','{{.Id}}',d.product_names['worker'],optional=True)
    if worker:
        cid=worker.decode().strip();rec=d.inspect(cid)
        if rec['labels']==d.product_labels['worker']:
            proof['failed_worker']={k:rec[k] for k in ('id','running','started_at','exit_code')}
    ctrl=d.product_names['control']
    if d.raw('volume','inspect','--format','{{.Name}}',ctrl,optional=True) is None:
        return
    d.volumes[ctrl]=d.product_labels['control'];d.check_volume(ctrl)
    script="""import json, pathlib
p=pathlib.Path('/observe'); result={}
for name in ('lifecycle','consumed'):
 f=p/(name+'.json')
 if f.is_file():
  v=json.loads(f.read_bytes());result[name]={k:v[k] for k in ('phase','container_id','started_at','old_id') if k in v}
print(json.dumps(result))
"""
    cid=d.create('journal-reader',RELAY,[*d.mount(ctrl,'/observe',True),'--entrypoint',PY],['-IB','-c',script])
    try: proof['failed_journal']=json.loads(d.raw('start','-a',cid,timeout=15))
    finally: d.remove(cid)


def record_launch(d, cid, state_volume, image, relay, boot, target):
    p=d.adopt(cid,image,relay,boot,target['instance'])
    need(p['running'] and any(m.get('Name')==state_volume and m.get('Destination')=='/state' and m.get('RW') is True for m in p['mounts']), 'STATE_VOLUME_BINDING')
    return {'id':cid,'image':image,'state_volume':state_volume,'network':p['network'],'started_at':p['started_at']}


def reconcile(d, scene, cid, q, target, computer):
    rid=q[-1]['reply']; keys=('id','room','author','body','quote')
    expected=[]
    for turn in q:
        for id,who,body,quote in [(turn['id'],OWNER,turn['question'],None),(turn['reply'],EMP,turn['answer'],turn['id'])]:
            expected.append(dict(zip(keys,(id,scene.room,who,body,quote))))
    raw=scene.audit(); db=raw['messages']; history=scene.im_json('history',OWNER,scene.room)
    need(history==expected and [{k:x[k] for k in keys} for x in db]==expected and
        all(x['room_kind']=='direct' and x['members']==[OWNER,EMP] for x in db) and raw['agent_runs']==raw['llm_calls']==0,'IM_SQL_MEMBER_HISTORY_JOIN')
    want=dict(scope=[target,computer,scene.room,OWNER],claims=[x['id'] for x in q],anchor=[rid,db[-1]['sequence']])
    state=wait(lambda: s if (s:=worker_state(d,cid))==want else None,'DURABLE_WORKSPACE_JOIN',8)
    need(scene.model()==dict(requests=len(q),accepted=len(q),rejected=0),'LOCAL_MODEL_COUNTS')
    pin=d.exec(cid,PY,'-IB','-c',"import hashlib; f=open('/opt/weyai-de/running/active/deepseek-harness-sdk-runtime-linux-x64','rb'); print(hashlib.file_digest(f,'sha256').hexdigest())").decode().strip()
    need(pin=='ad35d8d764002adb6812cfb5e97aa55abf887ada0ea7ca9156ff1cbb2d1ed7a8','LIVE_DSH_IMAGE_PIN')
    return dict(history=history,postgres=db,workspace=state,dsh_sha256=pin,model=scene.model())


def scenario(d, scene, tmp, image, proof):
    from employees import Employees
    from runtime_gate import RuntimeGate
    from store import Problem, canon, digest
    from tenant_delivery import Delivery
    from docker_target import DockerTarget
    from member_entry import entry
    import live_web

    need(DockerTarget and d.image(image), 'PRODUCT_TARGET_REQUIRED')
    store=Employees(tmp/'tenant.sqlite'); delivery=Delivery(store); gate=RuntimeGate(delivery)
    host=d.name('host')
    store.provision(A,'隔离 Docker 验收', W, ACTOR)
    store.resource(A,'owner',OWNER,'普通成员 A-backup')
    store.resource(A,'host',host,'本轮 Docker Desktop')
    store.grant(A,'read-only','viewer')
    try: delivery.register_docker_host('read-only',A,host,CTX,d.id)
    except Problem as e: need((e.status,e.code)==(403,'FORBIDDEN'),'HOST_SCOPE_GUARD')
    else: raise RuntimeError('UNPROTECTED_HOST_ENROLLMENT')
    delivery.register_docker_host(ACTOR,A,host,CTX,d.id)
    need(sql(store)['hosts']==[[A,host,CTX,d.id]],'DOCKER_HOST_SQL')
    instance='inst-'+digest(canon([A,EMP,store.path.resolve().as_uri()]).encode())[:32]
    target=dict(tenant=A,workspace=W,employee=EMP,host=host,instance=instance)
    d.instance_labels = {PREFIX+k:target[k] for k in ('tenant','employee','instance')}
    relay=scene.bridge(); boot=d.volume('boot','boot')
    pair=scene.pair(); computer=pair['computer']; proof['prepaired']=device(scene,computer)
    need(proof['prepaired']['device']['daemon_version'] is None and scene.model()==dict(requests=0,accepted=0,rejected=0), 'PRESTART_BASELINE')
    profile=dict(name='合成金额核对助手',owner=OWNER,host=host,soul='只汇总给出的合成金额。',agent='',memory='',rules='',groups=[],skills=[],plugins=[])
    peer=native_peer(scene)
    proof['member_entry']={};proof['browser']=[]
    try:
        with entry(peer,proof['member_entry']) as member, server(store,proof) as (origin,grant):
            browser=Browser(tmp,dict(origin=origin,grant=grant,actor=ACTOR,org=A,workspace=W,emp=EMP,
                profile=profile,im=member.origin,room=scene.room,member_cookie=member.cookie,index_sha=proof['member_entry']['index_sha256']),
                proof['browser'], d.proc_env)
            try:
                frozen=browser.get('frozen',45); pin=frozen['digest']; need(re.fullmatch(HEX,pin),'BROWSER_DIGEST')
                pre=sql(store); need(pre['frozen']==[[A,EMP,1,pin,ACTOR]] and not any(pre[k] for k in ('jobs','entries','starts','binding')), 'PRE_APPROVAL_SQL')
                cfg=json.loads(store.candidate(ACTOR,A,EMP,pin));need(cfg['profile']==profile and cfg['workspace']==W and cfg['employee']==EMP,'FROZEN_CANDIDATE_SCOPE')
                public=delivery._sign(A,'enroll')['public'];need(re.fullmatch(HEX,public),'SIGNER_PIN')
                private=dict(target=target,revision=1,digest=pin,public=public,computer=computer,room=scene.room,
                             device_token=pair.pop('device_token'),im_base='http://127.0.0.1:18443',model_base='http://127.0.0.1:18444/v1')
                helper=d.create('boot-writer', RELAY, ['-i',*d.mount(boot,'/boot'),'--entrypoint',PY], ['-IB','-c',BOOT_WRITER])
                try: proof['boot_permissions']=json.loads(d.raw('start','-ai',helper,data=canon(private).encode(),timeout=15))
                finally: del private; d.remove(helper)
                binding=target|dict(revision=1,digest=pin,context=CTX,engine_id=d.id,image_id=image,relay_id=relay,boot_volume=boot)
                d.reserve_product(binding)
                approval=delivery.authorize_docker(ACTOR,A,EMP,pin,image,relay,boot)
                need(approval==dict(target=target,authorized=pin,revision=1,public=public),'PRODUCT_AUTH_RECEIPT')
                gate.prepare(ACTOR,A,EMP,pin,computer,scene.room,member.origin+'/')
                prepared=sql(store); need(prepared['entries']==[[A,EMP,pin,computer,scene.room,member.origin+'/']] and
                    prepared['jobs']==[[A,EMP,1,pin,'authorized']] and not prepared['starts'] and prepared['binding']==[binding], 'OPERATOR_AUTH_SQL')
                proof['authorized']=prepared; browser.send({'op':'authorized'})
                started=browser.get('online',100); dock=started['detail']['docker']; old=dock['container_id']; vol=dock['state_volume']
                proof['initial_worker']=record_launch(d,old,vol,image,relay,boot,target)
                proof['initial_heartbeat']=wait(lambda:device(scene,computer,ever=True,after=proof['prepaired']['db_now']),'FIRST_REAL_HEARTBEAT',35)
                need(proof['initial_heartbeat']['assignment']==proof['prepaired']['assignment'],'INITIAL_ASSIGNMENT_DRIFT')
                browser.send({'op':'native'}); ready=browser.get('member_ready',45)
                need(peer.ws_open_count>=1 or wait(lambda:peer.ws_open_count,'MEMBER_WS',8),'MEMBER_WS')
                actual=ready['assets']; frozen_assets=live_web._assets()
                need(all(hashlib.sha256(frozen_assets[k.lstrip('/') or 'index.html']).hexdigest()==v for k,v in actual.items()),'ORIGINAL_WEB_BYTES')
                q,a=QUESTIONS[0]; peer.arm(q); browser.send(dict(op='turn',question=q,answer=a))
                quotes=browser.get('turn',110)['quotes'];need(len(quotes)==1 and peer.sends==[(202,quotes[0]['id'])], 'FIRST_MEMBER_SEND')
                proof['first']=reconcile(d,scene,old,quotes,target,computer)
                before=device(scene,computer,ever=True); need(before,'PRE_REPLACE_NATIVE_DEVICE')
                with old_lifecycle(d,old) as events:
                    browser.send(dict(op='replace',id=old))
                    replaced=browser.get('replaced',110); new=replaced['receipt']['container_id']
                    proof['old_container_events']=events()
                need(new!=old and replaced['detail']['docker']['state_volume']==vol,'REPLACE_ID_OR_VOLUME_DRIFT')
                proof['replacement_worker']=record_launch(d,new,vol,image,relay,boot,target)
                need(d.inspect(old,optional=True) is None,'OLD_CONTAINER_NOT_REMOVED')
                proof['old_container_removed']=True
                # Product replacement acknowledges only after inspecting the old
                # container exited, removing it, then verifying its exact ID absent.
                e=proof['old_container_events']
                need([x[0] for x in e]==['stop','destroy'] and e[0][1]<e[1][1],'OLD_STOP_DESTROY_EVENTS')
                proof['replacement_heartbeat']=wait(lambda:device(scene,computer,ever=True,after=before['db_now']),'REPLACEMENT_REAL_HEARTBEAT',40)
                need(proof['replacement_heartbeat']['assignment']==before['assignment'] and
                     worker_state(d,new)==proof['first']['workspace'] and scene.im_json('history',OWNER,scene.room)==proof['first']['history'], 'REPLACED_IDENTITY_WORKSPACE_HISTORY')
                browser.send({'op':'check'}); browser.get('replacement_online',35)
                q,a=QUESTIONS[1]; peer.arm(q); browser.send(dict(op='turn',question=q,answer=a))
                quotes=browser.get('turn',110)['quotes'];need(len(quotes)==2 and peer.sends==[(202,x['id']) for x in quotes],'EXACT_TWO_MEMBER_SENDS')
                proof['final']=reconcile(d,scene,new,quotes,target,computer)
                b=browser.get('result',20); need(b['stage']=='done' and b['profile_removed'] and b['denied']==0,'BROWSER_COMPLETE')
                proof['final_sql']=final=sql(store)
                need(final['replacements']==[[A,EMP,pin,old,ACTOR,'replaced',new]] and final['entries']==prepared['entries'] and
                     final['starts']==[[A,EMP,pin,ACTOR,'start_requested']] and final['jobs']==[[A,EMP,1,pin,'config_installed']], 'FINAL_CONTROL_SQL')
            finally:
                browser.close()
    except Exception:
        try: failure_readback(d,scene,store,proof)
        except Exception as diagnostic: proof['failure_readback_error']=code(diagnostic)
        raise
    finally:
        peer.close()
        proof['remaining_member_ws']=len(peer.sockets)
        need(not peer.sockets and not peer.processes,'MEMBER_WS_NOT_CLOSED')


def execute(args):
    scratch=Path(os.environ['LOCALAPPDATA'])/'hermes/cache/scratch'
    scratch.mkdir(parents=True,exist_ok=True)
    proof={'mode':'scene-only' if args.scene_only else 'docker-employee-flow','stage':'engine','status':'FAIL','external_calls':0}
    d=None
    try:
        d=Engine();proof.update(run=d.run_id, engine=d.id, context=CTX)
        with TemporaryDirectory(prefix=d.run_id+'-',dir=scratch) as raw:
            tmp=Path(raw)
            try:
                proof['stage']='native_im'; scene=Scene(d,tmp); proof['native_im']=dict(container=scene.im,health=scene.health,anonymous=scene.im_json('public-probe'))
                if args.scene_only:
                    d.instance_labels={PREFIX+k:v for k,v in [('tenant',A),('employee',EMP),('instance','inst-'+d.run_id.removeprefix('weyde-qa-'))]}
                    proof['relay']=scene.bridge();pair=scene.pair();proof['prepaired']=device(scene,pair['computer']);del pair
                    proof['model']=scene.model();proof['room']=scene.room
                    peer=native_peer(scene)
                    try:
                        ready=peer.handle({'action':'ws_open','sid':'f'*32});need(ready=={'status':101},'NATIVE_WS_OPEN');proof['native_ws']=ready
                        proof['native_member_history']=scene.im_json('history',OWNER,scene.room)
                    finally:peer.close()
                    proof['status']='PASS_SCENE_ONLY'
                else:
                    proof['stage']='product'; scenario(d,scene,tmp,args.image_id,proof)
                    proof['status']='PASS_DOCKER_EMPLOYEE_FLOW'
                proof['stage']='done'
            finally:
                proof['cleanup']=d.cleanup()
                need(proof['cleanup']['shared_unchanged'] and proof['cleanup']['shared_volume_ids_unchanged'] and
                     not proof['cleanup']['remaining_labeled'] and not proof['cleanup']['cleanup_failures'], 'DOCKER_CLEANUP_OR_SHARED_CHANGE')
    except Exception as exc:
        proof['error']=code(exc);proof['status']='FAIL';proof['sites']=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(exc.__traceback__)[-6:]]
    return proof


def main():
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True);mode.add_argument('--image-id');mode.add_argument('--scene-only',action='store_true')
    p.add_argument('--evidence',required=True, type=Path)
    args=p.parse_args()
    if args.image_id: need(re.fullmatch('sha256:'+HEX,args.image_id),'EXACT_LOCAL_IMAGE_ID_REQUIRED')
    # Exclusive output prevents destroying a prior receipt; never store private frames.
    with args.evidence.open('x',encoding='utf8') as f:
        proof=execute(args);json.dump(proof,f,ensure_ascii=False,indent=2);f.write('\n')
    print(json.dumps({k:proof[k] for k in ('status','stage','run','error','sites') if k in proof},ensure_ascii=True))
    return 0 if proof['status'].startswith('PASS_') else 1


if __name__=='__main__':
    raise SystemExit(main())
