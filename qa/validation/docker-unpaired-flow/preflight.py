"""Run only the fresh unpaired scene gate. This never onboards or sends a message."""
from datetime import datetime, timezone
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import traceback
from uuid import uuid4

from unpaired_scene import (BASE_HOST, CTX, Engine, HERE, IM, MIGRATION, PATCH, PIN,
                            PRIOR, RELAY, ROOT, need, scene_preflight, sha)

JOURNAL = HERE/'qa-journal.jsonl'
CANDIDATE = ROOT/'deploy/docker-employee/pair-candidate.json'


def now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def artifact(path):
    return path.relative_to(ROOT).as_posix()


def append(row):
    # One append-only line per state transition. A crashed process leaves the
    # earlier RUNNING row intact; there is no default/fabricated exit receipt.
    with JOURNAL.open('a',encoding='utf8',newline='\n') as out:
        out.write(json.dumps(row,ensure_ascii=False,sort_keys=True)+'\n')
        out.flush()
        os.fsync(out.fileno())


def error(exc):
    text = str(exc)
    return text if re.fullmatch(r'[A-Z0-9_]{3,80}',text) else type(exc).__name__


def hashes(paths):
    return {artifact(p):sha(p.read_bytes()) for p in paths}


def write(path, proof):
    with path.open('x',encoding='utf8',newline='\n') as f:
        json.dump(proof,f,ensure_ascii=False,indent=2)
        f.write('\n'); f.flush(); os.fsync(f.fileno())


def installed_cleanup(d):
    raw = d.cleanup()
    return {k:raw[k] for k in ('shared_unchanged','shared_volume_ids_unchanged','remaining_labeled','cleanup_failures')} | {
        'shared_container_count':len(raw['initial']),'verified':raw['shared_unchanged'] and raw['shared_volume_ids_unchanged'] and
        not raw['remaining_labeled'] and not raw['cleanup_failures']}


def preflight():
    nonce = uuid4().hex[:16]
    evidence = HERE/'evidence'/nonce/'scene.json'
    evidence.parent.mkdir(parents=True,exist_ok=False)
    inputs = hashes((Path(__file__).resolve(),HERE/'unpaired_scene.py',PRIOR/'scene.py',PRIOR/'isolated.py',
                     PRIOR/'member-in-im.cjs',BASE_HOST,PATCH,MIGRATION,ROOT/'deploy/docker-lab/im/run.sh',
                     ROOT/'demo/live_web_inner.py'))
    header = {'gate':'fresh-unpaired-docker-native-im-scene','id':nonce,'command':'python -B qa/validation/docker-unpaired-flow/preflight.py scene',
              'started_at':now(),'inputs_sha256':inputs,'images':{'im':IM,'relay':RELAY},'artifacts':[artifact(evidence)]}
    append(header | {'outcome':'RUNNING','cleanup':'UNKNOWN','exit':None})
    proof = header | {'cumora_commit':PIN,'context':CTX,'external_calls':0,'business_writes_attempted':0}
    d = None
    stage = 'engine'
    try:
        d = Engine()
        proof.update(engine_id=d.id, docker_run=d.run_id)
        scratch = Path(os.environ['LOCALAPPDATA']).resolve()/'hermes/cache/scratch'
        scratch.mkdir(parents=True,exist_ok=True)
        need(scratch.resolve() == scratch,'HERMES_SCRATCH_REQUIRED')
        with TemporaryDirectory(prefix=d.run_id+'-',dir=scratch) as raw:
            tmp = Path(raw)
            try:
                stage = 'native_scene'
                scene_preflight(d,tmp,proof)
            finally:
                proof['cleanup'] = installed_cleanup(d)
                need(proof['cleanup']['verified'],'OWNED_CLEANUP_NOT_VERIFIED')
        proof['scratch_removed'] = not tmp.exists()
        need(proof['scratch_removed'],'SCRATCH_CLEANUP_NOT_VERIFIED')
        stage = 'done'
        result = 0
    except Exception as exc:
        proof['error'] = error(exc)
        proof['sites'] = [f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(exc.__traceback__)[-6:]]
        result = 1
    finally:
        if 'tmp' in locals():
            proof['scratch_removed'] = not tmp.exists()
    cleanup = 'VERIFIED' if proof.get('cleanup',{}).get('verified') and proof.get('scratch_removed') else 'UNKNOWN' if d else 'NO_RESOURCES_CREATED'
    if stage == 'engine' and 'tmp' not in locals():
        cleanup = 'NO_RESOURCES_CREATED'
    proof.update(stage=stage,completed_at=now(),outcome='PASS_SCENE_ONLY' if result == 0 else ('UNKNOWN' if cleanup == 'UNKNOWN' else 'FAIL'),exit=result)
    write(evidence,proof)
    append(header | {k:proof[k] for k in ('completed_at','outcome','exit','stage')} | {'cleanup':cleanup,'artifact_sha256':sha(evidence.read_bytes())} |
           ({'error':proof['error']} if 'error' in proof else {}))
    print(json.dumps({k:proof[k] for k in ('outcome','stage','error','sites','artifacts') if k in proof}))
    return result


