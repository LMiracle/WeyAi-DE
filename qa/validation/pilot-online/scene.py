"""Isolated Start.cmd acceptance. Run a named scenario once; never retry a POST."""
import hashlib, json, os, re, secrets, shutil, subprocess as sp, sys, time, traceback, zipfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'pilot-v1'))
from frozen_trial import ROOT, extraction, ledger, require


def observe(url):
    root=Path(os.environ['PILOT_CHECK_DIR'])
    result={'stage':'observer_error'}
    try:
        m=re.fullmatch(r'(http://127\.0\.0\.1:[1-9]\d{0,4})/#([a-zA-Z0-9_-]{43})',url)
        require(m,'ORIGIN')
        args=dict(origin=m[1],grant=m[2],nonce=secrets.token_hex(3),temp=str(root),emp='A-sales',
                  profile=dict(owner='A-backup',host='A-test-linux'),online=os.environ['CHECK_MODEL']=='3',
                  business=os.environ['CHECK_PHASE']=='live')
        child=sp.run(['node',str(HERE/'operator.mjs')],input=ledger.canonical(args),capture_output=True,timeout=300)
        result=json.loads(child.stdout);result['exit']=child.returncode
    except Exception as e:result['reason']=type(e).__name__
    ledger.dump(root/'ui.json',result)


def exercise(tree,run,proof,model,business):
    env=dict(os.environ,WEY_DE_PROJECT_ROOT=str(ROOT),PILOT_CHECK_DIR=str(run),CHECK_MODEL=model,
             CHECK_PHASE='live' if business else 'draft',BROWSER=f'"{Path(sys.executable).as_posix()}" -IB -X utf8 "{Path(__file__).resolve().as_posix()}" --observe %s')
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


def verify(run,proof,doc,data,b,model,business):
    o=data['private'];win=data['windows'];p=doc['pins'];online=model=='3'
    require(data['mode']=='interactive' and data['private_result']['im_source']==p['cumora'],'IDENTITY')
    require(o['model']['kind']==('online' if online else 'local-ollama'),'MODEL_KIND')
    if not online:
        require(data['local_model']['remote_calls']==0 and data['local_model']['digest']=='65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b' and data['peer_entry']['closed'],'LOCAL_PIN')
    else:
        remote=data['online_model'];require(remote['name']=='gpt-6.2-sol' and remote['host']=='api.weytoken.com' and remote['limit']==4 and 'local_model' not in data and 'peer_entry' not in data,'MODEL_PIN')
        require(not o['peer_native']['sql'] and not o['peer_native']['member'],'PEER')
    if not business:
        require(not win['calls'] and not any(win['control'].values()) and not o['model']['origins'] and not o['native']['sql'] and not data['pin'] and 'worker' not in o and not b['sends'] and not proof['remote_reservations'],'DRAFT_ONLY')
        require((not remote['attempts'] and not remote['accepted']) if online else not data['local_model']['accepted'],'NO_DISPATCH');return
    roster=data['roster'];pin=data['pin'];ids=b['ids'];rows=b['chats']['owner'];gone=o['retired_in_session']
    require(o['ready']['digest']==o['worker']['digest']==pin==o['installed']['config_sha256'] and o['ready']['room']==roster['room'] and o['ready']['computer']==roster['computer'] and o['ready']['revision']==2 and o['worker_gone'] and o['native']['heartbeats']>0 and o['live_device']['last_seen']>o['native']['initial']['last_seen'],'DEPLOYMENT')
    require(o['package']['runtime_sha256']==p['runtime'] and (o['package']['service_sha256']==p['online']['sha256'] if online else o['package']['service_sha256'] in p['employees'].values()),'BYTE_BINDING')
    require([c['op'] for c in win['calls'] if c['op'] in ('apply','activate','retire')]==['apply','activate','retire'] and win['control']['frozen']==[[roster['tenant'],'A-sales',2,pin]],'OPERATIONS')
    sha=lambda s:hashlib.sha256(s.encode()).hexdigest()
    require(b['owner']=='A-backup' and b['historyAfter']==rows and len(rows)==4 and len(set(ids))==2 and [r['author'] for r in rows]==['A-backup','A-sales']*2 and ids==[r['id'] for r in rows[::2]]==[r['quote'] for r in rows[1::2]],'QUOTES')
    require(o['native']['sql']==o['native']['member']==[dict(id=r['id'],author=r['author'],quote=r['quote'],sha=sha(r['body'])) for r in rows],'SQL')
    turns=[v for k,v in o.items() if k.startswith('event_') and v.get('stage')=='turn']
    require([(t['mid'],t['history_pairs'],t['model_requests'],t['sdk_exit'],t['calls'])for t in turns]==[(ids[i],i,1,0,[])for i in range(2)],'SDK')
    require(o['model']['origins']==ids and o['model']['results']==[dict(mid=ids[i],text_sha=sha(rows[2*i+1]['body']))for i in range(2)],'ANSWERS')
    if online:
        require(o['text_only'] and proof['remote_reservations']==remote['accepted']==len(remote['attempts'])==2,'COUNT')
        for i,a in enumerate(remote['attempts']):
            expected=dict(origin=ids[i],question=sha(rows[2*i]['body']),history=[sha(r['body']) for r in rows[:2*i]])
            require(ledger.load(run/f'attempt-{i+1}.json')==expected and all(a[k]==v for k,v in expected.items()) and a['answer']==sha(rows[2*i+1]['body']),'ONLINE_CHAIN')
    require(b['retireHTTP']==200 and len(b['checks'])==6 and all('已核实' in s for s in b['checks']) and b['deniedStatus']==410 and gone['device_status']==401 and gone['history_count']==4 and all(v is True for k,v in gone.items() if k not in ('history_count','device_status')),'DEPARTURE')
    proof.update(quoted=len(ids),history=gone['history_count'],checks=b['checks'],device=gone['device_status'],stale=b['deniedStatus'])


