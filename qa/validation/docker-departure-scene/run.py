"""One gated, isolated Docker operator departure preflight (no retirement)."""
import argparse
from datetime import datetime, timezone
import inspect
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import traceback

from observe import (resource_manifest_digest, ACTOR, EMPTY_MODEL, HEX32, HEX64, OWNER, PAIR_ACTOR, SIBLING, TARGET, VIEWER,
                     WORKSPACE, canon, control, exact_snapshot, need, sha, unchanged, volume_facts, worker_facts)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CONTROL = ROOT/'de-server/tenant'
IM_FIXTURE = HERE.parent/'docker-unpaired-flow'
PRIOR = HERE.parent/'docker-employee-flow'
MANIFEST = ROOT/'deploy/docker-employee/pair-candidate.json'
IMAGE = 'sha256:ce69b6c53a201dca50d4667070a5abe03053ec7687963c4945b81c57c88c94db'
LEDGER = HERE/'ledger.jsonl'
GATE = 'docker-departure.operator-preflight.v1'


def now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def append(row):
    # One short O_APPEND write. A torn/interrupted record is not a verdict.
    data = (canon(dict(row, at=now()))+'\n').encode()
    with LEDGER.open('ab',buffering=0) as f:
        need(f.write(data)==len(data),'LEDGER_SHORT_WRITE')
        os.fsync(f.fileno())


def write_new(path, value):
    with path.open('xb') as f:
        f.write((canon(value)+'\n').encode()); f.flush(); os.fsync(f.fileno())


def error(exc):
    # Do not publish Docker stderr, subprocess argv, tokens, or traceback text.
    value = getattr(exc,'code',str(exc))
    return value if type(value) is str and __import__('re').fullmatch('[A-Z0-9_]{3,100}',value) else type(exc).__name__


def rel(path):
    return path.relative_to(ROOT).as_posix()


def input_pins():
    paths = [HERE/'run.py', HERE/'observe.py', MANIFEST, IM_FIXTURE/'unpaired_scene.py', PRIOR/'isolated.py', PRIOR/'scene.py',
             ROOT/'deploy/docker-lab/im/host.ts', ROOT/'de-im/patches/employee-targeted-pair.patch',
             ROOT/'de-im/migrations/employee-targeted-pair.sql', ROOT/'de-server/release/tenant_signer.mjs']
    return {rel(p):sha(p.read_bytes()) for p in sorted({*paths,*CONTROL.glob('*.py')})}


def load_runtime():
    sys.path[:0] = [str(CONTROL),str(IM_FIXTURE)]
    from docker_target import DockerTarget
    from employees import Employees
    from runtime_gate import RuntimeGate
    from tenant_departure import DepartureControl
    from tenant_delivery import Delivery
    from store import Problem
    from unpaired_scene import CTX, Engine, IM, PIN, PREFIX, RELAY, UnpairedScene, wait
    return (DockerTarget, Employees, RuntimeGate, DepartureControl, Delivery, Problem, CTX, Engine, IM, PIN, PREFIX, RELAY, UnpairedScene, wait)


