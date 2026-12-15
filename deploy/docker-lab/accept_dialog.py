"""Exercise the same locally approved installation across one Docker worker restart.

Start only after the persistent lab is installed, paired and healthy. No external LLM,
no republishing, no reset: each irreversible step creates an exclusive claim in the
specified evidence directory. Never rerun a claimed DM after ambiguous delivery.
"""
import argparse

import json
from pathlib import Path
import re
from dataclasses import dataclass
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
from bind_employee import checked_approved_tree
from lab_resources import ROOT,require,run,service
from verify_sql import compare_phases

OWNER='A-backup'; EMPLOYEE='A-sales'; q0='请汇总两笔合成金额：{}元和{}元，只返回合计。'; IM_DRIVER='/lab/im-client'
PRESENCE="""import json,socket
with socket.socket(socket.AF_UNIX) as s:
 s.settimeout(4);s.connect('/run/weyai-de/employee.sock');print(s.makefile('rb').readline(8192).decode(),end='')"""
LOCAL="""import json,sqlite3
with sqlite3.connect('file:/var/lib/weyai-de-worker/origins.sqlite?mode=ro',uri=True) as c:
 print(json.dumps(dict(scope=[json.loads(x[0]) for x in c.execute('SELECT value FROM scope')],origins=[list(x) for x in c.execute('SELECT room,id FROM origin ORDER BY rowid')],anchors=[list(x) for x in c.execute('SELECT room,id,seq FROM anchor ORDER BY room')])))"""


def pub_id(v):return type(v) is str and re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_-]{0,128}',v)


def snapshot(cid):
    def part(field):return run(['inspect','--format','{{'+field+'}}',cid]).decode().strip()
    return dict(id=cid,image=part('.Image'),started=part('.State.StartedAt'),status=part('.State.Status'),service=part('index .Config.Labels "com.docker.compose.service"'))


def query(cid,arg):return json.loads(run(['exec','--user','65534:65534',cid,'/usr/bin/python3','-IB','-c',arg],timeout=12))


def wait(f,sec,tag):
    end=time.monotonic()+sec
    while time.monotonic()<end:
        try:
            value=f()
            if value is not None: return value
        except (RuntimeError,ValueError,OSError): pass
        time.sleep(1.2)
    raise RuntimeError(tag)


def accept_presence(v,release):
    if not (isinstance(v,dict) and v.get('im_online') is True and v.get('release')==release and v.get('target',{}).get('tenant')=='A' and v['target'].get('employee')==EMPLOYEE and pub_id(v.get('computer')) and re.fullmatch('[0-9a-f]{32}',v.get('worker',''))): return None
    return {k:v[k] for k in ('release','im_online','target','computer','worker')}


def imrun(im,*args):return json.loads(run(['exec',im,IM_DRIVER,*args],timeout=25))


def model_counts(cid):
    code="import http.client as h,json; c=h.HTTPConnection('127.0.0.1',18444,timeout=3);c.request('GET','/audit'); r=c.getresponse();assert r.status==200;print(json.dumps(json.loads(r.read(256))));c.close()"
    counts=query(cid,code)
    require(set(counts)=={'requests','accepted','rejected'} and all(type(v) is int and v>=0 for v in counts.values()),'MODEL_AUDIT')
    return counts


def message(rows,room,mid,question,total):
    require(type(rows) is list,'HISTORY_SHAPE')
    origins=[r for r in rows if r.get('id')==mid and r.get('room')==room and r.get('author')==OWNER and r.get('body')==question]
    replies=[r for r in rows if r.get('quote')==mid and r.get('room')==room and r.get('author')==EMPLOYEE]
    if not origins or not replies: return None
    require(len(origins)==len(replies)==1 and pub_id(replies[0].get('id')) and replies[0]['body']==f'合计{total}元。','DUPLICATE_OR_WRONG_REPLY')
    return [{k:r.get(k) for k in ('id','room','author','body','quote')} for r in (origins[0],replies[0])]


def posted(cid,mid,rid,room):
    fields=('event','room','origin','reply','sdk_exit'); values=[]
    for line in run(['logs','--tail','200',cid]).decode('utf-8','replace').splitlines():
        try: x=json.loads(line)
        except ValueError:continue
        if isinstance(x,dict) and x.get('event')=='posted' and x.get('origin')==mid:values.append({k:x.get(k) for k in fields})
    require(values==[dict(event='posted',room=room,origin=mid,reply=rid,sdk_exit=0)],'MISSING_CORRELATED_DSH_EXIT');return values[0]


def save_new(path, data):
    with path.open('x',encoding='utf8') as f: json.dump(data,f,ensure_ascii=False,indent=2);f.write('\n')


@dataclass(frozen=True)
class Observer:
    container: str
    argv: tuple

    def read(self,device,room):
        require(pub_id(device) and pub_id(room),'SQL_SELECTOR')
        sql=Path(__file__).with_name('observe_dialog.sql').read_bytes()
        return json.loads(run(['exec','-i',*self.argv[:2],self.container,*self.argv[2:],'-XAtqw','-v','ON_ERROR_STOP=1','-v','device='+device,'-v','room='+room],data=sql,timeout=12))


def active_heartbeat(pg,computer,assignment,room,after):
    r=pg.read(computer,room); seats=r['seats']
    if len(seats)!=1:return None
    s=seats[0]
    if not (s['active'] is True and s['assignment']==assignment and s['computer']==computer and s['version']=='weyai-de-resident/1' and type(s.get('last_seen')) in (int,float) and s['last_seen']>after):return None
    return r


