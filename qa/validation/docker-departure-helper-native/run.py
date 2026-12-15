"""Single-use acceptance: one released helper -> one isolated pinned Cumora fixture."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
from queue import Queue, Empty
import re
import secrets
import shutil
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
from threading import Thread

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OLD = HERE.parent / 'docker-departure-native-route'
IM = ROOT / 'de-im'
NATIVE = IM / 'retirement-fence/native'
CACHE = IM / '.t02-cache/runtime/server/src'
DEPLOY = ROOT / 'deploy/docker-departure-helper'
CAND = DEPLOY / 'inspect-candidate.json'
IMAGE = 'sha256:8c2be60e690437beaed1279ee94fff5c5ab9478612944bc69f5e3b7680026858'
CUMORA = 'sha256:e06b554e40ed2bc91abea636478ab760911b5d1d8ad10d9335019a4bedd3510e'
PIN = 'c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b'
VERSION = 'docker-im-departure-inspect-v2'
DOCKER = ['docker', '--context', 'desktop-linux']
SCOPES = ('boot-data', 'pair-grant', 'retirement-grant', 'retirement-secrets', 'retirement-state')
ENTRY = ['/usr/bin/python3.12', '-IB', '/helper/retire_im.py']
MODE = 'inspect-native'
KEY = 'qa.weyai.de.helper-native-read'
HEX = re.compile(r'[a-f0-9]{64}').fullmatch
SAFE = re.compile(r'[A-Za-z0-9_-]{1,80}').fullmatch
BASE = ['--pull=never', '--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges:true', '--ulimit=core=0:0',
        '--log-driver=none', '--restart=no', '--no-healthcheck', '--ipc=private', '--cgroupns=private']
WIRE = [dict(route=route, role=role, allowed=True, status=200) for route, role in (
    ('principal', 'manager'), ('principal', 'member'), ('computers', 'manager'), ('participants', 'member'),
    ('conversations', 'member'), ('history', 'member'))]

def canon(x):
    return json.dumps(x, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')


def digest(x):
    return sha256(x).hexdigest()


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def sha(path):
    return digest(path.read_bytes())


def save(path, obj):
    with path.open('x', encoding='utf8') as f:
        json.dump(obj, f, indent=2, ensure_ascii=False, sort_keys=True)
        f.write('\n'); f.flush(); os.fsync(f.fileno())


def owned_config(obj, cid, name, label, image, network, cmds, mounts, caps, entry):
    c, h = obj['Config'], obj['HostConfig']
    require((obj['Id'], obj['Name'], obj['Image'], h['NetworkMode']) == (cid, '/' + name, image, network)
            and c['Labels'].get(KEY) == label and c['Entrypoint'] == entry and c['Cmd'] == cmds, 'container_identity')
    # Docker may return CHOWN as CAP_CHOWN. Only accept the two exact known
    # spellings per requested capability; duplicates, unknown and missing entries fail.
    reported = [] if h['CapAdd'] is None else h['CapAdd']
    require(type(reported) is list and len(reported) == len(caps) and
            all(type(v) is str for v in reported) and
            {v.removeprefix('CAP_') for v in reported} == set(caps), 'container_sandbox')
    require(h['ReadonlyRootfs'] and not h['Privileged'] and not h['PortBindings'] and not h['PublishAllPorts']
            and not obj['NetworkSettings'].get('Ports') and h['CapDrop'] == ['ALL']
            and h['LogConfig']['Type'] == 'none' and h['RestartPolicy']['Name'] == 'no'
            and h['SecurityOpt'] == ['no-new-privileges:true']
            and any(x == dict(Name='core', Soft=0, Hard=0) for x in h['Ulimits']), 'container_sandbox')
    def source(p):
        return p.replace('\\', '/').casefold() if re.match(r'^[a-zA-Z]:[/\\\\]', p) else p
    have = {(x['Type'], source(x['Source']) if x['Type'] != 'volume' else x['Name'], x['Destination'], x['RW']) for x in obj['Mounts']}
    want = {(t,source(s),d,w) for t,s,d,w in mounts}
    require(have == want, 'container_mounts')


def validate_expected(before, value, signed):
    t = signed['ticket']
    rows = before['rows']
    require(len(rows) == 2 and sum(x[-1] is not None for x in rows) == 1
            and digest(canon(rows)) == before['history_sha256'], 'independent_history_digest')
    expected = dict(format='de-docker-native-observation/1', request_id=t['request_id'], grant_id=t['grant_id'],
                    snapshot_sha256=digest(canon(t['snapshot'])), messages=len(rows), quoted_messages=1,
                    history_sha256=digest(canon(rows)))
    require(type(value) is dict and type(value.get('messages')) is int and type(value.get('quoted_messages')) is int
            and value == expected, 'helper_output_vs_real_sql')


def main(preflight=False, *, approved_read_01=False):
    nonce = secrets.token_hex(12)
    stem = 'weyde-inspect-' + nonce
    selector = KEY + '=' + nonce
    claims = HERE / 'receipts'
    authorization = None
    if approved_read_01:
        # Fixed one-off scoped approval. Original entry point and spent claim stay intact.
        require(sha(claims/'inspection-native-v2.json')=='67fef687dad01f44e727a718ee12295dd6ae7f3ad0f2b5196a79c0c402be47cf' and
                sha(claims/(IMAGE.removeprefix('sha256:')+'.claim.json'))=='2598126fa073874f70c4d5c27b8de3421e497671e15394d1dc88b719a1e14b0e', 'prior_evidence_changed')
        claims = claims/'approved-read-01'
        authorization = claims/'authorization.json'
        require(sha(authorization)=='6f2436ae4424a48304bce1fee416affd0040aee4b4691f7eb1bb8987da13bab5', 'approval_pin')
    report = claims / 'inspection-native-v2.json'
    claim = claims / (IMAGE.removeprefix('sha256:') + '.claim.json')
    meta = dict(mode=MODE, helper_image=IMAGE, cumora_image=CUMORA, cumora_commit=PIN, label=selector, commands=[], stages=[])
    current = 'preflight'
    spent = False
    p = None
    scratch = None
    volume = fixture = helper = backing = None
    first = None
    exit_code = 1

    def step(name):
        nonlocal current
        current = name
        meta['stages'].append(name)

    def fail(reason):
        nonlocal first
        if first is None:
            first = dict(stage=current, reason=reason)

    def cmd(args, *, name, data=None, timeout=15, cwd=None):
        try:
            r = sp.run(args, input=data, capture_output=True, timeout=timeout, cwd=cwd)
            meta['commands'].append(dict(step=name, exit=r.returncode))
            return r
        except sp.TimeoutExpired:
            meta['commands'].append(dict(step=name, exit='timeout'))
            raise RuntimeError(name + '_timeout') from None

    def docker(*args, name=None, data=None, timeout=15):
        name = name or args[0]
        r = cmd(DOCKER + list(args), name=name, data=data, timeout=timeout)
        require(r.returncode == 0, 'docker_' + name)
        return r.stdout.strip().decode('utf-8')

    def inspect(category, ref):
        [obj] = json.loads(docker(category, 'inspect', ref, name=category + '_inspect'))
        return obj

    def listed(category, keyvalue):
        args = ['container','ls','-aq','--no-trunc'] if category == 'container' else ['volume','ls','-q']
        return docker(*args, '--filter', 'label=' + keyvalue, name=category + '_label_readback').splitlines()

    def send(obj):
        p.stdin.write(canon(obj) + b'\n'); p.stdin.flush()

    messages = Queue()
    closed = object()

    def read_fixture(cutoff=30):
        while True:
            try:
                line = messages.get(timeout=cutoff)
            except Empty:
                raise RuntimeError('fixture_pipe_timeout') from None
            require(line is not closed, 'fixture_pipe_closed')
            if re.fullmatch(rb'@stage [A-Za-z0-9_-]{1,60} [0-9]{1,6}\r?\n', line):
                meta.setdefault('native_stages', []).append(line.decode().strip())
                continue
            if not line.startswith(b'{'):
                continue  # never retain raw fixture stdout or credentials
            obj = json.loads(line)
            if 'stage' in obj:
                require(SAFE(obj['stage']), 'unknown_stage'); meta.setdefault('native_stages', []).append(obj['stage']); continue
            if 'failure' in obj:
                stage, why = obj['failure'], obj['reason']
                require(SAFE(stage) and SAFE(why), 'unknown_fixture_error')
                raise RuntimeError(stage + '__' + why)
            return obj

    inputs = [CAND, DEPLOY/'retire_im.py', DEPLOY/'runtime.sha256', ROOT/'de-client/service/tenant_im_departure.py',
              *(HERE/n for n in ('run.py','native-scene.ts','native-seed.ts','native-host.ts')), *(OLD/n for n in ('container.sh','native-rotation-v2.json')),
              IM/'upstream.lock.json', IM/'retirement-fence/guard.sql', IM/'migrations/employee-targeted-pair.sql', IM/'patches/employee-targeted-pair.patch',
              *(NATIVE/n for n in ('compose.py','native-retirement.ts','isolation.sql')),
              *(CACHE/n for n in ('api/router.ts','agents/computer/registry.ts','realtime-outbox.ts','auth.ts','db/pool.ts','db/migrate.ts',
                                   'db/migrations/0008-agent-provider-profile.ts','agents/runtime/authorization.ts','__integration__/_helpers.ts'))]

    if authorization is not None:
        inputs.append(authorization)

    def fingerprints():
        return {n.relative_to(ROOT).as_posix():sha(n) for n in inputs}

    try:
        step('source_and_candidate_pins')
        meta['inputs_before'] = fingerprints()
        frozen = json.loads((OLD/'native-rotation-v2.json').read_bytes())['inputs_before']
        require(all(meta['inputs_before'][n] == frozen[n] for n in frozen if n in meta['inputs_before'] and n.startswith('de-im/')), 'rotation_inputs_changed')
        release = json.loads(CAND.read_bytes())
        require((release['image_id'], release['version'], release['platform'],release['state']) == (IMAGE, VERSION, 'linux/amd64','built_unit_passed')
                and sha(DEPLOY/'retire_im.py') == release['helper_sha256'] and sha(ROOT/'de-client/service/tenant_im_departure.py') == release['adapter_sha256']
                and (DEPLOY/'runtime.sha256').read_text().strip() == release['runtime_sha256'], 'candidate_release')
        lock = json.loads((IM/'upstream.lock.json').read_bytes())
        r = cmd(['git', '--git-dir=' + str(IM/'.t02-cache/upstream/.git'), 'rev-parse', lock['tag']+'^{commit}'], name='native_git_pin')
        require(r.returncode == 0 and lock['commit'] == r.stdout.strip().decode() == PIN, 'native_git_pin')
        require(docker('context','inspect','desktop-linux','--format','{{.Endpoints.docker.Host}}',name='local_context') == 'npipe:////./pipe/dockerDesktopLinuxEngine', 'docker_context')
        for ref in (CUMORA, IMAGE):
            obj = inspect('image', ref)
            require((obj['Id'],obj['Os'],obj['Architecture']) == (ref,'linux','amd64'), 'image_pin')
            if ref == IMAGE:
                c = obj['Config']
                require(c['Entrypoint'] == ENTRY and c['User'] == '0:0' and c['Labels'] == {'com.weyai.de.image':VERSION}
                        and not any(c.get(k) for k in ('Cmd','Env','Volumes','Healthcheck','ExposedPorts'))
                        and obj['RootFS']['Layers'] == release['rootfs_layers'], 'released_image_config')
        require(not listed('container',KEY) and not listed('volume',KEY), 'unresolved_previous_fixture')
        require(not claim.exists() and not report.exists(), 'already_consumed_not_replayed')
        if preflight:
            print(json.dumps(dict(status='PREPARED_NOT_CONSUMED', helper_image=IMAGE, cumora_image=CUMORA)))
            return 0
        step('freeze_staged_inputs')
        scratch = TemporaryDirectory(dir=Path.home()/'AppData/Local/hermes/cache/scratch', prefix=stem+'-')
        td = Path(scratch.name)
        gen, payload = td/'gen', td/'input'; gen.mkdir(); payload.mkdir()
        require(cmd([sys.executable,'-IB',str(NATIVE/'compose.py'),str(CACHE),str(gen/'server/src')], name='pinned_native_overlay').returncode == 0, 'pinned_native_overlay')
        patch = str(IM/'patches/employee-targeted-pair.patch')
        for check in (['--check'], []):
            require(cmd(['git','apply','--whitespace=error',*check,patch],cwd=gen,name='pinned_pair_overlay').returncode == 0, 'pinned_pair_overlay')
        files = {'router.ts':gen/'server/src/api/router.ts', 'employee-targeted-pair.ts':gen/'server/src/api/employee-targeted-pair.ts',
                 'registry.ts':gen/'server/src/agents/computer/registry.ts', 'pair.sql':IM/'migrations/employee-targeted-pair.sql',
                 'guard.sql':IM/'retirement-fence/guard.sql', 'isolation.sql':NATIVE/'isolation.sql', 'native-retirement.ts':NATIVE/'native-retirement.ts',
                 'container.sh':OLD/'container.sh', **{name:HERE/name for name in ('native-scene.ts','native-seed.ts','native-host.ts')}}
        for n, source in files.items():
            # Convert only the shell wrapper's working-tree EOL in staging, if needed.
            raw = source.read_bytes()
            (payload/n).write_bytes(raw.replace(b'\r\n', b'\n') if n == 'container.sh' else raw)
        meta['staged_sha256'] = {n:sha(payload/n) for n in files}
        require(fingerprints() == meta['inputs_before'], 'source_drift_before_claim')
        info = docker('info','--format','{{.ID}} {{.DockerRootDir}}',name='daemon_backing').split(' ')
        require(len(info) == 2 and re.fullmatch(r'[A-Za-z0-9:_.-]{8,128}',info[0]) and re.fullmatch(r'(?:/[A-Za-z0-9_.-]+)+',info[1]), 'daemon_backing')
        if authorization is not None:
            approved = json.loads(authorization.read_bytes())
            require((approved['engine_id'],approved['helper_image'],approved['cumora_image']) == (info[0],IMAGE,CUMORA), 'approval_target')
        step('claim_once_before_fixture')
        claims.mkdir(exist_ok=True)
        save(claim,dict(at=datetime.now(timezone.utc).isoformat(),label=selector,helper_image=IMAGE,cumora_image=CUMORA,
                        inputs=meta['inputs_before'],staged=meta['staged_sha256'],report=report.name))
        spent = True
        step('root_private_tmpfs_volume')
        vname = stem + '-volatile'
        opts = dict(type='tmpfs', device='tmpfs', o='size=4m,mode=0700,uid=0,gid=0,noexec,nosuid,nodev')
        require(not listed('volume', selector), 'volume_collision')
        require(docker('volume','create','--driver=local','--label',selector, *[f'--opt={k}={v}' for k,v in opts.items()], vname, name='create_volatile_scope') == vname, 'create_volatile_scope')
        volume = vname
        v = inspect('volume', volume)
        backing = info[1]+'/volumes/'+volume+'/_data'
        require((v['Name'],v['Driver'],v['Scope'],v['Mountpoint'],v['Labels'],v['Options']) == (volume,'local','local',backing,{KEY:nonce},opts), 'volatile_scope_identity')
        step('create_and_verify_networkless_native_fixture')
        src = payload.as_posix()
        caps = ('CHOWN','DAC_OVERRIDE','SETUID','SETGID')
        fn = stem + '-cumora'
        fixture = docker('container','create','--name',fn,'--label',selector,'-i',*BASE,'--network=none','--pids-limit=128',
                         *['--cap-add='+x for x in caps], '--env','DE_QA_NATIVE_INSPECT_ONLY=1',
                         '--tmpfs','/work:exec,mode=0755,size=768m','--tmpfs','/tmp:mode=1777,size=32m',
                         '--mount',f'type=bind,source={src},target=/input,readonly,bind-recursive=disabled',
                         '--mount',f'type=volume,source={volume},target=/volatile,volume-nocopy',
                         '--entrypoint=/bin/bash',CUMORA,'/input/container.sh',name='create_native')
        require(HEX(fixture), 'native_id')
        obj = inspect('container', fixture)
        owned_config(obj, fixture, fn, nonce, CUMORA, 'none', ['/input/container.sh'],
                     {('bind',src,'/input',False),('volume',volume,'/volatile',True)}, caps, ['/bin/bash'])
        require(set(obj['HostConfig']['Tmpfs']) == {'/work','/tmp'}, 'native_storage_namespace')
        meta['fixture_id'] = fixture
        step('seed_real_cumora')
        p = sp.Popen(DOCKER+['container','start','-ai',fixture],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL)
        def collect():
            try:
                for line in p.stdout:
                    messages.put(line)
            finally:
                messages.put(closed)
        Thread(target=collect, daemon=True).start()
        # First output means PID 1 really started; do not poll another worker.
        try:
            m = messages.get(timeout=40)
        except Empty:
            raise RuntimeError('native_container_no_start_frame') from None
        require(isinstance(m, bytes) and m.strip() == b'@stage copy-overlay 0', 'native_container_first_stage')
        meta.setdefault('native_stages', []).append(m.decode().strip())
        obj = inspect('container', fixture)
        require(obj['State']['Running'] and not obj['State']['Restarting'], 'native_container_not_running')
        start = obj['State']['StartedAt']
        send(dict(run=nonce,container=fixture,image=CUMORA,engine=info[0],started=start))
        ready = read_fixture(cutoff=55)
        require(ready.get('ready') is True, 'native_fixture_not_ready')
        frame = ready['frame']
        meta['before'] = {k:ready['before'][k] for k in ('binding','rows','history_sha256','database_sha256')}
        meta['fixture_evidence'] = {k:ready[k] for k in ('scope_manifest_sha256','journal_leaves','controls','history_source')}
        meta['signed_frame_sha256'] = digest(canon(frame))
        require(frame['ticket']['format'] == 'de-docker-retire-inspect/1' and ready['journal_leaves'] == ['workspace.json','workspace.lock']
                and ready['before']['binding']['device_live'] and ready['before']['binding']['no_busy'], 'inspect_preconditions')
        step('verify_helper_five_readonly_mounts_and_pinned_entry')
        hn = stem + '-helper'
        network = 'container:' + fixture
        ms = [f'type=bind,source={backing}/{n},target=/{n},readonly,bind-recursive=disabled' for n in SCOPES]
        helper = docker('container','create','--name',hn,'--label',selector,'-i',*BASE,'--pids-limit=64','--user=0:0',
                        '--network='+network,*[a for m in ms for a in ('--mount',m)],IMAGE,MODE,name='create_inspection_helper')
        require(HEX(helper),'helper_id')
        obj = inspect('container', helper)
        owned_config(obj,helper,hn,nonce,IMAGE,network,[MODE],{('bind',f'{backing}/{n}',f'/{n}',False) for n in SCOPES},(),ENTRY)
        require(obj['Config']['User'] == '0:0' and all(x.startswith('PATH=') for x in (obj['Config']['Env'] or [])), 'helper_identity_env')
        meta['helper_id'] = helper
        meta['helper_mounts'] = {n:'read-only' for n in SCOPES}
        meta['helper_root_readonly'] = True
        require(fingerprints() == meta['inputs_before'] and {n:sha(payload/n) for n in files} == meta['staged_sha256'], 'source_or_stage_drift')
        require(inspect('container',fixture)['State']['StartedAt'] == start and inspect('container',fixture)['State']['Running'], 'namespace_donor_changed')
        step('dispatch_signed_read_once')
        meta['dispatch_attempted'] = True
        result = None
        try:
            r = cmd(DOCKER+['container','start','-ai',helper],name='inspect_native_only',data=canon(frame),timeout=65)
            observed = inspect('container',helper)['State']
            meta['helper_exit'] = dict(client=r.returncode,container=observed['ExitCode'],status=observed['Status'],oom=observed['OOMKilled'])
            meta['helper_stdout_sha256'] = digest(r.stdout)
            step('verify_exact_helper_observation')
            require(not r.stderr and len(r.stdout) <= 8192, 'helper_output_channel')
            value = json.loads(r.stdout)
            if type(value) is dict and set(value) == {'error'} and isinstance(value['error'],str) and SAFE(value['error']):
                meta['helper_refusal'] = value['error']
            require(r.returncode == observed['ExitCode'] == 0 and observed['Status'] == 'exited' and not observed['OOMKilled'], 'helper_' + meta.get('helper_refusal','exit'))
            validate_expected(ready['before'],value,frame)
            result = value
            meta['observation'] = value
        except RuntimeError as exc:
            fail(str(exc))
        except Exception as exc:
            fail(type(exc).__name__)
        step('verify_listener_and_independent_after_readback')
        send(dict(op='readback'))
        observed = read_fixture(cutoff=45)
        meta['after'] = {k:observed['after'][k] for k in ('binding','rows','history_sha256','database_sha256')}
        meta['listener_wire'] = observed['wire']
        meta['model_requests'] = observed['model_requests']
        meta['journal_leaves_after'] = observed['journal_leaves']
        meta['scope_manifest_sha256_after'] = observed['scope_manifest_sha256']
        meta['native_db_unchanged'] = observed['database_unchanged'] and meta['before'] == meta['after']
        meta['scopes_unchanged'] = observed['mounts_unchanged'] and observed['scope_manifest_sha256'] == ready['scope_manifest_sha256']
        require(meta['native_db_unchanged'] and meta['scopes_unchanged'] and observed['model_requests'] == 0
                and observed['journal_leaves'] == ready['journal_leaves'], 'readback_mutated')
        require(observed['wire'] == WIRE, 'get_only_native_wire')
        require(result is not None, 'helper_no_conclusive_observation')
        step('verify_helper_image_layer')
        require(not docker('container','diff',helper,name='helper_layer_diff'), 'helper_layer_changed')
        meta['helper_layer_empty_diff'] = True
    except RuntimeError as e:
        fail(str(e))
    except (Exception, KeyboardInterrupt) as e:
        fail(type(e).__name__)
    finally:
        if spent:
            step('dispose_only_this_fixture_and_verify_absence')
            cleanup = {}
            meta['cleanup'] = cleanup
            if p is not None:
                try:
                    if p.poll() is None:
                        send(dict(op='close'))
                        require(read_fixture(cutoff=5) == {'closed':True}, 'fixture_close_protocol')
                except Exception:
                    pass
                try:
                    p.stdin.close()
                    cleanup['fixture_cli_exit'] = p.wait(timeout=10)
                except Exception:
                    p.kill(); p.wait(timeout=5)
                    cleanup['fixture_cli_exit'] = 'disconnected'
            for name, cid, img in ((stem+'-helper',helper,IMAGE),(stem+'-cumora',fixture,CUMORA)):
                if cid is None:
                    continue
                try:
                    o = inspect('container',cid)
                    require(HEX(cid) and (o['Id'],o['Name'],o['Image'],o['Config']['Labels'].get(KEY)) == (cid,'/'+name,img,nonce),'cleanup_exact_container')
                    if cid == fixture:
                        cleanup['fixture_engine_exit'] = dict(status=o['State']['Status'],exit=o['State']['ExitCode'])
                    docker('container','rm',*(['--force'] if o['State']['Running'] else []),cid,name='dispose_fixture_container')
                except Exception:
                    fail('cleanup_container')
            try:
                cleanup['containers_absent'] = not listed('container',selector)
                require(cleanup['containers_absent'],'cleanup_container_readback')
                if volume is not None:
                    v=inspect('volume',volume)
                    require(v['Name']==volume and backing is not None and v['Mountpoint']==backing and v['Labels']=={KEY:nonce},'cleanup_exact_volume')
                    docker('volume','rm',volume,name='dispose_volatile_scope')
                cleanup['volume_absent'] = not listed('volume',selector)
                require(cleanup['volume_absent'],'cleanup_volume_readback')
            except Exception:
                fail('cleanup_resources')
        if scratch is not None:
            scratch.cleanup()
            if spent:
                cleanup['scratch_absent'] = not Path(scratch.name).exists()
        if spent:
            step('seal_receipt_and_verify')
            try:
                meta['inputs_after'] = fingerprints()
                require(meta['inputs_after'] == meta['inputs_before'], 'source_drift_after')
                require(cleanup.get('fixture_cli_exit') == 0 and cleanup.get('fixture_engine_exit') == {'status':'exited','exit':0} and cleanup.get('scratch_absent'), 'fixture_exit')
            except Exception as exc:
                fail(str(exc) if type(exc) is RuntimeError else type(exc).__name__)
            meta['first_blocker'] = first
            exit_code = 0 if first is None else 1
            meta['exit'] = exit_code
            save(report,meta)
            require(json.loads(report.read_bytes()) == meta,'receipt_readback')
    print(json.dumps(dict(status='PASS' if exit_code == 0 else 'BLOCKED',first_blocker=first,receipt=report.relative_to(ROOT).as_posix() if spent else None)))
    return exit_code


if __name__ == '__main__':
    if os.name != 'nt' or sys.argv[1:] not in (['--preflight'],['--run-released-once'],['--approved-read-01']):
        sys.exit('Use --preflight or --run-released-once from Windows Docker Desktop.')
    sys.exit(main(preflight=sys.argv[1:] == ['--preflight'], approved_read_01=sys.argv[1:]==['--approved-read-01']))
