"""D4: two independent signed installations in one private Cumora workspace, connected by bounded stdio."""
from contextlib import ExitStack, closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess as sp
import sys
from threading import Thread
import traceback


HERE = Path(__file__).resolve().parent
QA = HERE.parents[1]/'qa/validation'
sys.path[:0]=[str(HERE),str(HERE.parent/'sales')]
import sales_model as model,team_bundle as payload
from member_rooms import bind
from contextlib import contextmanager
import time
import hashlib
sys.path.insert(0, str(QA/'tenant-windows-chat'))
import guest as prior  # loaded as a module, not a second admin process
from store import Problem

f, rt, need = prior.f, prior.rt, prior.need
EMP, OWNER, HOST, WORKSPACE = prior.EMPLOYEE, prior.OWNER, prior.HOST, prior.WORKSPACE
UID = prior.UID
LIMIT = 8192
PEER="A-peer"
def reply(**obj):
    print('@rpc '+json.dumps(obj, separators=(',', ':')), flush=True)


def frame():
    raw = sys.stdin.buffer.readline(LIMIT+1)
    need(raw and len(raw) <= LIMIT and raw.endswith(b'\n'), 'CONTROL_FRAME')
    obj = json.loads(raw)
    need(type(obj) is dict, 'CONTROL_FRAME')
    return obj


def select_binding(req,emp,base):
    need(set(req) == {'op','approval'} and req['op'] == 'bind', 'CONTROL_BIND')
    a = req['approval']
    need(set(a) == {'target','authorized','revision','public'} and type(a['revision']) is int and a['revision'] > 0
         and all(type(a[k]) is str and re.fullmatch('[a-f0-9]{64}',a[k]) for k in ('authorized','public')), 'CONTROL_APPROVAL')
    t = a['target']
    need(set(t) == {'tenant','employee','workspace','host','instance'} and
         (t['tenant'],t['employee'],t['workspace'],t['host']) == (f.ORG,emp,WORKSPACE,payload.HOSTS[emp]) and
         re.fullmatch('inst-[a-f0-9]{32}',t['instance']), 'CONTROL_TARGET')
    key = rt.sha(rt.encode([f.ORG,emp]))
    with closing(sqlite3.connect((base/key/'registration.sqlite').as_uri()+'?mode=ro',uri=True)) as db:
        rows = db.execute('SELECT reg,active FROM seat').fetchall()
    need(len(rows) == 1 and rows[0][1] is None and json.loads(rows[0][0]) ==
         dict(target=t, public=a['public'], digest=a['authorized'], revision=a['revision']), 'ORIGINAL_PREINSTALL_AUTHORIZATION')
    reply(ok={'bound': True})
    return a, key


def install_observations(base, key, approval):
    slot = base/key
    leaf = slot/approval['authorized']/'onboarding-config.json'
    data = {k:f.identity(p) for k,p in [('base',base),('slot',slot),('config',leaf)]}
    need(all(v['uid'] == UID for v in data.values()) and rt.w.file_sha(leaf) == approval['authorized'], 'ORIGINAL_INSTALL')
    return data


from company import company,devices
BASE={'A-sales':Path('/tmp/windows-profile-import'),'A-finance':Path('/tmp/finance-profile-import')}


def unmount(jail):
    base=jail/'seats'/f'departure-qa-{UID}'/'.weyai-de-profiles'
    for path in (base/'r',base):
        if os.path.ismount(path):sp.run(['/usr/bin/umount','--',str(path)],check=True,timeout=10,stderr=sp.DEVNULL)


def activate(stack,root,im,emp,a,key,port):
    directory=root/emp;directory.mkdir(mode=0o700)
    jail=directory/'broker';jail.mkdir();jail.chmod(0o755)
    stack.callback(unmount,jail)
    device,token=im.devices[emp]
    facts=install_observations(BASE[emp],key,a)
    files=payload.read(emp)
    seat,frozen=prior.materialize(jail,BASE[emp],dict(approval=a,installed=None,inodes=facts),
                                  employee=emp,service_bytes=files)
    need(payload.allowed(emp,frozen,im.group),'TEAM_SCOPE')
    seat.computer,seat.room=device,im.rooms[emp]
    seat.cfg=dict(target=a['target'],revision=a['revision'],digest=a['authorized'],public=a['public'],
                  computer=device,room=seat.room,user=seat.user,im_base=f'http://127.0.0.1:{im.port}',
                  model_base=f'http://127.0.0.1:{port}/v1')
    payload.install(jail,seat,files,im.group,f.private_file)
    f.private_file(seat.registry/(key+'.json'),rt.encode(seat.cfg))
    f.private_file(seat.registry/(key+'.device'),token.encode())
    stack.enter_context(prior.strict_broker(directory,seat))
    result=seat.call('inspect',a['target'],a['revision'],a['authorized'])
    need(result['config_sha256']==a['authorized'],'PRIVATE_INSTALL_READBACK')
    rt.emit('observation',{emp+'_package':dict(archive=payload.PINS[emp],runtime=rt.ARCHIVE_SHA,
        target=a['target'],config=facts['config'],installed=result,group=im.group)})
    return seat,facts


