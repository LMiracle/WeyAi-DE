"""Audit the saved Docker run; --live also reads the existing stack. Never deploy, pair, restart or send a DM."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import accept_dialog as dialog
import lab
from bind_employee import PINS
from lab_resources import require,service,run
from verify_sql import compare_phases


def verify(evidence,live):
    def read(name):return json.loads((evidence/(name+'.json')).read_bytes())
    result=read('dialog'); install=read('release-installed'); old=read('installed'); new=read('reconnected')
    rev=result['release'];computer=result['computer']; assignment=result['assignment'];room=result['room']
    before=read('release-before'); approved=read('release-approved'); retry=read('release-reconciled')
    require(before['seat']['entries']==[] and before['view']['approved_by'] is None and before['view']['deployment'] is None,'NOT_FRESH')
    require(approved['response']['http']=={'status':200,'role':'publisher','operation':'approve'} and approved['readback']['deployment'] is None,'APPROVAL')
    for v in (approved['readback'],install['readback'],retry['response']):
        require(v['target']==lab.TARGET and v['digest']==rev and v['binding']==before['view']['binding'] and v['approved_by']=='docker-lab-publisher-A','RELEASE_AUTHORITY')
    require(install['seat']['archives']=={'runtime':PINS['active'],'employee':PINS['app']} and install['readback']['deployment']=='installed_verified' and install['readback']['im_online'] is None and [x['event'] for x in install['journal']['journal']]==['staged','approved','dispatch_reserved','installed_verified'],'INSTALL_RECEIPT')
    require([e['verb'] for e in retry['operations']]==['upload-runtime','upload-employee','apply','inspect','inspect'] and retry['unchanged_tree'] and retry['unchanged_journal'],'DEPLOY_REPLAY')
    require(old['worker']['id']==new['container']['id'] and old['worker']['image']==new['container']['image'] and old['worker']['started']!=new['container']['started'] and old['ready']['worker']!=new['ready']['worker'],'NOT_A_RESTART')
    require(all(v.get('im_online') is True and v['target']==lab.TARGET and v['release']==rev and v['computer']==computer for v in (old['ready'],new['ready'])) and new['scope']==old['local']['scope']==[[lab.TARGET,computer,assignment]],'IDENTITY_DRIFT')
    allrows=[]
    for n,(a,b) in enumerate(((104,207),(315,409)),1):
        pair=read(f'dm{n}.readback');accepted=read(f'dm{n}.accepted');mid=accepted['id'];rows=pair['messages'];got=dialog.message(rows,room,mid,dialog.q0.format(a,b),a+b)
        require(accepted['room']==room and got==rows and len(rows)==2 and pair['sdk']==dict(event='posted',room=room,origin=mid,reply=rows[1]['id'],sdk_exit=0),'DSH_TO_IM');allrows+=rows
    pg=compare_phases([read(k) for k in ('pg-dm1','pg-new-worker-ready','pg-new-heartbeat','pg-dm2')],allrows,computer,assignment)
    require(pg==result['postgres'] and result['local_model_delta']==dict(accepted=2,requests=2,rejected=0) and result['external_model_calls']==0,'DIALOG_PROOF')
    if live:
        current=lab.read_status();lab.require_installed(current);require(current['digest']==rev,'LIVE_RELEASE')
        user=dialog.imrun(service('im'),'history','A-backup',room);sql=lab.observer().read(computer,room);require(user==allrows and sql['rows']==read('pg-dm2')['rows'] and sql['seats'][0]['assignment']==assignment and sql['im_runs']==sql['im_llm']==0,'LIVE_HISTORY')
        worker=service('worker');require(dialog.snapshot(worker)==new['container'] and dialog.accept_presence(dialog.query(worker,dialog.PRESENCE),rev)==new['ready'],'LIVE_WORKER');counts=dialog.model_counts(service('relay'));require({k:counts[k]-old['model'][k] for k in counts}==result['local_model_delta'],'LIVE_MODEL')
    return dict(verified=True,live=live,release=rev,owner=result['owner'],computer=computer,messages=len(allrows),answers=[r['body'] for r in allrows if r['author']=='A-sales'],container_restart=True,external_model=False)


if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('evidence',type=Path);a.add_argument('--live',action='store_true');v=a.parse_args();print(json.dumps(verify(v.evidence,v.live),ensure_ascii=False))