def candidate_check():
    """Do not spin, infer a new image from an old receipt, or run the business flow."""
    header = {'gate':'unpaired-docker-candidate-admission','id':uuid4().hex[:16],
              'command':'python -B qa/validation/docker-unpaired-flow/preflight.py candidate',
              'started_at':now(),'inputs_sha256':hashes((Path(__file__).resolve(),)),
              'candidate':artifact(CANDIDATE),'images':{},'artifacts':[artifact(JOURNAL)],'cleanup':'NO_RESOURCES_CREATED'}
    state = 'UNKNOWN'
    result = 1
    fields = {}
    try:
        raw = CANDIDATE.read_bytes()
        fields['manifest_sha256'] = sha(raw)
        obj = json.loads(raw)
        image = obj.get('image_id')
        need(isinstance(image,str) and re.fullmatch('sha256:[0-9a-f]{64}',image),'CANDIDATE_IMAGE_ID_REQUIRED')
        fields['images'] = {'employee':image}
        # Presence is not approval: the producer's verified schema and engine
        # pin must be reviewed before authorizing an E2E driver invocation.
        status = obj.get('state')
        if type(status) is str and re.fullmatch('[a-z_]{1,40}',status):
            fields['reported_state'] = status
        if status not in ('smoke_passed','verified'):
            state = 'BLOCKED'
            fields.update(reason='VERIFIED_PAIR_CANDIDATE_UNAVAILABLE',business_run='NOT_RUN')
        else:
            import e2e as lane
            engine = lane.AdmissionEngine()
            verified, pin = lane.admitted(engine)
            need(verified==image and pin==fields['manifest_sha256'],'CANDIDATE_MANIFEST_CHANGED_DURING_GATE')
            state,result='READY',0
            fields.update(reason='VERIFIED_MANIFEST_AND_EXACT_LOCAL_IMAGE',engine_id=engine.id,business_run='NOT_RUN')
    except FileNotFoundError:
        state, fields = 'BLOCKED', {'reason':'VERIFIED_PAIR_CANDIDATE_UNAVAILABLE','business_run':'NOT_RUN'}
    except Exception as exc:
        fields['reason'] = error(exc)
    done = header | fields | {'completed_at':now(),'outcome':state,'exit':result}
    append(done)
    print(json.dumps({k:done[k] for k in ('outcome','reason','candidate','artifacts')}))
    return result


def driver_check():
    """Check helper imports and generated browser syntax without an employee or browser launch."""
    import inspect
    import shutil
    import e2e as lane
    command='python -B qa/validation/docker-unpaired-flow/preflight.py driver'
    header={'gate':'docker-unpaired.driver-preflight.v1','id':uuid4().hex[:16],'command':command,
            'started_at':now(),'inputs_sha256':hashes((HERE/'e2e.py',HERE/'browser_overlay.py',HERE/'preflight.py',PRIOR/'run.py',PRIOR/'browser.mjs')),
            'images':{},'artifacts':[artifact(JOURNAL)]}
    append(header|{'outcome':'RUNNING','exit':None,'cleanup':'UNKNOWN'})
    stage='imports'; scratch_dir=None; evidence={}; rc=1
    try:
        need(lane.previous.HERE==PRIOR and 'pair_volume' in inspect.signature(lane.Delivery.authorize_docker).parameters,'DRIVER_IMPORTS')
        scratch=Path(os.environ['LOCALAPPDATA']).resolve()/'hermes/cache/scratch'
        stage='browser_syntax_and_control_sql'
        with TemporaryDirectory(prefix='unpaired-docker-driver-',dir=scratch) as p:
            scratch_dir=Path(p)
            script=lane.prepare_browser(scratch_dir)
            run=subprocess.run([shutil.which('node') or 'node','--check',str(script)],cwd=ROOT,capture_output=True,timeout=10)
            need(run.returncode==0,'GENERATED_BROWSER_SYNTAX')
            evidence['generated_browser_sha256']=sha(script.read_bytes())
            text=script.read_text(encoding='utf8')
            need("await next('replace')" not in text and 'await turn(2)' not in text and "const native=await next('native')" in text and
                 "emit({event:'accepted',id,http:status})" in text,'GENERATED_BROWSER_SCOPE')
            store=lane.Employees(scratch_dir/'control.sqlite'); lane.RuntimeGate(lane.Delivery(store))
            records=lane.control(store)
            need(set(records)=={'hosts','frozen','jobs','entries','starts','replacements','binding','pair_intents','grants'} and
                 not any(records.values()),'CONTROL_SQL_PROJECTION')
        need(not scratch_dir.exists(),'DRIVER_SCRATCH_CLEANUP')
        stage='done'; rc=0
    except Exception as exc:
        evidence['error']=error(exc)
    cleaned=scratch_dir is None or not scratch_dir.exists()
    row=header|evidence|{'outcome':'PASS_DRIVER_ONLY' if rc==0 else 'UNKNOWN' if not cleaned else 'FAIL',
                        'stage':stage,'completed_at':now(),'exit':rc,'cleanup':'VERIFIED' if cleaned else 'UNKNOWN'}
    append(row)
    print(json.dumps({k:row[k] for k in ('outcome','stage','error','generated_browser_sha256','artifacts') if k in row}))
    return rc


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('gate',choices=('scene','driver','candidate'))
    args = p.parse_args()
    return {'scene':preflight,'driver':driver_check,'candidate':candidate_check}[args.gate]()


if __name__ == '__main__':
    sys.exit(main())