def engine_class(base, prefix, relay_image, wait):
    class DepartureEngine(base):
        def inventory(self):
            # Only identity/state/started-at on shared containers; omit health,
            # labels, config and every other field from the common engine view.
            for _ in range(3):
                ids=self.raw('container','ls','-aq','--no-trunc').decode().split()
                if not ids:
                    return {}
                try:
                    raw=self.raw('container','inspect','--format','{{.Id}} {{.State.Status}} {{.State.StartedAt}}',*ids)
                except RuntimeError:
                    continue
                facts={row[0]:row[1:] for row in (line.split() for line in raw.decode().splitlines())}
                if set(facts)==set(ids):
                    return facts
            raise RuntimeError('DOCKER_INVENTORY_RACE')

        def reserve_product(self, binding):
            super().reserve_product(binding)
            for role in ('worker','helper'):
                self.product_labels[role][prefix+'image']='employee-pair-v1'
            self.product_labels['pair-helper'] = self.product_labels['helper'] | {prefix+'role':'pair-helper'}

        def collect_product(self):
            if self.product_names:
                scope = [p for k,v in self.instance_labels.items() for p in ('--filter',f'label={k}={v}')]
                for cid in self.raw('container','ls','-aq','--no-trunc',*scope).decode().split():
                    if cid not in self.containers and cid not in self.old:
                        rec = self.inspect(cid,optional=True)
                        if rec and rec['labels'].get(prefix+'role')=='pair-helper':
                            need(rec['labels']==self.product_labels['pair-helper'] and rec['image']==IMAGE,'PAIR_HELPER_NOT_OWNED')
                            self.containers[cid] = rec['labels']
            super().collect_product()

        def create(self,suffix,image,args,command,**kw):
            # All newly created scene containers bypass image healthcheck/log capture.
            args = list(args)
            for key,value in (('--log-driver','none'),('--no-healthcheck',None)):
                if key not in args:
                    args += [key] + ([value] if value else [])
            return super().create(suffix,image,args,command,**kw)

    class NoMemberCalls:
        def member_call(self,*args,**kw):
            raise RuntimeError('NO_BROWSER_OR_MEMBER_TRANSPORT')

        member_transport = member_call

        def bridge(self):
            if self.peer is None:
                d=self.docker
                self.peer=d.create('relay',relay_image,['--user','65534:65534','--stop-signal','SIGINT',
                    '--memory','128m','--pids-limit','64',*d.mount(self.wire,'/run/imwire',True),
                    '--entrypoint','/usr/bin/python3'],['-IB','/opt/wey-lab/sidecar.py'],role='relay')
                d.raw('start',self.peer)
                wait(lambda: d.exec(self.peer,'/usr/bin/python3','-IB','/opt/wey-lab/health.py','relay',optional=True) is not None,
                     'RELAY_NOT_READY',25)
            return self.peer
    return DepartureEngine, NoMemberCalls


def admit(d, ctx, im, relay):
    m = json.loads(MANIFEST.read_bytes())
    need(m.get('state') in ('smoke_passed','verified') and m.get('engine_id')==d.id and m.get('context')==ctx and
         m.get('platform')=='linux/amd64' and m.get('image_version')=='employee-pair-v1' and m.get('image_id')==IMAGE,
         'IMAGE_MANIFEST_NOT_EXACT')
    for image in (IMAGE,im,relay):
        d.image(image)
    fmt = '[{{json (index .Config.Labels "com.weyai.de.image")}},{{json .Config.Entrypoint}},{{json (index .Config "ExposedPorts")}}]'
    mark, entry, ports = json.loads(d.raw('image','inspect','--format',fmt,IMAGE))
    need(mark=='employee-pair-v1' and entry==['/usr/bin/python3','-IB','/opt/weyai-de/employee/seat.py'] and not ports,
         'TARGETED_IMAGE_METADATA')


def provision(d,s,boot,grant,fields):
    # Only generated test sessions, via anonymous stdin to the exact offline helper.
    script = """const m=JSON.parse(require('node:fs').readFileSync('/state/app/sessions.json','utf8'));
const v={manage_session:m['test-owner'],member_session:m['A-backup']};
if(!Object.values(v).every(x=>typeof x==='string'&&/^[A-Za-z0-9_-]{43}$/.test(x))||v.manage_session===v.member_session)process.exit(3);
process.stdout.write(JSON.stringify(v));"""
    d.check_volume(boot); d.check_volume(grant)
    need(d.check_container(s.im),'PRIVATE_IM_CONTAINER')
    v = json.loads(d.raw('exec','--user','11001:11001',s.im,'/usr/bin/node','-e',script))
    need(set(v)=={'manage_session','member_session'},'SYNTHETIC_SESSION_SHAPE')
    frame = canon(fields|v).encode(); del v
    cid = d.create('provision-pair',IMAGE,['-i','--user','0:0',*d.mount(boot,'/boot-data',True),*d.mount(grant,'/pair-grant')],
                   ['provision-pair'],labels=d.labels()|{'com.weyai.de.image':'employee-pair-v1'})
    try:
        need(json.loads(d.raw('start','-ai',cid,data=frame,timeout=25))=={'provisioned':True},'PAIR_GRANT_PROVISION')
        need(d.raw('wait',cid,timeout=8).strip()==b'0','PAIR_PROVISION_EXIT')
    finally:
        del frame
        d.remove(cid)