def main(model,phase,archive,manifest):
    require(model in ('1','3') and phase in ('draft','live'),'INPUT')
    live=phase=='live';package=ROOT/'dist'/('WeyAi-DE-v1.0-pilot-'+archive[:16]+'.zip')
    spec=dict(archive_sha256=archive,manifest_sha256=manifest,model=model,phase=phase,
              inputs=[str(p.relative_to(ROOT).as_posix())for p in (Path(__file__).resolve(),HERE/'operator.mjs',HERE.parent/'pilot-v1/frozen_trial.py',package)])
    sig,ident=ledger.fingerprint(spec);require(ident['inputs'][spec['inputs'][-1]]==archive,'ARCHIVE')
    parent=ledger.RUNS/'pilot.provider.v1'/archive[:16]; run=parent/(model+'-'+phase+'-'+sig[:12])
    if live:
        drafts=[d for d in parent.glob(model+'-draft-*') if ledger.inspect_run(d)=='PASS' and ledger.load(d/'scene.json')['archive']==archive]
        require(drafts,'NEED_DRAFT')
        if model=='3':
            require(os.environ.get('WEY_DE_APPROVED_ONLINE_QA')=='two-text-turns','EXPLICIT_OPT_IN')
            require(not any(ledger.RUNS.glob('pilot.provider.v1/*/3-live-*/attempt-*.json')),'PRIOR_RESERVATION')
    run.mkdir(parents=True,exist_ok=False);print(run.relative_to(ROOT),flush=True)
    ledger.dump(run/'start.json',dict(identity=ident,fingerprint=sig,at=ledger.utc(),status='STARTED',command=['Start.cmd',model],scope='no PATH Ollama; text only'))
    proof=dict(archive=archive,mode=model,phase=phase,stage='extract');status='FAIL'
    try:
        with extraction(package,spec,proof) as (tree,doc):
            data,ui=exercise(tree,run,proof,model,live)
            verify(run,proof,doc,data,ui,model,live)
            require(all(ledger.digest(tree/k)==v for k,v in doc['files'].items()),'INPUT_DRIFT')
        require(proof['tree_removed'] and ledger.fingerprint(spec)[0]==sig,'CLEAN_OR_DRIFT')
        proof['stage']='done';status='PASS'
    except Exception as e:
        proof['failure']=str(e) if type(e) is AssertionError else type(e).__name__
        proof['sites']=[f'{Path(t.filename).name}:{t.lineno}' for t in traceback.extract_tb(e.__traceback__)[-4:]]
    finally:
        ledger.dump(run/'scene.json',proof)
        ledger.dump(run/'result.json',dict(status=status,exit_code=0 if status=='PASS' else 2,at=ledger.utc(),fingerprint=sig,start_sha256=ledger.digest(run/'start.json'),scene_sha256=ledger.digest(run/'scene.json')))
    print(status,proof);return 0 if status=='PASS' else 2

if __name__=='__main__':
    if sys.argv[1:2]==['--observe']:observe(sys.argv[2])
    else:sys.exit(main(*sys.argv[1:]))