def observe(seat,facts,emp):
    worker=f.worker_identity(seat)
    root=Path('/proc')/str(worker['pid'])/'root'
    visible=root/'profile-slot';disk=visible/seat.digest/'onboarding-config.json'
    need(f.identity(visible)==f.identity(seat.slot) and f.identity(disk)==facts['config'] and
         rt.w.file_sha(disk)==seat.digest and os.statvfs(visible).f_flag & os.ST_RDONLY,'WORKER_ORIGINAL_INSTALL')
    measured={}
    for n,raw in payload.read(emp).items():
        src=root/('de-data' if n.endswith('.csv') else 'svc')/n
        if n in ('tenant_activation.py','tenant_launch.py','tenant_retire.py','tenant_im_departure.py'):continue
        need(src.read_bytes()==raw and os.statvfs(src).f_flag & os.ST_RDONLY,'RUNNING_BYTES')
        measured[n]=rt.sha(raw)
    grant=json.loads((root/'de-deployment/grants.json').read_bytes())
    need(grant['enabled'] and grant['employee_id']==emp and grant['instance_id']==seat.cfg['target']['instance'] and
         grant['org_id']==f.ORG and grant['revision']==seat.cfg['revision'] and grant['datasets']==['weekly-sales'],'DATA_GRANT')
    return dict(worker,digest=seat.digest,config=f.identity(disk),readonly=True,files=measured,grant=grant)


def events(seat):
    path=seat.state/'progress.sqlite'
    if not path.is_file():return []
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='trace'").fetchone():return []
        return [json.loads(row[0]) for row in db.execute('SELECT entry FROM trace ORDER BY n')]


def read_history(im):
    def compact(rows):
        return [dict(id=m['id'],author=m['author'],quote=m['quote'],sha=rt.sha(m['body'].encode())) for m in rows]
    direct=compact(im.view(OWNER,im.dm))
    need(direct==compact(im.sql(im.dm)),'DIRECT_HISTORY_DRIFT')
    rt.emit('observation',{'direct_history':direct})
    db=compact(im.sql(im.group))
    for actor in (OWNER,PEER):
        view=compact(im.view(actor,im.group));need(view==db,'HISTORY_DRIFT')
        rt.emit('observation',{actor+'_history':view})
    rt.emit('observation',{'group_sql':db,'final_devices':devices(im),'heartbeats':rt.heartbeat_count(im),
                           'first':im._query("SELECT coalesce(json_agg(json_build_array(root,author,reply)), '[]'::json) FROM de_team_first WHERE company_id='A' AND conversation_id=:'r'",r=im.group)})


def sessions(im,stack):
    demo=HERE.parents[1]/'demo';sys.path.insert(0,str(demo))
    endpoints={}
    for actor in (OWNER,PEER):
        web=f.load('_team_'+actor,demo/'live_web_inner.py');web.ACTOR=actor
        endpoints[actor]=bind(web.NativeWeb,im,actor)
        stack.callback(endpoints[actor].close)
    return endpoints