def prepare_employee(s,d,store,delivery,gate,ctx,prefix,relay_image,wait,checkpoint,evidence):
    org, host = d.name('org'),d.name('host')
    initial = s.start_empty({})
    setup = evidence['setup'] = dict(native_before=initial,org=org,host=host)
    store.provision(org,'Synthetic departure preflight',WORKSPACE,ACTOR)
    store.grant(org,VIEWER,'viewer')
    foreign = d.name('foreign')
    store.provision(foreign,'Synthetic foreign scope','fixture-foreign','departure-qa-outsider')
    store.resource(org,'owner',OWNER,'Synthetic room owner')
    store.resource(org,'host',host,'Private local Docker')
    draft_host = d.name('draft-host')
    store.resource(org,'host',draft_host,'Uninstalled draft host')
    delivery.register_docker_host(ACTOR,org,host,ctx,d.id)
    profile = dict(name='Synthetic employee',owner=OWNER,host=host,soul='Bounded preflight fixture only.',agent='',memory='',rules='',groups=[],skills=[],plugins=[])
    need(store.save(ACTOR,org,TARGET,0,profile)=={'revision':1},'SEED_TARGET_DRAFT')
    need(store.save(ACTOR,org,SIBLING,0,profile|{'name':'Synthetic sibling'})=={'revision':1},'SEED_SIBLING_DRAFT')
    rev, pin = 1,store.freeze(ACTOR,org,TARGET,1)['digest']
    keys = delivery.docker.seat_info(ACTOR,org,TARGET,pin)
    t, public = keys['target'],keys['public']
    need(keys==dict(target=t,revision=rev,digest=pin,public=public) and set(t)=={'tenant','workspace','employee','host','instance'} and
         [t[k] for k in ('tenant','workspace','employee','host')]==[org,WORKSPACE,TARGET,host] and HEX64(pin) and HEX64(public),'SETUP_TARGET_IDENTITY')
    d.instance_labels={prefix+k:t[k] for k in ('tenant','employee','instance')}
    relay=s.bridge(); boot=d.volume('boot','boot'); grant=d.volume('pair','pair')
    binding=t|dict(revision=rev,digest=pin,context=ctx,engine_id=d.id,image_id=IMAGE,relay_id=relay,boot_volume=boot,pair_volume=grant,pair_owner=OWNER)
    setup['binding']=binding
    d.reserve_product(binding)
    provision(d,s,boot,grant,keys|dict(owner=OWNER,im_base='http://127.0.0.1:18443',model_base='http://127.0.0.1:18444/v1'))
    approval=delivery.authorize_docker(ACTOR,org,TARGET,pin,IMAGE,relay,boot,pair_volume=grant)
    need(approval==dict(target=t,revision=rev,authorized=pin,public=public),'SETUP_TARGET_APPROVAL')
    # Origin is stored as a locator only. No browser, member listener, or HTTP to DE-Server.
    origin='http://127.0.0.1:18443/'
    gate.pairing.allow(ACTOR,org,TARGET,pin,origin)
    need(not s.wire_events() and s.model()==EMPTY_MODEL,'SETUP_PREMATURE_WIRE')
    checkpoint('SETUP_PAIR_DISPATCH',{'org':org,'employee':TARGET,'digest':pin})
    need(gate.pairing.run(ACTOR,org,TARGET,pin)==dict(state='prepared',digest=pin),'SETUP_PAIR_NOT_VERIFIED')
    installed=delivery.deploy(ACTOR,org,TARGET,pin,require_fresh=True)
    setup['install_receipt']=installed
    need(gate.activate(ACTOR,org,TARGET,seen=pin)==dict(state='start_requested',digest=pin),'SETUP_ACTIVATION_NOT_REQUESTED')
    d.collect_product()
    private = d.raw('container','inspect','--format','{{.Id}}',d.product_names['worker']).decode().strip()
    need(HEX64(private) and private in d.containers,'SETUP_SCOPED_WORKER_NOT_ADOPTED')
    def pulse():
        native=s.snapshot()
        rows=native['devices']
        if (len(rows)==1 and rows[0]['last_seen_at'] and rows[0]['last_seen_at']>initial['db_now'] and
            rows[0]['daemon_version']=='weyai-tenant/1' and ['/api/computers/heartbeat',200] in s.wire_events()):
            return native
        return None
    wait(pulse,'SETUP_FIRST_HEARTBEAT_NOT_CONFIRMED',55)
    wait(lambda: d.raw('exec','--user','65534:65534',private,'/usr/bin/python3','-IBc',
                       "import os,stat;s=os.lstat('/state/worker/online.sock');raise SystemExit(0 if stat.S_ISSOCK(s.st_mode) and s.st_uid==os.geteuid()==65534 and stat.S_IMODE(s.st_mode)==0o600 else 1)",optional=True) is not None,
         'SETUP_ONLINE_SOCKET_NOT_CONFIRMED',8)
    # Leave a genuinely different editable revision without changing applied bytes.
    need(store.save(ACTOR,org,TARGET,rev,profile|{'name':'Uninstalled draft','host':draft_host})=={'revision':2},'SETUP_DRAFT_NOT_DISTINCT')

    def readback(step):
        r = d.check_container(relay)
        need(r and r['running'] and r['network']=='none' and not r['ports'] and r['image']==relay_image,'RELAY_NOT_PRIVATE')
        return dict(server=control(store.path),worker=worker_facts(d,private),
                    relay={k:r[k] for k in ('id','image','running','network','started_at')},
                    volumes=volume_facts(d,binding,relay_image,step), im=s.snapshot(),wire=s.wire_events(),model=s.model())

    before=evidence['before']=readback('before')
    expected=verify_before(before,initial,installed,binding,keys,profile,private,d.product_names,origin)
    evidence['expected']=expected
    # Persist BEFORE separately before invoking either public entry. On crash this is
    # the last accepted baseline, not evidence that an observer completed.
    write_new(evidence['dir']/'before.json',dict(before=before,expected=expected))
    checkpoint('BEFORE_PREFLIGHT',{'expected':expected,'control_counts':before['server']['counts']})
    return org, before, expected, readback


