"""Project QA journal: record BEFORE executing, keep immutable starts and finishes.
Only runs declared local unit gates. Business runs use their own single-use runner/receipt.
No shell, auto-retry, full logs, credential reads, shared Docker inspect, or network.
"""
import argparse,datetime as dt,hashlib,json,os,platform,re,subprocess,sys,uuid
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1];RUNS=HERE/'runs'

def utc():return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def dump(path,data):
    with path.open('x',encoding='utf-8') as f:json.dump(data,f,ensure_ascii=False,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
def load(p):return json.loads(p.read_text(encoding='utf-8'))
def canonical(v):return json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()
def repo_file(name):
    p=(ROOT/name).resolve(strict=True)
    if not p.is_relative_to(ROOT) or not p.is_file() or any(s.startswith('.env') for s in p.parts):raise ValueError('INVALID_PUBLIC_INPUT')
    return p

def fingerprint(spec):
    inputs={p:digest(repo_file(p)) for p in spec['inputs']}
    # Contract/runner version, code, command, platform and interpreter all matter.
    ident=dict(inputs=inputs,gate=spec,runner=digest(Path(__file__)),runtime={'os':platform.system(),'arch':platform.machine(),'python':platform.python_version()})
    return hashlib.sha256(canonical(ident)).hexdigest(),ident

def inspect_run(folder):
    start=folder/'start.json';finish=folder/'result.json'
    if not start.exists() or not finish.exists():return 'UNKNOWN'
    try:
        s=load(start);r=load(finish)
        if r['start_sha256']!=digest(start) or r['fingerprint']!=s['fingerprint']:return 'UNKNOWN'
        return r['status']
    except (ValueError,OSError,KeyError):return 'UNKNOWN'

def run_gate(name):
    spec=load(HERE/'gates.json')[name];sig,identity=fingerprint(spec);folder=RUNS/name/sig
    folder.parent.mkdir(parents=True,exist_ok=True)
    try:folder.mkdir()
    except FileExistsError:
        status=inspect_run(folder);print(json.dumps(dict(action='reuse' if status=='PASS' else 'blocked_no_replay',status=status,receipt=str(folder.relative_to(ROOT))),ensure_ascii=False));return 0 if status=='PASS' else 3
    start=folder/'start.json';cmd=[sys.executable,'-IB','-X','utf8',spec['test'],'-v']
    dump(start,dict(id=name,status='STARTED',at=utc(),reason=spec['reason'],fingerprint=sig,identity=identity,command=['python','-IB','-X','utf8',spec['test'],'-v'],scope=spec['scope']))
    cases=[];code=None;status='UNKNOWN';reason='EXECUTION_INTERRUPTED'
    try:
        p=subprocess.run(cmd,cwd=ROOT,capture_output=True,timeout=spec.get('timeout',120));code=p.returncode
        raw=(p.stdout+p.stderr).decode('utf-8','replace')
        for line in raw.splitlines():
            match=re.fullmatch(r'(test_[A-Za-z0-9_]+) \(([A-Za-z0-9_.]+)\) \.\.\. (ok|FAIL|ERROR|skipped.*)',line)
            if match:cases.append(dict(case=match[2],status={'ok':'PASS','FAIL':'FAIL','ERROR':'ERROR'}.get(match[3],'SKIP')))
        unchanged=fingerprint(spec)[0]==sig
        expected=set(spec['cases']);actual=[c['case'].split('.')[-1] for c in cases]
        complete=set(actual)==expected and len(actual)==len(expected)
        status='PASS' if code==0 and complete and unchanged and all(c['status']=='PASS' for c in cases) else 'FAIL'
        reason='OK' if status=='PASS' else ('INPUT_DRIFT' if not unchanged else 'TEST_OR_DISCOVERY_FAILED');print('\n'.join(x for x in raw.splitlines() if x.startswith(('test_','Ran ','OK','FAILED ('))))
    except subprocess.TimeoutExpired:reason='TIMEOUT'
    except OSError:reason='SPAWN_ERROR'
    finally:dump(folder/'result.json',dict(id=name,at=utc(),status=status,reason=reason,exit_code=code,items=cases,fingerprint=sig,start_sha256=digest(start)))
    print(json.dumps(dict(action='executed',status=status,receipt=str(folder.relative_to(ROOT))),ensure_ascii=False));return 0 if status=='PASS' else 2

def main():
    ap=argparse.ArgumentParser();ap.add_argument('action',choices=('run','status','history'));ap.add_argument('gate',nargs='?');a=ap.parse_args()
    if a.action=='run':
        if not a.gate:ap.error('gate required')
        return run_gate(a.gate)
    if a.action=='history':
        for row in load(HERE/'baselines.json'):
            match=digest(repo_file(row['receipt']))==row['receipt_sha256'];print(row['id'],row['result'], 'HASH_OK' if match else 'DRIFT',row['receipt']);
            if not match:return 2
        return 0
    for name,spec in load(HERE/'gates.json').items():
        sig,_=fingerprint(spec);folder=RUNS/name/sig;print(name,inspect_run(folder) if folder.exists() else 'NOT_RUN',sig)
    return 0
if __name__=='__main__':raise SystemExit(main())
