"""Isolated Start.cmd acceptance. Run a named scenario once; never retry a POST."""
import hashlib, json, os, re, secrets, shutil, subprocess as sp, sys, time, traceback, zipfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'pilot-v1'))
from frozen_trial import ROOT, ledger, require


def observe(url):
    root=Path(os.environ['PILOT_CHECK_DIR'])
    result={'stage':'observer_error'}
    try:
        m=re.fullmatch(r'(http://127\.0\.0\.1:[1-9]\d{0,4})/#([a-zA-Z0-9_-]{43})',url)
        require(m,'ORIGIN')
        args=dict(origin=m[1],grant=m[2],nonce=secrets.token_hex(3),temp=str(root),emp='A-sales',
                  profile=dict(owner='A-backup',host='A-test-linux'),online=os.environ['CHECK_MODEL']=='3',
                  business=os.environ['CHECK_PHASE']=='live')
        child=sp.run(['node',str(HERE/'repair_operator.mjs')],input=ledger.canonical(args),capture_output=True,timeout=300)
        result=json.loads(child.stdout);result['exit']=child.returncode
    except Exception as e:result['reason']=type(e).__name__
    ledger.dump(root/'ui.json',result)


def exercise(tree,run,proof,model,business):
    env=dict(os.environ,WEY_DE_PROJECT_ROOT=str(ROOT),PILOT_CHECK_DIR=str(run),CHECK_MODEL=model,
             CHECK_PHASE='live' if business else 'draft',BROWSER=f'"{Path(sys.executable).as_posix()}" -IB -X utf8 "{Path(__file__).resolve().as_posix()}" --observe %s')
    env.pop('WEY_DE_APPROVED_ONLINE_QA',None)
    env.pop('WEY_DE_REPAIR_FLOW',None)
    env['PATH']=os.pathsep.join(x for x in os.get_exec_path() if 'ollama' not in x.lower())
    require(shutil.which('ollama',path=env['PATH']) is None,'OLLAMA_ON_PATH')
    env.pop('OLLAMA_MODELS',None)
    proof.update(stage='start',no_ollama_on_path=True)
    with sp.Popen([env['COMSPEC'],'/d','/c','Start.cmd'],cwd=tree,env=env,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE) as proc:
        proc.stdin.write(model.encode()+b'\r\n');proc.stdin.flush()
        until=time.monotonic()+(462 if business else 226)
        while proc.poll() is None and time.monotonic()<until:
            if (run/'ui.json').exists() or any(tree.glob('qa/validation/pilot-v1/evidence/*/receipt.json')):break
            time.sleep(.25)
        stdout,err=proc.communicate(input=b'\r\n',timeout=100)
    proof.update(exit=proc.returncode,checked=b'Pilot files verified' in stdout,selected=b'MODE: pilot' in stdout,stderr_bytes=len(err))
    key,=re.findall(rb'pilot evidence: (qa/validation/pilot-v1/evidence/[a-f0-9]{16})',stdout)
    src=tree/key.decode();proof['nonce']=src.name
    for path in src.glob('attempt-*.json'):shutil.copyfile(path,run/path.name)
    shutil.copyfile(src/'receipt.json',run/'receipt.json')
    data=ledger.load(run/'receipt.json')
    ui=ledger.load(run/'ui.json') if (run/'ui.json').exists() else {}
    proof.update(stage='audit',receipt=ledger.digest(run/'receipt.json'),ui=ui.get('stage'),ui_error=ui.get('error'),
                 error=data.get('error'),private_error=data.get('private_error'),cleanup=data.get('cleanup'),
                 private_exit=data.get('private_exit'),remote_reservations=len(list(run.glob('attempt-*.json'))))
    require(proof['checked'] and proof['selected'] and data['exit']==proc.returncode==data['private_exit']==0,'PROCESS')
    require(data['closed'] and all(data['cleanup'][k] for k in ('slot','scope','windows','online_bridge' if model=='3' else 'local_model')) and data['member_entry']['closed'],'CLEANUP')
    require(ui.get('exit')==0 and ui['stage']==('done' if business else 'draft'),'BROWSER')
    return data,ui

if __name__=='__main__':
    if len(sys.argv)!=3 or sys.argv[1]!='--observe':sys.exit(2)
    observe(sys.argv[2])