def exercise(s,d,store,delivery,departure,gate,problem,ctx,prefix,relay_image,wait,checkpoint,evidence):
    org,before,expected,readback=prepare_employee(s,d,store,delivery,gate,ctx,prefix,relay_image,wait,checkpoint,evidence)
    evidence['entrypoints'] = entries = {}

    def one(name, fn):
        # Capture both exit and independent readback even if the entry fails. Stop
        # the whole run at that result; don't call further entries on changed state.
        observation = entries[name] = {}
        checkpoint('ENTRY_ARMED',{'entry':name})
        try:
            fn(observation)
        except (Exception,KeyboardInterrupt) as exc:
            observation['error']=error(exc)
            raise
        finally:
            try:
                post = observation['after'] = readback(name)
            except Exception as exc:
                observation['readback_error']=error(exc)
                raise
            finally:
                write_new(evidence['dir']/f'{name}.json',observation)
                checkpoint('ENTRY_READBACK',dict(entry=name,exit=observation.get('exit'),
                     readback_error=observation.get('readback_error'),control_counts=observation.get('after',{}).get('server',{}).get('counts')))
            unchanged(before,post)
        checkpoint('ENTRY_PASS',{'entry':name})

    def viewer(observation):
        try:
            departure.docker_snapshot(VIEWER,org,TARGET)
        except problem as exc:
            observation.update(exit=0,problem=error(exc),status=exc.status)
            need((exc.status,exc.code)==(403,'FORBIDDEN'),'VIEWER_WRONG_REFUSAL')
        else:
            observation.update(exit=1); raise RuntimeError('VIEWER_DISCLOSED_SNAPSHOT')

    def outsider(observation):
        try:
            departure.docker_snapshot('departure-qa-outsider',org,TARGET)
        except problem as exc:
            observation.update(exit=0,problem=error(exc),status=exc.status)
            need((exc.status,exc.code)==(404,'NOT_FOUND'),'FOREIGN_WRONG_REFUSAL')
        else:
            observation.update(exit=1); raise RuntimeError('FOREIGN_DISCLOSED_SNAPSHOT')

    def api(observation):
        try:
            result=departure.docker_snapshot(ACTOR,org,TARGET)
        except problem as exc:
            observation.update(exit=1,problem=error(exc),status=exc.status); raise
        observation.update(exit=0,result=result)
        exact_snapshot(expected,result)

    def cli(observation):
        command=[sys.executable,'-B',str(CONTROL/'manage.py'),'--db',str(store.path),'inspect-docker-departure',org,TARGET]
        proc=subprocess.run(command,cwd=ROOT,env=d.proc_env,stdin=subprocess.DEVNULL,capture_output=True,timeout=115)
        observation['exit']=proc.returncode
        if proc.returncode:
            code=proc.stderr.decode(errors='replace').strip()
            observation['problem']=error(RuntimeError(code))
        need(proc.returncode==0 and not proc.stderr and len(proc.stdout)<8192,'PUBLIC_CLI_EXIT_OR_WIRE')
        def unique(pairs):
            v = dict(pairs); need(len(v)==len(pairs),'DUPLICATE_CLI_JSON_FIELD'); return v
        result=json.loads(proc.stdout,object_pairs_hook=unique); observation['result']=result
        exact_snapshot(expected,result)

    for name, fn in (('operator-cli',cli),('operator-callable',api),('viewer-denied',viewer),('foreign-denied',outsider)):
        one(name,fn)


