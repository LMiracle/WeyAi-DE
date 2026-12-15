"""Separate single-use acceptance for the fixed employee. No retry on any prior attempt."""
import os,sys,traceback
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from scene import ROOT,ledger,require,extraction,verify
from repair_browser import exercise
ARCHIVE='58fd7ab8478a53184114a8f03c00bfc7e2e0219ba044a0ee59761b593e08f6f2'
MANIFEST='2ff4839a6a4e8543893ac91ef1d786e4fad82611925506395a9717b913ddd75d'
BASE=ledger.RUNS/'pilot.provider.v1'
PARENT=BASE/ARCHIVE[:16]
OLD='7e9df74c74e601df/3-live-7ee0697d8b72'
DRAFT={'1':('1-draft-0ff341355a57','7ee9675251c8987c7d709e06ccf0004861edfdab14237657a3fa5081950cbe5f'),
       '3':('3-draft-b401714be0fb','3255b5502d713daeaf5bf46869852049a64016181f830d826458056cb0effc36')}


def validate(model,archive,manifest):
    require(model in DRAFT and archive==ARCHIVE and manifest==MANIFEST,'ARTIFACT')
    if model=='3':
        require(os.environ.get('WEY_DE_APPROVED_ONLINE_QA')=='repair-58fd7ab8-two-new-texts','OPT_IN')


def draft(model):
    name,pin=DRAFT[model];d=PARENT/name
    require(ledger.inspect_run(d)=='PASS' and ledger.digest(d/'result.json')==pin,'DRAFT')
    s=ledger.load(d/'scene.json');r=ledger.load(d/'result.json')
    require(r['scene_sha256']==ledger.digest(d/'scene.json') and r['exit_code']==0 and
            s['archive']==ARCHIVE and s['manifest']==MANIFEST and s['mode']==model and s['phase']=='draft' and
            s['tree_removed'] and s['no_ollama_on_path'] and s['receipt']==ledger.digest(d/'receipt.json') and
            s['remote_reservations']==0,'DRAFT_SCOPE')
    return d


def previous(base):
    d=base/OLD
    require(set(base.glob('*/3-live-*'))=={d},'PRIOR_RUNS')
    require(set(base.rglob('attempt-*.json'))=={d/'attempt-1.json',d/'attempt-2.json'},'PRIOR_COUNT')
    require(ledger.inspect_run(d)=='FAIL' and ledger.digest(d/'result.json')=='bb871b7bfb00c32797df1dbcf3a26f240ebad8ae5d0179617fb78032fb04c907' and
            ledger.digest(d/'receipt.json')=='ba5a45ead4696525ce2df3a2034a80270895199c7a05826dbcacd8eae537a46c','PRIOR_PROOF')
    prior=ledger.load(d/'receipt.json')['online_model']
    require(prior['accepted']==len(prior['attempts'])==2,'PRIOR_UNKNOWN')
    for i,a in enumerate(prior['attempts'],1):
        require(ledger.load(d/f'attempt-{i}.json')=={k:a[k]for k in ('origin','question','history')} and a['answer'],'PRIOR_RESERVATION')
    return d


def claim(parent,model):
    folder=parent/(model+'-live-retirement-v2')
    folder.mkdir(exist_ok=False)
    return folder


def main(model):
    validate(model,ARCHIVE,MANIFEST)
    pkg=ROOT/'dist'/('WeyAi-DE-v1.0-pilot-'+ARCHIVE[:16]+'.zip')
    dep=draft(model)
    deps=[HERE/'scene.py',HERE/'repair_browser.py',HERE/'repair_operator.mjs',Path(__file__).resolve(),HERE.parent/'pilot-v1/frozen_trial.py',
          dep/'result.json',dep/'scene.json',dep/'receipt.json',pkg]
    if model=='3':
        d=previous(BASE)
        deps.extend(d/f for f in ('result.json','receipt.json','attempt-1.json','attempt-2.json'))
    spec=dict(model=model,phase='live',archive_sha256=ARCHIVE,manifest_sha256=MANIFEST,
              inputs=[p.relative_to(ROOT).as_posix()for p in deps],max_outbound=2 if model=='3' else 0,
              case='New synthetic text task and contextual follow-up, quoted replies, then retirement')
    sig,ident=ledger.fingerprint(spec)
    require(ident['inputs'][pkg.relative_to(ROOT).as_posix()]==ARCHIVE,'ARCHIVE')
    run=claim(PARENT,model)
    ledger.dump(run/'start.json',dict(identity=ident,fingerprint=sig,at=ledger.utc(),status='STARTED',command=['Start.cmd',model],scope=spec['case']))
    proof=dict(archive=ARCHIVE,mode=model,phase='live',stage='extract');status='FAIL'
    print(run.relative_to(ROOT),flush=True)
    try:
        with extraction(pkg,spec,proof) as (tree,doc):
            data,ui=exercise(tree,run,proof,model,True)
            require(ui.get('fixture')=='58fd7ab8-'+model,'WRONG_SCENE')
            verify(run,proof,doc,data,ui,model,True)
            if model=='3':
                require(len(list(BASE.rglob('attempt-*.json')))==4,'CAMPAIGN_COUNT')
            else:
                require(proof['remote_reservations']==0 and data['local_model']['accepted']==2,'LOCAL_COUNT')
            require(all(ledger.digest(tree/k)==v for k,v in doc['files'].items()),'INPUT_DRIFT')
        require(proof['tree_removed'] and ledger.fingerprint(spec)[0]==sig,'CLEAN_OR_DRIFT')
        proof['stage']='done';status='PASS'
    except Exception as e:
        proof['failure']=str(e) if type(e) is AssertionError else type(e).__name__
        proof['sites']=[f'{Path(t.filename).name}:{t.lineno}'for t in traceback.extract_tb(e.__traceback__)[-4:]]
    finally:
        ledger.dump(run/'scene.json',proof)
        ledger.dump(run/'result.json',dict(status=status,exit_code=0 if status=='PASS' else 2,at=ledger.utc(),fingerprint=sig,
            start_sha256=ledger.digest(run/'start.json'),scene_sha256=ledger.digest(run/'scene.json'),
            evidence={f.name:ledger.digest(f)for f in run.glob('*.json')}))
    print(status,proof);return 0 if status=='PASS' else 2

if __name__=='__main__':sys.exit(main(*sys.argv[1:]))
