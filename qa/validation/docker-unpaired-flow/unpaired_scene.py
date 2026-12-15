"""Fresh native Docker IM: eligible target and sibling, no device or DM."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'docker-employee-flow'
ROOT = HERE.parents[2]
sys.path[:0] = [str(PRIOR), str(ROOT / 'demo')]
from isolated import CTX, Engine, IM, PREFIX, RELAY, need, wait
from scene import Scene, native_peer

TARGET, SIBLING, OWNER, MANAGER = 'A-sales', 'A-finance', 'A-backup', 'test-owner'
PIN = 'c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b'
ROUTER = 'server/src/api/router.ts'
PAIR_ROUTE = 'server/src/api/employee-targeted-pair.ts'
PATCH = ROOT / 'de-im/patches/employee-targeted-pair.patch'
MIGRATION = ROOT / 'de-im/migrations/employee-targeted-pair.sql'
BASE_HOST = ROOT / 'deploy/docker-lab/im/host.ts'
CACHE = ROOT / 'de-im/.t02-cache'
EMPTY_MODEL = dict(requests=0, accepted=0, rejected=0)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def splice(source, anchor, new):
    need(source.count(anchor) == 1, 'NATIVE_FIXTURE_TEMPLATE_DRIFT')
    return source.replace(anchor, new, 1)


def patched_overlay(tmp, env):
    # Work only on the two paths in the frozen downstream patch. The starting
    # router must match both the cached Git object and the actual image router.
    edits = [line for line in PATCH.read_text(encoding='utf8').splitlines() if line.startswith('diff --git ')]
    need(edits == [f'diff --git a/{p} b/{p}' for p in (ROUTER, PAIR_ROUTE)], 'PAIR_PATCH_PATHS')
    for line in PATCH.read_text(encoding='utf8').splitlines():
        if line.startswith(('--- ', '+++ ')):
            need(line[4:] in {'/dev/null', 'a/'+ROUTER, 'b/'+ROUTER, 'a/'+PAIR_ROUTE, 'b/'+PAIR_ROUTE}, 'PAIR_PATCH_HEADER')

    def git(args, cwd=ROOT):
        proc = subprocess.run(['git', *args], cwd=cwd, env=env, capture_output=True, timeout=15)
        need(proc.returncode == 0, 'PINNED_GIT_OR_PATCH_FAILED')
        return proc.stdout

    cached_repo = CACHE / 'upstream'
    base = ['-c', 'safe.directory='+cached_repo.as_posix(), '--git-dir='+str(cached_repo/'.git')]
    need(git([*base, 'rev-parse', 'v0.18.10^{commit}']).decode().strip() == PIN, 'CUMORA_PIN')
    original_router = (CACHE/'runtime'/ROUTER).read_bytes()
    need(git([*base, 'show', f'{PIN}:{ROUTER}']) == original_router, 'FROZEN_ROUTER_BYTES')
    overlay = tmp / 'patch-stage'
    (overlay/ROUTER).parent.mkdir(parents=True)
    (overlay/ROUTER).write_bytes(original_router)
    git(['apply', '--whitespace=error', '--check', str(PATCH)], cwd=overlay)
    git(['apply', str(PATCH)], cwd=overlay)
    files = {f'/app/{rel}': overlay/rel for rel in (ROUTER, PAIR_ROUTE)}
    migration = tmp/'employee-targeted-pair.sql'
    migration.write_bytes(MIGRATION.read_bytes())
    files['/app/employee-targeted-pair.sql'] = migration
    source = BASE_HOST.read_text(encoding='utf8')
    source = splice(source, "import express from 'express'", "import express from 'express'\nimport { appendFileSync } from 'node:fs'")
    source = splice(source, "  stage = 'upstream-import'", "  process.env.DE_EMPLOYEE_TARGETED_PAIR = '1'\n  stage = 'upstream-import'")
    source = splice(source, "  stage = 'fixture'", "  stage = 'pair-migration'\n"
        "  await pool.query(await readFile(new URL('./employee-targeted-pair.sql', import.meta.url), 'utf8'))\n"
        "  stage = 'fixture'")
    sales = "  await seedCompanyWithAgent({ companyId: 'A', agentId: 'A-sales', agentEmail: 'sales@test.invalid' })"
    source = splice(source, sales, sales + "\n  await seedCompanyWithAgent({ companyId: 'A', agentId: 'A-finance', agentEmail: 'finance@test.invalid' })")
    socket = '  const server = app.listen(socket)'
    source = splice(source, socket, socket+"\n  const { attachWebSocket } = await import('./server/src/ws.js')\n  attachWebSocket(server)")
    # Record only fixed route IDs and HTTP statuses, never request/response data.
    mount_api = "  app.use('/api', api)"
    source = splice(source, mount_api, r'''  const tracked = new Set(['/api/de/employees/A-sales/pair','/api/de/employees/A-finance/pair',
    '/api/conversations/direct','/api/computers','/api/computers/pair','/api/computers/heartbeat'])
  app.use((req,res,next) => {
    const route = req.path
    if (req.method === 'POST' && tracked.has(route)) {
      res.once('finish', () => appendFileSync('/state/app/qa-wire.jsonl', JSON.stringify([route,res.statusCode])+'\n',{mode:0o600}))
    }
    next()
  })
''' + mount_api)
    host = tmp/'lab-host.ts'
    host.write_bytes(source.encode('utf8'))
    files['/app/lab-host.ts'] = host
    return files, sha(original_router)


# PSQL runs as the private IM UID, via its Unix socket. Credential presence is
# boolean-only; neither bearer nor credential digest/row is returned.
SNAPSHOT = """SELECT jsonb_build_object(
 'db_now',transaction_timestamp(),
 'native_ledger',coalesce((SELECT jsonb_agg(to_jsonb(p) ORDER BY employee_id) FROM de_employee_targeted_pair p),'[]'),
 'prior_placements',coalesce((SELECT jsonb_agg(to_jsonb(p) ORDER BY employee_id) FROM de_employee_prior_placement p),'[]'),
 'devices',coalesce((SELECT jsonb_agg(to_jsonb(c) ORDER BY id) FROM
   (SELECT id,company_id,owner_user_id,name,kind,status,paired_at,revoked_at,last_seen_at,daemon_version,available_engines,
           credential_hash IS NOT NULL AS credential_present,pair_token IS NULL AS no_pair_code FROM computers) c),'[]'),
 'employees',coalesce((SELECT jsonb_object_agg(id,to_jsonb(a)) FROM (SELECT id,company_id,kind,name,role,computer_id,engine,
    runtime_assignment_id,departed_at,provider_profile IS NOT NULL AS has_provider FROM participants WHERE kind='agent') a),'{}'),
 'sibling_fingerprint',(SELECT encode(sha256(convert_to(to_jsonb(p)::text,'UTF8')),'hex') FROM participants p WHERE (p.company_id,p.id)=('A','A-finance')),
 'rooms',coalesce((SELECT jsonb_agg(to_jsonb(r) ORDER BY id) FROM
   (SELECT c.id,c.company_id,c.kind,(SELECT jsonb_agg(cm.participant_id ORDER BY cm.participant_id)
    FROM conversation_members cm WHERE (cm.company_id,cm.conversation_id)=(c.company_id,c.id)) AS members FROM conversations c) r),'[]'),
 'workspace_no_pair_codes',(SELECT bool_and(pair_token IS NULL) FROM companies),
 'messages',(SELECT count(*) FROM messages),
 'native_model_calls',(SELECT count(*) FROM llm_calls));"""


class UnpairedScene(Scene):
    def __init__(self, docker, tmp, proof):
        self.docker = docker
        self.room = self.peer = None
        docker.image(IM)
        docker.image(RELAY)
        files, router_sha = patched_overlay(tmp, docker.proc_env)
        proof['overlay_sha256'] = {k: sha(p.read_bytes()) for k, p in files.items()} | {'original_router':router_sha}
        # Read one allowed public file from the exact immutable base before
        # overlaying it. Never export an image or inspect runtime env/argv.
        node = '/usr/bin/node'
        digest_script = "const [p,want]=process.argv.slice(1); if(require('node:crypto').createHash('sha256').update(require('node:fs').readFileSync(p)).digest('hex')!==want)process.exit(3)"
        check = docker.create('pin-cumora-router', IM, ['--log-driver','none','--entrypoint',node], ['-e',digest_script,f'/app/{ROUTER}',router_sha])
        try:
            # Exit status is the assertion; no log read is ever required.
            docker.raw('start', check)
            need(docker.raw('wait',check).strip() == b'0','IM_IMAGE_ROUTER_MISMATCH')
            proof['base_router_matches'] = True
        finally:
            docker.remove(check)
        self.wire, db = docker.volume('imwire'), docker.volume('imstate')
        mounts = [v for dst, p in files.items() for v in ('--mount',f'type=bind,src={p.as_posix()},dst={dst},readonly')]
        flags = [*docker.mount(self.wire,'/imwire'), *docker.mount(db,'/state'), *mounts,
                 '--tmpfs','/run:mode=0755,noexec,nosuid,nodev','--tmpfs','/tmp:mode=1777,noexec,nosuid,nodev',
                 '--log-driver','none','--init','--stop-timeout','25','--entrypoint','/bin/bash']
        caps = [a for cap in ('CHOWN','FOWNER','DAC_OVERRIDE','SETUID','SETGID','KILL') for a in ('--cap-add',cap)]
        self.im = docker.create('native-im', IM, flags + caps, ['/lab/run.sh'])
        docker.raw('start', self.im)
        proof['im_container'] = self.im
        self.health = wait(lambda: self.im_json('health', optional=True), 'NATIVE_IM_NOT_READY', 50)
        need(self.health == {'ok':True,'postgres':True,'redis':True}, 'NATIVE_IM_HEALTH')

    def im_json(self, *args, optional=False):
        need(bool(args) and args[0] in {'audit','health','public-probe','history'}, 'NO_FIXTURE_IM_WRITE')
        return super().im_json(*args, optional=optional)

    def pair(self):
        raise RuntimeError('NO_GENERIC_PAIR')

    def snapshot(self):
        d = self.docker
        need(d.check_container(self.im), 'IM_EXACT_CONTAINER')
        raw = d.raw('exec','-i','--user','11001:11001',self.im,'/usr/bin/env','PGOPTIONS=-c default_transaction_read_only=on',
                    '/usr/lib/postgresql/16/bin/psql','-XqAt','-h','/run/im','-U','im','-d','im_test','-v','ON_ERROR_STOP=1',
                    data=SNAPSHOT.encode())
        return json.loads(raw)

    def wire_events(self):
        script = "const fs=require('node:fs');try{process.stdout.write(fs.readFileSync('/state/app/qa-wire.jsonl'))}catch(e){if(e.code!=='ENOENT')process.exit(3)}"
        d = self.docker
        need(d.check_container(self.im),'IM_EXACT_CONTAINER')
        return [json.loads(line) for line in d.raw('exec','--user','11001:11001',self.im,'/usr/bin/node','-e',script).splitlines()]

    def start_empty(self, proof):
        before = self.snapshot()
        need(not any(before[k] for k in ('native_ledger','prior_placements','devices','rooms','messages','native_model_calls')) and
             before['workspace_no_pair_codes'] is True and set(before['employees']) == {TARGET,SIBLING} and
             bool(re.fullmatch('[a-f0-9]{64}',before['sibling_fingerprint'])),'NOT_FRESH_UNPAIRED_SCENE')
        for row in before['employees'].values():
            need(row['company_id']=='A' and row['computer_id'] is None and row['engine'] in (None, 'managed') and
                 not row['has_provider'] and row['departed_at'] is None and row['name'] and row['role'],'NATIVE_EMPLOYEE_NOT_ELIGIBLE')
        need(not self.wire_events(),'PRESEEDED_NATIVE_WRITE')
        proof['before'] = before
        return before


def scene_preflight(d, tmp, proof):
    s = UnpairedScene(d, tmp, proof)
    proof['health'] = s.health
    s.start_empty(proof)
    proof['anonymous'] = s.im_json('public-probe')
    status, me = s.member_call('GET','/api/auth/me')
    need(status==200 and me['user']['id']==OWNER and me['user'].get('isAdmin') is not True and
         [(x['id'],x['role']) for x in me['companies']]==[('A','member')],'ORDINARY_NATIVE_MEMBER_REQUIRED')
    proof['member'] = {'id':OWNER,'workspace':'A','role':'member','auth_http':status}
    d.instance_labels = {PREFIX+k:v for k,v in [('tenant','unpaired-preflight'),('employee',TARGET),('instance','inst-'+d.run_id)]}
    proof['relay'] = s.bridge()
    proof['model'] = s.model()
    need(proof['model'] == EMPTY_MODEL,'PREFLIGHT_MODEL_TRAFFIC')
    # Negative opt-in probe on the actual relay/Express path: no token, no
    # body with pair semantics. 401 proves the real route is registered.
    script = """import json
