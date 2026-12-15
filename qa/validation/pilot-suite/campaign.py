"""One trial per ledger reservation; never touch an operator's extraction."""
import os, re, shutil, subprocess as sp, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'pilot-v1'))
from frozen_trial import ROOT, attempt, extraction, require, ledger


def previous(folder, spec, business):
    base = ROOT/folder
    require(ledger.inspect_run(base)=='PASS', 'PREREQUISITE')
    first=ledger.load(base/'start.json')
    fp,identity=ledger.fingerprint(first['identity']['gate'])
    require(first['identity']==identity and fp==base.name, 'PREREQUISITE_DRIFT')
    if not business:
        build=ledger.load(base/'package.json')
        require(all(build[k]==spec[k] for k in ('archive_sha256','manifest_sha256')), 'BUILD_PIN')
    else:
        draft=ledger.load(base/'scene.json')
        require(draft['mode']==spec['mode'] and not draft['business'] and draft['stage']=='done' and
                draft['tree_removed'] and draft['archive']==spec['archive_sha256'] and
                draft['manifest']==spec['manifest_sha256'] and draft['receipt']==ledger.digest(base/'receipt.json'), 'DRAFT_PIN')


def start(tree, run, proof, team, business):
    cmd=[os.environ['COMSPEC'],'/d','/c','Start.cmd']
    env=os.environ.copy()
    if business:
        cmd.append('--team-smoke' if team else '--smoke')
    else:
        observer=HERE.parent/('team-v02' if team else 'pilot-v1')/'test_handoff.py'
        env['TEAM_CHECK_DIR' if team else 'PILOT_CHECK_DIR']=str(run)
        env['BROWSER']=f'"{Path(sys.executable).as_posix()}" -IB -X utf8 "{observer.as_posix()}" --observe %s'
    proof['stage']='start'
    with sp.Popen(cmd,cwd=tree,env=env,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE) as proc:
        if not business:
            # Select the mode first. Only release the application after its draft has rendered.
            proc.stdin.write(b'2\r\n' if team else b'\r\n');proc.stdin.flush()
            deadline=time.monotonic()+235
            while proc.poll() is None and not (run/'draft.json').is_file() and time.monotonic()<deadline:
                if any(tree.glob('qa/validation/*/evidence/*/receipt.json')):break
                time.sleep(.15)
        output,err=proc.communicate(input=b'' if business else b'\r\n',timeout=530 if business else 95)
    proof.update(exit=proc.returncode,checked=b'Pilot files verified' in output,stderr_bytes=len(err),
                 selected=(b'MODE: team' if team else b'MODE: pilot') in output)
    tag=rb'team evidence: (qa/validation/team-v02/evidence/[a-f0-9]{16})' if team else rb'pilot evidence: (qa/validation/pilot-v1/evidence/[a-f0-9]{16})'
    marker=re.findall(tag,output)
    if len(marker)!=1:
        proof['check_failed']=b'Pilot package check failed' in output
        raise AssertionError('NO_SCENE')
    src=tree/marker[0].decode('ascii')/'receipt.json'
    require(src.is_file() and src.resolve()==src, 'NO_RECEIPT')
    shutil.copyfile(src,run/'receipt.json')
    data=ledger.load(run/'receipt.json')
    proof.update(stage='audit',receipt=ledger.digest(run/'receipt.json'),cleanup=data.get('cleanup'),
                 private_exit=data.get('private_exit'),error=data.get('error'),private_error=data.get('private_error'),
                 ui=data.get('browser',{}).get('stage'),model=data.get('local_model',{}).get('accepted'))
    require(proof['checked'] and proof['selected'] and data['exit']==data['private_exit']==proc.returncode==0,'PROCESS_EXIT')
    require(data['closed'] and all(data['cleanup'][k] for k in ('slot','scope','windows','local_model')) and
            all(data[k]['closed'] for k in ('member_entry','peer_entry')), 'CLEANUP')
    return data