def verify_before(pre, empty, installed, b, keys, profile, cid, names, origin):
    n, v, w = pre['im'],pre['volumes'],pre['worker']
    org=b['tenant']; t=keys['target']; rev=b['revision']; pin=b['digest']
    deployment=dict(t,revision=rev,digest=pin)
    f = pre['server']['facts']; c = pre['server']['counts']
    need(c==dict(tenants=2,roles=3,directory=3,employees=2,candidates=1,profile_targets=1,profile_jobs=1,runtime_entries=1,
                 runtime_starts=1,docker_hosts=1,docker_seats=1,docker_pair_grants=1,pair_intents=1,docker_replacements=0,departures=0,docker_departure_requests=0),
         'SETUP_CONTROL_COUNTS')
    need(sorted((e[1],e[2]) for e in f['employees'])==[(SIBLING,1),(TARGET,2)] and
         [org,ACTOR,'admin'] in f['roles'] and [org,VIEWER,'viewer'] in f['roles'] and
         f['candidates']==[[org,TARGET,rev,pin,ACTOR]],'SETUP_OPERATOR_DRAFT_ROLES')
    need(f['docker_hosts']==[[org,b['host'],b['context'],b['engine_id']]] and f['docker_seats']==[[org,TARGET,canon(b)]] and
         f['docker_pair_grants']==[[org,TARGET,b['engine_id'],b['pair_volume']]] and
         f['profile_targets']==[[org,TARGET,canon(t),keys['public'],'docker:'+t['instance']]],'SETUP_CONTROL_REGISTRATIONS')
    need(f['profile_jobs']==[[org,TARGET,rev,pin,'config_installed',canon(installed)]] and
         f['runtime_starts'][0][:4]==[org,TARGET,pin,ACTOR] and HEX32(f['runtime_starts'][0][4]) and
         f['runtime_starts'][0][5]=='start_requested','SETUP_CONTROL_INSTALL_OR_START')
    need(len(n['native_ledger'])==len(n['rooms'])==len(n['devices'])==1 and not n['prior_placements'] and not n['messages'] and
         not n['native_model_calls'] and n['workspace_no_pair_codes'] is True and pre['model']==EMPTY_MODEL,'SETUP_NATIVE_COUNTS')
    led, room, dev = n['native_ledger'][0],n['rooms'][0],n['devices'][0]
    computer=dev['id']; rid=led['request_id']; room_id=room['id']; deployment.update(computer=computer,room=room_id)
    need(HEX32(rid) and led==dict(company_id=WORKSPACE,employee_id=TARGET,owner_id=OWNER,actor_id=PAIR_ACTOR,host=t['host'],
        instance=t['instance'],computer_id=computer,request_id=rid,created_at=led['created_at']) and
        room==dict(id=room_id,company_id=WORKSPACE,kind='direct',members=sorted([OWNER,TARGET])), 'SETUP_NATIVE_PAIR_ROOM')
    aim=n['employees'][TARGET]
    need(aim['company_id']==WORKSPACE and aim['computer_id']==computer and aim['engine']=='claude' and not aim['has_provider'] and
         aim['departed_at'] is None and aim['runtime_assignment_id'] and aim['runtime_assignment_id']!=empty['employees'][TARGET]['runtime_assignment_id'] and
         n['employees'][SIBLING]==empty['employees'][SIBLING] and n['sibling_fingerprint']==empty['sibling_fingerprint'],'SETUP_NATIVE_PLACEMENT')
    need(dev['company_id']==WORKSPACE and dev['owner_user_id']==OWNER and dev['name']=='de-seat-'+sha(t['instance'].encode()) and
         dev['kind']=='local' and dev['available_engines']==['claude'] and dev['credential_present'] and dev['no_pair_code'] and
         dev['status']=='online' and dev['revoked_at'] is None and dev['daemon_version']=='weyai-tenant/1' and
         dev['last_seen_at']>empty['db_now'],'SETUP_HEARTBEAT_IDENTITY')
    need(f['runtime_entries']==[[org,TARGET,pin,computer,room_id,origin]] and
         f['pair_intents']==[[org,TARGET,pin,rev,canon(t),OWNER,origin,'verified',rid,ACTOR]],'SETUP_CONTROL_PAIR_JOIN')
    writes=[e for e in pre['wire'] if e!=['/api/computers/heartbeat',200]]
    expected_writes=[[f'/api/de/employees/{TARGET}/pair',201],['/api/conversations/direct',201]]
    need(writes==expected_writes and pre['wire'][:2]==expected_writes and len(pre['wire'])>=3,'SETUP_SINGLE_PAIR_AND_HEARTBEAT')
    vr, vc = v['roles'],v['content']
    need(set(vr)=={'boot','pair','signed','control','state'} and len({x['volume']['Name'] for x in vr.values()})==5 and
         {k:x['users'] for k,x in vr.items()}=={'boot':[cid],'signed':[cid],'state':[cid],'control':[cid],'pair':[]}, 'SETUP_VOLUME_USERS')
    need(w['id']==cid and w['image']==IMAGE and w['network']=='container:'+b['relay_id'] and w['mounts']=={
         '/boot-data':[b['boot_volume'],False],'/signed':[names['signed'],False],'/state':[names['state'],True],'/control':[names['control'],True]},
         'SETUP_WORKER_MOUNTS')
    scope=dict(target=t,revision=rev,digest=pin)
    need(vc['boot']==keys|dict(computer=computer,room=room_id,credential_present=True) and
         vc['pair']==scope|dict(format='de-paired/1',owner=OWNER,request_id=rid,computer=computer,room=room_id) and
         {k:set(x) for k,x in vc['leaves'].items()}=={'boot':{'boot.json'},'pair':{'approval.json','sessions.json','attempt.json','done.json'},
         'signed':{'profiles'},'state':{'worker'},'control':{'lifecycle.json','consumed.json'}},'SETUP_BOOT_GRANT_OR_CONTROL_FILES')
    g=w['generation']; r=pre['relay']
    need(vc['journal']==dict(binding=scope,phase='requested',generation=g,relay_at=r['started_at'],container_id=cid,
         started_at=w['started_at'],old_id=None) and vc['used']==dict(container_id=cid,generation=g) and
         vc['workspace']['scope']==[t,computer,room_id,OWNER] and not vc['workspace']['anchor'] and not vc['workspace']['claims'],
         'SETUP_CONSUMED_ACTIVATION_OR_WORKSPACE')
    signed=vc['signed']; files=signed['files']; resource_hash=sha(canon({k:profile[k] for k in ('owner','host','groups','skills','plugins')}).encode())
    need(signed['id']==1 and signed['registration']==keys and signed['active']==pin and files['onboarding-config.json']==pin and
         {k:val for k,val in files.items() if k not in ('release.json','signature.hex')}==installed['files'] and
         files['release.json']==installed['release_sha256'] and files['resources.json']==resource_hash,'SETUP_SIGNED_RELEASE_MISMATCH')
    return dict(deployment=deployment,container_id=cid,image_id=IMAGE,resources_sha256=resource_manifest_digest(pre,b,installed),generation=g)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--reviewed-target-sha256', required=True, help='SHA256 of the parent-approved docker_target.py')
    args=ap.parse_args(); reviewed=args.reviewed_target_sha256
    need(os.name=='nt' and bool(HEX64(reviewed)),'WINDOWS_REVIEWED_TARGET_REQUIRED')
    pins=input_pins()
    need(pins['de-server/tenant/docker_target.py']==reviewed,'REVIEWED_TARGET_MISMATCH')
    (adapter,employees,runtime,departure,delivery,problem,ctx,base,im,pin,prefix,relay_image,scene,wait)=load_runtime()
    need(callable(getattr(adapter,'departure_snapshot',None)) and callable(getattr(departure,'docker_snapshot',None)) and
         'pair_volume' in inspect.signature(delivery.authorize_docker).parameters,'PUBLIC_CONTROL_OR_TARGET_NOT_READY')
    need(shutil.which('node') and shutil.which('git'),'SETUP_TOOLS_NOT_FOUND')
    scratch=Path(os.environ['LOCALAPPDATA']).resolve()/'hermes/cache/scratch'
    need(scratch.is_dir() and scratch.resolve()==scratch,'HERMES_SCRATCH_REQUIRED')
    engine, no_member_calls=engine_class(base,prefix,relay_image,wait)
    class PrivateScene(no_member_calls,scene):
        pass
    d=engine()
    admit(d,ctx,im,relay_image)
    # One claim per reviewed target/image, not per random tenant. No claims for
    # partial admission, and cosmetic fixture edits cannot silently permit a retry.
    run=sha(canon([GATE,IMAGE,reviewed]).encode())
    folder=HERE/'runs'/run
    folder.mkdir(parents=True,exist_ok=False)
    header=dict(gate=GATE,run=run,context=ctx,engine=d.id,docker_run=d.run_id,images=dict(employee=IMAGE,im=im,relay=relay_image),
                im_upstream_commit=pin,inputs_sha256=pins,artifact=rel(folder/'result.json'))
    proof=dict(header,dir=folder)
    def checkpoint(stage, data):
        append(dict(gate=GATE,run=run,stage=stage,**data))
    append(dict(header,stage='STARTED',exit=None))
    outcome, cleanup_error, failure, tmp_path = 'FAIL',None,None,None
    try:
        with TemporaryDirectory(prefix=d.run_id+'-',dir=scratch) as p:
            tmp_path=Path(p)
            checkpoint('SETUP_STARTED',{})
            try:
                native=PrivateScene(d,tmp_path,proof.setdefault('fixture',{}))
                store=employees(tmp_path/'private-tenant.sqlite'); dl=delivery(store)
                exercise(native,d,store,dl,departure(dl),runtime(dl),problem,ctx,prefix,relay_image,wait,checkpoint,proof)
                need(input_pins()==pins,'SOURCE_CHANGED_DURING_RUN')
                outcome='PASS_PREFLIGHT_ONLY'
            finally:
                # This is resource disposal for the unique synthetic fixture, NOT
                # a departure action. Do not run product lifecycle methods here.
                try:
                    raw=d.cleanup()
                    scope=[p for k,v in d.instance_labels.items() for p in ('--filter',f'label={k}={v}')]
                    if scope:
                        private_left=d.raw('container','ls','-aq','--no-trunc',*scope).decode().split()
                        raw['remaining_labeled']=sorted(set(raw['remaining_labeled'])|set(private_left))
                    proof['cleanup']={k:raw[k] for k in ('shared_unchanged','shared_volume_ids_unchanged','remaining_labeled','cleanup_failures')}
                    need(raw['shared_unchanged'] and raw['shared_volume_ids_unchanged'] and not raw['remaining_labeled'] and
                         not raw['cleanup_failures'],'TEARDOWN_NOT_VERIFIED')
                except Exception as exc:
                    cleanup_error=error(exc)
    except (Exception,KeyboardInterrupt) as exc:
        failure=error(exc)
        proof['sites']=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(exc.__traceback__)[-9:]]
    if cleanup_error or (tmp_path and tmp_path.exists()):
        outcome='UNKNOWN_TEARDOWN'
    proof.update(outcome=outcome,exit=0 if outcome=='PASS_PREFLIGHT_ONLY' else 1,
                 error=failure,cleanup_error=cleanup_error,scratch_removed=bool(tmp_path and not tmp_path.exists()))
    del proof['dir']
    result=folder/'result.json'; write_new(result,proof)
    append({k:proof[k] for k in ('gate','run','outcome','exit','error','cleanup_error','artifact')}|
           dict(stage='TERMINAL',result_sha256=sha(result.read_bytes())))
    print(canon({k:proof[k] for k in ('outcome','exit','error','cleanup_error','artifact')}))
    return proof['exit']


if __name__=='__main__':
    try:
        sys.exit(main())
    except (Exception,KeyboardInterrupt) as exc:
        print(canon(dict(outcome='BLOCKED',error=error(exc))),file=sys.stderr)
        sys.exit(2)