def execute(release, evidence, pg):
    require(evidence.resolve().parent==ROOT/'qa/evidence' and re.fullmatch(r'docker-three-end-[a-f0-9]{16}',evidence.name),'EVIDENCE_ID')
    evidence.mkdir(exist_ok=True);require(not any(evidence.glob('*.claim.json')),'PRIOR_OPERATION_RECONCILE_ONLY')
    tree=checked_approved_tree(release); require(tree['owner']==OWNER,'OWNER');worker,im,srv=(service(k) for k in ('worker','im','server'))
    ready=lambda:accept_presence(query(worker,PRESENCE),release); start=wait(ready,65,'WORKER_NOT_READY');before=snapshot(worker);baseline=query(worker,LOCAL);scope=baseline['scope']; require(len(scope)==1 and scope[0][:2]==[tree['target'],start['computer']] and pub_id(scope[0][2]),'DEVICE_ASSIGNMENT')
    pre=pg.read(start['computer'],'lab-no-such-room');require(len(pre['seats'])==1 and pre['seats'][0]['assignment']==scope[0][2] and pre['im_runs']==pre['im_llm']==0,'PG_NOT_READY')
    relay=service('relay');initial_counts=model_counts(relay)
    save_new(evidence/'installed.json',dict(tree=tree,ready=start,worker=before,im=snapshot(im),server=snapshot(srv),local=baseline,relay=snapshot(relay),model=initial_counts));observed=[];stages=[]
    for n,(a,b) in enumerate(((104,207),(315,409)),1):
        if n==2:
            save_new(evidence/'restart.claim.json',dict(worker=worker,prior_generation=start['worker']));run(['restart','--time','12',worker],timeout=80)
            require(service('worker')==worker and service('im')==im and service('server')==srv and service('relay')==relay,'CONTAINER_REPLACED');after=snapshot(worker)
            again=wait(lambda:v if (v:=ready()) and v['worker']!=start['worker'] else None,75,'RECONNECT_TIMEOUT');require(again['computer']==start['computer'] and again['target']==start['target'] and before['image']==after['image'] and before['started']!=after['started'] and query(worker,LOCAL)==previous,'RESTART_STATE')
            mark=pg.read(start['computer'],observed[0]['room']);stages.append(mark);save_new(evidence/'pg-new-worker-ready.json',mark)
            hb=wait(lambda:active_heartbeat(pg,start['computer'],scope[0][2],observed[0]['room'],mark['observed']),70,'NO_NEW_DB_HEARTBEAT');stages.append(hb);save_new(evidence/'pg-new-heartbeat.json',hb)
            known=imrun(im,'history',OWNER,observed[0]['room']);require(message(known,observed[0]['room'],observed[0]['messages'][0]['id'],q0.format(104,207),311)==observed[0]['messages'],'HISTORY_LOST');save_new(evidence/'reconnected.json',dict(container=after,ready=again,scope=scope,history_preserved=True))
        question=q0.format(a,b);save_new(evidence/f'dm{n}.claim.json',dict(owner=OWNER,question=question,release=release))
        sent=imrun(im,'dm',OWNER,question); room,mid=sent['room'],sent['id'];require(pub_id(room) and pub_id(mid),'IM_SEND_RECEIPT');save_new(evidence/f'dm{n}.accepted.json',dict(room=room,id=mid));
        pair=wait(lambda:message(imrun(im,'history',OWNER,room),room,mid,question,a+b),90,'OWNER_DID_NOT_RECEIVE_REPLY');proof=wait(lambda:posted(worker,mid,pair[1]['id'],room),12,'DSH_EXIT_NOT_OBSERVED');previous=query(worker,LOCAL)
        require(previous['scope']==scope and previous['origins'].count([room,mid])==1 and any(row[:2]==[room,pair[1]['id']] for row in previous['anchors']),'LOCAL_CORRELATION');observed.append(dict(room=room,messages=pair,sdk=proof));save_new(evidence/f'dm{n}.readback.json',observed[-1])
        db=wait(lambda:active_heartbeat(pg,start['computer'],scope[0][2],room,pre['observed']),70,'NO_ACTIVE_DB_HEARTBEAT');stages.append(db);save_new(evidence/f'pg-dm{n}.json',db)
    require(observed[0]['room']==observed[1]['room'] and observed[0]['messages'][0]['id']!=observed[1]['messages'][0]['id'],'NOT_SAME_DIALOG');result=dict(status='PASS_DOCKER_OWNER_DM_AND_EMPLOYEE_RESTART',release=release,computer=start['computer'],assignment=scope[0][2],room=observed[0]['room'],owner=OWNER,local_provider='scripted',external_model_calls=0,guest_os_reboot=False)
    result['postgres']=compare_phases(stages,observed[0]['messages']+observed[1]['messages'],start['computer'],scope[0][2]);counts=model_counts(relay);result['local_model_delta']={k:counts[k]-initial_counts[k] for k in counts};require(result['local_model_delta']=={'requests':2,'accepted':2,'rejected':0},'MODEL_COUNT_MISMATCH');save_new(evidence/'dialog.json',result);print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('release');a.add_argument('evidence',type=Path)
    a.add_argument('--pg-service',required=True);a.add_argument('--pg-os-user',required=True);a.add_argument('--pg-role',required=True);a.add_argument('--pg-db',required=True);a.add_argument('--pg-socket',required=True);a.add_argument('--pg-port',type=int,required=True);a.add_argument('--psql',default='psql')
    v=a.parse_args();pg=Observer(service(v.pg_service),('--user',v.pg_os_user,v.psql,'-U',v.pg_role,'-d',v.pg_db,'-h',v.pg_socket,'-p',str(v.pg_port)));execute(v.release,v.evidence.resolve(),pg)