def audit_team(data, pins, proof):
    o,b=data['private'],data['browser']
    require(data['team_verified'] and b['stage']=='done' and b['sends']==10,'TEAM_SCENE')
    ids=b['ids']; rows=b['chats']['owner']; q,a=b['greeting']
    require(rows==b['chats']['peer'] and len(rows)==16 and len(o['direct_history'])==2,'RELOAD')
    require(len({item['id'] for item in rows+[q,a]})==18,'ROOM_SEPARATION')
    questions={r['id']:r['body'] for r in rows}
    require([questions[ids[i]] for i in (1,2,5,7)]==['@A-finance 请核对本周退款额。','财务，帮我核对本周退款','这份表是财务做的','@A-backup 请复核本周退款额。'],'ADDRESSING')
    calls={};origins={}
    for role,expected in [('A-sales',[0,3]),('A-finance',[1,2,3])]:
        pkg=o[role+'_package'];sha=pkg['archive']
        require(pins['team']['dist/team-v02-'+role+'-'+sha[:16]+'.zip']==sha and pkg['runtime']==pins['runtime'],'EMPLOYEE_PIN')
        require(pkg['installed']['config_sha256']==o['workers'][role]['digest']==data['pins'][role] and o['gone'][role],'INSTALL')
        turns=[r for r in o[role+'_events'] if r['stage']=='turn']
        require(all(t['runtime_name']=='deepseek-harness-sdk-runtime' and t['sdk_exit']==0 for t in turns),'LIVE_SDK')
        mids=[t['mid'] for t in turns for call in t['calls']]
        require(mids==[ids[i] for i in expected], 'UNADDRESSED_TOOL')
        calls[role]=[mids.count(m) for m in ids];origins[role]=len(o['models'][role]['origins'])
    require(not any(r['quote'] in {ids[i] for i in (5,6,7)} for r in rows),'NEGATIVE_REPLY')
    proof.update(calls_by_question=calls,local_by_role=origins,group_history=len(rows),direct_history=2,
                 direct_reply=a['quote']==q['id'],both_stopped=all(o['gone'].values()))


def audit_sales(data,pins,proof):
    o,b=data['private'],data['browser'];off=o['retired_in_session']
    require(data['pilot_verified'] and b['stage']=='done' and b['historyAfter']==b['chats']['owner'],'SALES_SCENE')
    require(o['package']['runtime_sha256']==pins['runtime'] and
            {o['maintenance_'+str(i)]['after']['package']['sha256'] for i in range(1,5)}==set(pins['employees'].values()),'SALES_PIN')
    require(b['retireHTTP']==200 and b['deniedStatus']==410 and off['device_status']==401 and len(b['checks'])==6 and
            all('已核实' in row for row in b['checks']) and off['worker_gone'] and off['workspace_absent'],'RETIRE')
    proof.update(history=len(b['historyAfter']),checks=b['checks'],device=off['device_status'],stale_write=b['deniedStatus'])


def launch(key):
    run,package,spec=attempt(key)
    team=spec['mode']=='team';business=spec['business']
    proof=dict(archive=spec['archive_sha256'],stage='prior',mode=spec['mode'],business=business)
    try:
        previous(spec['prerequisite'],spec,business)
        proof['stage']='extract'
        with extraction(package,spec,proof) as (tree,doc):
            data=start(tree,run,proof,team,business)
            o=data['private'];local=data['local_model']
            require(data['private_result']['im_source']==doc['pins']['cumora'] and
                    local['remote_calls']==0 and local['digest']==spec['model_digest'],'RUNTIME')
            if business:
                (audit_team if team else audit_sales)(data,doc['pins'],proof)
            else:
                require(ledger.load(run/'draft.json')=={'status':'DRAFT_ONLY'} and not list(run.glob('headless-*')),'PAINT')
                require(data['mode']=='interactive' and not data['windows']['calls'] and not any(data['windows']['control'].values())
                        and local['accepted']==0 and 'worker' not in o and 'workers' not in o,'DRAFT_ONLY')
                if team:
                    require(not data['pins'] and not o['group_sql'] and not o['direct_history'] and
                            all(not m['origins'] for m in o['models'].values()),'EMPTY_TEAM')
                else:
                    require(data['pin'] is None and not o['model']['origins'],'EMPTY_SALES')
            require(all(ledger.digest(tree/k)==v for k,v in doc['files'].items()),'CHANGED_DURING_RUN')
        require(proof['tree_removed'],'TREE')
        proof['stage']='done'
    except Exception as exc:
        import traceback
        proof['failure']={'type':type(exc).__name__,'sites':[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(exc.__traceback__)[-5:]]}
        if isinstance(exc,AssertionError) and re.fullmatch('[A-Z_]+',str(exc)):proof['failure']['code']=str(exc)
        raise
    finally:
        ledger.dump(run/'scene.json',proof)