from http.client import HTTPConnection
with __import__('contextlib').closing(HTTPConnection('127.0.0.1',18443,timeout=4)) as c:
 c.request('POST','/api/de/employees/A-sales/pair',b'{}',{'Content-Type':'application/json','X-Company-Id':'A'})
 r=c.getresponse();print(json.dumps([r.status,r.getheader('Cache-Control')]))
"""
    observed = json.loads(d.exec(s.peer,'/usr/bin/python3','-IB','-c',script))
    need(observed == [401,'no-store'],'OPT_IN_ROUTE_NOT_PRESENT')
    proof['opt_in_anonymous_rejection'] = observed
    peer = native_peer(s)
    try:
        result = peer.handle({'action':'ws_open','sid':'1'*32})
        need(result == {'status':101},'ORDINARY_NATIVE_WS_REQUIRED')
        proof['member_ws_http'] = result['status']
    finally:
        peer.close()
        need(not peer.sockets and not peer.processes,'MEMBER_WS_NOT_CLOSED')
        proof['member_ws_remaining'] = 0
    after = s.snapshot()
    need({k:v for k,v in after.items() if k!='db_now'} == {k:v for k,v in proof['before'].items() if k!='db_now'},'PREFLIGHT_CHANGED_BUSINESS_STATE')
    proof['after'] = after
    proof['wire'] = wait(lambda: s.wire_events(), 'WIRE_REJECTION_NOT_OBSERVED', 5)
    need(proof['wire']==[['/api/de/employees/A-sales/pair',401]],'UNEXPECTED_NATIVE_POST')