def control(root,im,boxes,ports,smoke,nonce):
    approved={};seats={};workers={};writes=0;observations={};checked=False
    with ExitStack() as stack:
        native=sessions(im,stack)
        reply(ok=dict(group=im.group,devices={e:dict(computer=im.devices[e][0],room=im.rooms[e]) for e in BASE}))
        try:
            while True:
                q=frame();op=q.get('op')
                if q=={'op':'finish'}:
                    reply(ok={'finished':True});break
                if q=={'op':'model_take'}:
                    from control import take_model
                    reply(ok=take_model(boxes));continue
                if op=='model_finish':reply(ok=boxes[q['employee']].finish(q));continue
                if op=='bind':
                    emp=q['approval']['target']['employee']
                    need(emp in BASE and emp not in approved,'REGISTER_ONCE')
                    approved[emp]=select_binding(q,emp,BASE[emp]);continue
                if q=={'op':'online'}:
                    reply(ok=dict(ready=set(workers)==set(BASE) and all(not f.worker_gone(w) for w in workers.values())));continue
                if op=='native_web' and set(workers)==set(BASE):
                    actor=q.pop('member',None)
                    if actor not in native:reply(ok=dict(status=403));continue
                    endpoint=native[actor]
                    room=endpoint.destination(q)
                    send=room is not None
                    if send and (writes>=32 or not endpoint._allowed('POST',q['target'],'',q.get('body'))):
                        reply(ok=dict(status=409,body=dict(error='TURN_NOT_AVAILABLE')));continue
                    result=endpoint.handle(q)
                    if send and result.get('status')==202:
                        writes+=1;mid=im._id(result['body']['id'])
                        saved,=[m for m in im.view(actor,room) if m['id']==mid]
                        need(saved['author']==actor and saved['body']==q['body']['body'] and saved['quote']==q['body'].get('quotedMessageId'),'NATIVE_ATTRIBUTION')
                        if not saved['quote']:
                            for employee in endpoint.consumers(room):boxes[employee].admit(mid,saved['body'])
                    reply(ok=result);continue
                if smoke and q=={'op':'conflicts'} and not checked and set(workers)==set(BASE):
                    checked=True;read_history(im)
                    audit=f.load('_team_conflict',QA/'team-v02/conflict.py')
                    audit.run(im,nonce,rt,lambda:events(seats[EMP][0]),boxes,frame,reply,native)
                    reply(ok=dict(verified=True));continue
                core={'op','target','revision','digest'};emp=q['target']['employee']
                a,key=approved[emp];binding=(a['target'],a['revision'],a['authorized'])
                need(op in ('activate','presence') and set(q)==(core|{'ticket','signature'} if op=='activate' else core)
                     and type(q['revision']) is int and (q['target'],q['revision'],q['digest'])==binding,'CONTROL_EXACT_SEAT')
                if op=='activate':
                    t=q['ticket']
                    need(emp not in seats and (t['target'],t['revision'],t['digest'])==binding and
                         (t['computer'],t['room'])==(im.devices[emp][0],im.rooms[emp]),'CONTROL_TICKET')
                    seats[emp]=activate(stack,root,im,emp,a,key,ports[emp])
                if emp not in seats:reply(ok={'im_online':None});continue
                seat,facts=seats[emp]
                try:result=seat.call(op,*binding,**{k:q[k] for k in set(q)-core})
                except Problem as exc:reply(error=dict(status=exc.status,code=exc.code));continue
                if op=='presence' and result.get('im_online') and emp not in workers:
                    workers[emp]=observe(seat,facts,emp);observations[emp]=result
                    rt.emit('observation',{'workers':workers,'ready':observations})
                reply(ok=result)
        finally:
            for emp,(seat,_) in seats.items():
                rt.emit('observation',{emp+'_events':events(seat)})
            if not checked:read_history(im)
    gone={emp:f.worker_gone(w) for emp,w in workers.items()}
    rt.emit('observation',{'gone':gone});need(all(gone.values()),'WORKER_LEAK')


def main(action,nonce,mode="private"):
    need(mode in ("browser-smoke","member-web"),"ENTRY_MODE")
    from tempfile import TemporaryDirectory
    need(action == 'accept' and re.fullmatch('[a-f0-9]{16}',nonce), 'GUEST_INPUT')
    scope = f'/system.slice/weyai-tenant-runtime-{nonce}.scope'
    need(Path('/proc/self/cgroup').read_text().strip() == '0::'+scope and
         Path('/sys/fs/cgroup'+scope,'memory.swap.max').read_text().strip() == '0', 'SCOPE')
    f.ORG = 'windows-chat-'+nonce
    os.environ['PATH'] = str(rt.seats.NODE.parent)+':'+os.environ['PATH']
    rt.mark('native_cumora_prepaired')
    with TemporaryDirectory(dir='/tmp',prefix='team-console-') as tmp,company(rt) as im,ExitStack() as stack:
        initial=devices(im)
        need(set(initial)==set(BASE) and rt.heartbeat_count(im)==0,'PREPAIR')
        rt.emit('observation',{'initial':initial})
        boxes={emp:model.Mailbox() for emp in BASE}
        ports={emp:stack.enter_context(model.serve(box)) for emp,box in boxes.items()}
        try:control(Path(tmp),im,boxes,ports,mode=='browser-smoke',nonce)
        finally:rt.emit('observation',{'models':{emp:dict(kind='local-ollama',name=model.MODEL,origins=b.calls,
                                                        results=b.outcomes,paid_calls=0) for emp,b in boxes.items()}})
    rt.emit('result',dict(status='CLEAN',im_source='c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b'))


if __name__=='__main__':
    dep=f.load('_single_console_net_driver',QA/'tenant-departure/scenario.py')
    dep.main=main
    try:
        dep.run_in_seat_network(*sys.argv[1:])
    except Exception as exc:
        rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(exc.__traceback__)[-7:]]))
        sys.exit(2)