"""One fresh private Cumora + a single signed private installation, connected by bounded stdio."""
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
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
QA = HERE.parents[1]/'qa/validation'
sys.path[:0]=[str(HERE),str(HERE.parent/'sales')]
import pilot_model as model,pilot_bundle as payload
import hashlib,time
sys.path.insert(0, str(QA/'tenant-windows-chat'))
import guest as prior  # loaded as a module, not a second admin process
from store import Problem

f, rt, need = prior.f, prior.rt, prior.need
EMP, OWNER, HOST, WORKSPACE = prior.EMPLOYEE, prior.OWNER, prior.HOST, prior.WORKSPACE
UID = prior.UID
LIMIT = 4*1024*1024
PEER="A-peer"
RULE='仅限本次合成试用。可自由对话、起草和改写文本；只读本场周报，负责人可看总计与区域。同事仅在负责人引用确认退款口径后获净额，不给明细。不执行系统命令或外发。'


def reply(**obj):
    print('@rpc '+json.dumps(obj, ensure_ascii=False, separators=(',', ':')), flush=True)


def frame():
    raw = sys.stdin.buffer.readline(LIMIT+1)
    need(raw and len(raw) <= LIMIT and raw.endswith(b'\n'), 'CONTROL_FRAME')
    obj = json.loads(raw)
    need(type(obj) is dict, 'CONTROL_FRAME')
    return obj


def provision(root,files):
    # Install directly in the private broker root. Both the signed profile and
    # the employee state must share the home mount. No copied live profile.
    jail=root/'broker';jail.mkdir();jail.chmod(0o755)
    for rel in ('usr','usr-fixture/lib/weyai-de/tenant-service','dev','proc','tmp','.oldroot',
                'seats','run/weyai-de/activate','etc/weyai-de/tenant-runtime'):
        directory=jail/rel;directory.mkdir(parents=True,exist_ok=True)
        while directory!=jail:
            directory.chmod(0o755);directory=directory.parent
    (jail/'tmp').chmod(0o1777)
    (jail/'etc/weyai-de/tenant-runtime').chmod(0o700)
    for leaf in ('bin','sbin','lib','lib64'):(jail/leaf).symlink_to('usr/'+leaf)
    rt.materialize_runtime(jail/'opt/weyai-de/tenant-runtime/active')
    for name in ('opt','opt/weyai-de','opt/weyai-de/tenant-runtime'):(jail/name).chmod(0o755)
    seat=f.Seat(jail,EMP,OWNER,UID)
    seat.user='nobody'
    user=f'{seat.user}:x:{seat.uid}:{rt.GID}:Employee:/{seat.home.relative_to(jail)}:/bin/false'
    f.private_file(jail/'etc/passwd',('root:x:0:0:root:/:/bin/false\n'+user+'\n').encode(),0o444)
    # The receiver invoked outside the broker must match the sealed receiver.
    need(f.RECEIVER.read_bytes()==files['tenant_profile_receiver.py'],'RECEIVER_MISMATCH')
    return seat


def snapshot(seat):
    path=seat.state/'progress.sqlite'
    if not path.is_file():return
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        if db.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='trace'").fetchone()[0]:
            for i,(row,) in enumerate(db.execute('SELECT entry FROM trace ORDER BY n')):
                rt.emit('observation',{'event_'+str(i):json.loads(row)})


def start(root,seat,files,token,device,im,port,approved,stack,online=False,resident=False):
    target,revision,digest=approved
    check=seat.call('inspect',*approved)
    disk=seat.slot/digest/'onboarding-config.json'
    need(check['config_sha256']==digest==rt.w.file_sha(disk),'INSTALL_BINDING')
    profile=json.loads(disk.read_bytes())['profile']
    need(profile['owner']==OWNER and profile['host']==HOST and ((resident and online and type(profile['rules']) is str) or profile['rules']==(payload.ONLINE_RULE if online else RULE)) and
         not any(profile[k] for k in ('skills','plugins','groups')),'GRANT_CHANGED')
    seat.digest=digest;seat.computer=device;seat.room=im.dm
    seat.cfg=dict(target=target,revision=revision,digest=digest,public=seat.approval['public'],computer=device,
                  room=im.dm,user=seat.user,im_base=f'http://127.0.0.1:{im.port}',model_base=f'http://127.0.0.1:{port}/v1')
    payload.install(seat.jail,seat,files,im.other,f.private_file,online=online)
    for ext,raw in (('.json',rt.encode(seat.cfg)),('.device',token.encode()),('.im-manage',im.owner.encode()),
                    ('.im-member',im._tokens[OWNER].encode())):
        f.private_file(seat.registry/(seat.key+ext),raw)
    f.private_file(seat.registry/f'workspace-{WORKSPACE}.im-retire.lock',b'')
    stack.enter_context(seat.broker(True))
    facts=dict(service_sha256=payload.ONLINE_PIN['sha256'] if online else payload.DIGEST,runtime_sha256=rt.ARCHIVE_SHA,config=f.identity(disk))
    rt.emit('observation',{'package':facts,'installed':check})
    return facts


def verify_departure(im,seat,worker,token,history):
    status,_=dep.device_access(im,token)
    row=dep.lifecycle(im,seat)
    # Only reap the known, already-dead adopted child of this private PID 1.
    until=time.monotonic()+3
    while not f.worker_gone(worker) and time.monotonic()<until:
        try:os.waitpid(worker['pid'],os.WNOHANG)
        except ChildProcessError:pass
        time.sleep(.04)
    same=history==im.view(OWNER,im.dm)==im.sql(im.dm)
    proof=dict(worker_gone=f.worker_gone(worker),workspace_absent=not os.path.lexists(seat.state),
               install_absent=not os.path.lexists(seat.slot),device_status=status,device_revoked=row['revoked'],
               departed=row['departed'],history_equal=same,history_count=len(history),
               fence=(seat.sock_dir/(seat.key+'-retired')).is_file(),
               credential_absent=not os.path.lexists(seat.registry/(seat.key+'.device')),
               shared_parents=seat.base.is_dir() and (seat.base/'r').is_dir())
    rt.emit('observation',{'retired_in_session':proof})
    need(status==401 and all(v is True for k,v in proof.items() if k not in ('device_status','history_count')),'RETIRE_READBACK')


def dispatch(q,seat,approved,im,worker,box):
    op=q['op'];extra={'bind':{'approval'},'authorize':{'public'},'apply':{'signature','body'},'inspect':set(),
                      'activate':{'ticket','signature'},'presence':set(),'retire':{'ticket','signature'},'retire_status':{'ticket','signature'}}
    if op=='bind':
        need(set(q)=={'op','approval'} and approved and q['approval']==seat.approval,'APPROVAL_DRIFT')
        return {'bound':True}
    core={'op','target','revision','digest'}
    need(op in extra and set(q)==core|extra[op],'CONTROL_FIELDS')
    target,rev,pin=args=q['target'],q['revision'],q['digest']
    need(set(target)=={'tenant','employee','host','workspace','instance'} and
         (target['tenant'],target['employee'],target['host'],target['workspace'])==(f.ORG,EMP,HOST,WORKSPACE) and
         re.fullmatch('inst-[a-f0-9]{32}',target['instance']) and type(rev) is int and rev>0 and re.fullmatch('[a-f0-9]{64}',pin),'CONTROL_TARGET')
    need((not approved and op=='authorize') or (args==approved and op!='authorize'),'CONTROL_EXACT_SEAT')
    if op in ('activate','retire','retire_status'):
        ticket=q['ticket']
        fmt={'activate':'de-activate/1','retire':'de-retire/1','retire_status':'de-retire-status/1'}[op]
        need(set(ticket)=={'format','target','revision','digest','computer','room','request_id','expires'} and
             (ticket['target'],ticket['revision'],ticket['digest'])==approved and ticket['format']==fmt and
             ticket['room']==im.dm and ticket['computer']==seat.computer and re.fullmatch('[a-f0-9]{32}',ticket['request_id']) and
             type(ticket['expires']) is int and re.fullmatch('[a-f0-9]{128}',q['signature']),'CONTROL_TICKET')
        if op=='retire':
            need(worker and not box.sealed,'NO_ACTIVE_EMPLOYEE')
            box.seal()
            snapshot(seat)
    return seat.call(op,*args,**{k:q[k] for k in extra[op]})

def control(root,im,device,token,model_port,baseline,box):
    files=payload.read_online() if box.online else payload.read()
    seat=provision(root,files)
    rt.mark('employee_control')
    approved=worker=facts=ops=None
    writes=0
    with ExitStack() as stack:
        sys.path.insert(0,str(HERE.parents[1]/'demo'))
        from live_web_inner import NativeWeb
        peer_module=f.load('_pilot_peer',HERE.parents[1]/'demo/live_web_inner.py')
        peer_module.ACTOR=PEER
        people=SimpleNamespace(port=im.port,rooms={OWNER:im.dm,PEER:im.other},_tokens=im._tokens,owner=im.owner)
        native={OWNER:NativeWeb(people),PEER:peer_module.NativeWeb(people)}
        for item in native.values():stack.callback(item.close)
        attachments=None;refs={};delivery=None
        if box.persistent:
            from file_im import Files
            attachments=Files(im,device,token,OWNER,native[OWNER])
        try:
            while True:
                q=frame();op=q.get('op')
                if q=={'op':'finish'}:
                    reply(ok={'finished':True});break
                if box.persistent and q=={'op':'checkpoint'}:
                    from resident_snapshot import save
                    reply(ok={'sha':save(seat,ops)});continue
                if box.recovering and q=={'op':'restore'} and not approved:
                    from resident_snapshot import restore
                    approved,sha=restore(seat,device,im.dm)
                    reply(ok={'sha':sha});continue
                if op=='profile_read' and box.resident and not box.sealed and worker and q==dict(op=op,pin=seat.digest):
                    slot=seat.slot/seat.digest
                    disk=slot/'onboarding-config.json'
                    need(rt.w.file_sha(disk)==seat.digest,'INSTALL_BINDING')
                    profile=json.loads(disk.read_bytes())['profile']
                    for k,n in [('memory','MEMORY.md'),('soul','SOUL.md'),('agent','AGENT.md'),('rules','rules.md')]:
                        fpath=slot/n
                        need(fpath.is_file() and not fpath.is_symlink() and fpath.read_bytes()==profile[k].encode(),'PROFILE_DRIFT')
                    reply(ok={k:profile[k] for k in ('name','owner','soul','agent','memory','rules')});continue
                if q=={'op':'model_take'}:
                    result=box.take();job=result.get('work')
                    if job and attachments:
                        mid=job['origin'];quote,has_files=refs.pop(mid,(None,False))
                        job['quote']=quote
                        if has_files:
                            try:
                                job['files']=attachments.incoming(mid)
                                if not job['files']:raise ValueError('EMPTY_ATTACHMENT')
                            except Exception as exc:
                                job['file_error']=str(exc) if re.fullmatch('[A-Z_]{2,48}',str(exc)) else 'FILE_RECEIVE'
                        delivery=(job['id'],mid)
                    reply(ok=result);continue
                if op=='deliver_file':
                    if not (attachments and worker and not box.sealed and ops and ops.state=='running' and
                            delivery==(q.get('id'),q.get('origin')) and box.job and box.job['id']==q['id'] and not box.job['done']):
                        reply(ok={'error':'NOT_ACTIVE'});continue
                    delivery=None
                    try:rid=attachments.deliver(q['origin'],q['name'],q['data'])
                    except Exception as exc:
                        reply(ok={'error':str(exc) if re.fullmatch('[A-Z_]{2,48}',str(exc)) else 'FILE_POST'});continue
                    reply(ok={'rid':rid});continue
                if op=='model_finish':reply(ok=box.finish(q));continue
                if op=='native_web':
                    actor=q.pop('member',None)
                    if actor not in native or not worker or (box.online and actor!=OWNER):reply(ok={'status':403});continue
                    endpoint=native[actor]
                    if box.sealed and q.get('method')=='POST' and q.get('target') not in ('/api/auth/ws-ticket',):
                        reply(ok={'status':410,'body':{'error':'EMPLOYEE_RETIRED'}});continue
                    send=q.get('method')=='POST' and q.get('target')=='/api/conversations/'+endpoint.room+'/messages'
                    if (send or attachments and q.get('method')=='POST' and q.get('target')!='/api/auth/ws-ticket') and ops is not None and ops.state!='running':
                        reply(ok={'status':423,'body':{'error':'EMPLOYEE_PAUSED'}});continue
                    if send and box.online and not box.resident and writes>=4:
                        reply(ok={'status':429,'body':{'error':'ONLINE_LIMIT'}});continue
                    if send and writes>=(100 if box.resident else 32):
                        reply(ok={'status':429,'body':{'error':'TURN_LIMIT'}});continue
                    result=None
                    if attachments:
                        try:result=attachments.web(q)
                        except Exception as exc:
                            reply(ok={'status':422,'body':{'error':str(exc) if re.fullmatch('[A-Z_]{2,48}',str(exc)) else 'FILE_WEB'}});continue
                    if send and result is None and not endpoint._allowed('POST',q['target'],'',q.get('body')):
                        reply(ok={'status':409,'body':{'error':'TURN_NOT_AVAILABLE'}});continue
                    if result is None:result=endpoint.handle(q)
                    if send and result.get('status')==202:
                        writes+=1
                        # Cumora 202 acknowledges an ID only. Resolve the committed row as that member.
                        mid=im._id(result['body']['id'])
                        rows=rt.g_im._people._Company.view(im,actor,endpoint.room)
                        saved,=[x for x in rows if x['id']==mid]
                        text,quote=saved['body'],saved['quote']
                        need(saved['author']==actor and saved['room']==endpoint.room and (text or '')==(q['body'].get('body') or '') and quote==q['body'].get('quotedMessageId'),'NATIVE_ATTRIBUTION')
                        if attachments:
                            refs[mid]=(quote,any(q['body'].get(k) for k in ('attachments','attachment','attachmentIds','files')) or not text)
                            text=text or '[附件]'
                        if actor==OWNER:
                            if not box.online and quote and re.fullmatch(r'(?:确认[，,：:]?)?(?:按退款日)?扣除(?:退款)?[。！! ]*',text.strip()):
                                box.admit(mid,'汇总本周销售，按退款日扣除')
                            else:box.admit(mid,text)
                    reply(ok=result);continue
                if box.sealed and op not in ('retire_status',):
                    reply(error={'status':409,'code':'DEPARTURE_FENCED'});continue
                if op in ('ops_read','ops_apply'):
                    if not ops:
                        reply(error={'status':409,'code':'WORKER_NOT_READY'});continue
                    try:
                        if op=='ops_read':
                            need(q==dict(op=op,digest=seat.digest),'CONTROL_TARGET')
                            result=ops.status()
                        else:result=ops.apply(q)
                        worker=ops.worker
                        reply(ok=result)
                    except Exception as exc:
                        worker=ops.worker
                        code=str(exc) if re.fullmatch('[A-Z_]{3,60}',str(exc)) else 'OPERATION_UNKNOWN'
                        if op=='ops_apply':
                            rt.emit('observation',{'ops_error':dict(code=code,kind=type(exc).__name__,steps=getattr(ops,'steps',[]),
                                sites=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(exc.__traceback__)[-6:]])})
                        reply(error={'status':409,'code':code})
                    continue
                if op=='presence' and ops and ops.state!='running':
                    reply(ok={'im_online':None});continue
                if op=='activate':
                    need(approved and not facts and (q['target'],q['revision'],q['digest'])==approved,'START_UNAVAILABLE')
                    facts=start(root,seat,files,token,device,im,model_port,approved,stack,box.online,box.resident)
                if op=='retire':history=im.sql(im.dm)
                try:result=dispatch(q,seat,approved,im,worker,box)
                except Problem as e:
                    reply(error={'status':e.status,'code':e.code});continue
                if op=='authorize':
                    seat.approval=result
                    approved=result['target'],result['revision'],result['authorized']
                if op=='presence' and result.get('im_online') and not worker:
                    worker=f.worker_identity(seat)
                    visible=Path(f'/proc/{worker["pid"]}/root')
                    disk=visible/'profile-slot'/seat.digest/'onboarding-config.json'
                    need(f.identity(disk)==facts['config'] and rt.w.file_sha(disk)==seat.digest and
                         os.statvfs(disk).f_flag & os.ST_RDONLY and
                         (visible/'svc/tenant_worker.py').read_bytes()==files['tenant_worker.py'],'INSTALLED_BYTES')
                    if box.online:
                        need(not os.path.lexists(visible/'de-data') and not (visible/'de-deployment/grants.json').exists()
                             and not (visible/'svc/dsh.mjs').exists() and (visible/'svc/weekly_engine.py').read_bytes()==files['weekly_engine.py'],'ONLINE_DATA')
                        rt.emit('observation',{'text_only':True})
                    if not box.online or box.resident:
                        from maintenance import Maintenance
                        ops=Maintenance(seat,worker,im,f,rt,box)
                        if box.recovering:need(ops.status()['anchor']==seat.restored_anchor,'RECOVERY_DRIFT')
                    rt.emit('observation',{'worker':worker|{'digest':seat.digest,'readonly':True},'ready':result,
                                          'live_device':rt.device_state(im,device)})
                if op=='retire' and result.get('state')=='departed':
                    verify_departure(im,seat,worker,token,history)
                reply(ok=result)
        finally:
            rt.emit('observation',{'receiver_calls':seat.receipts})
            if worker and not box.sealed:snapshot(seat)
            transcript = im.sql(im.dm)
            member = im.view(OWNER,im.dm)
            compact=lambda rows:[dict(id=r['id'],author=r['author'],quote=r['quote'],sha=rt.sha(r['body'].encode())) for r in rows]
            rt.emit('observation',{'native':dict(sql=compact(transcript),member=compact(member),initial=baseline,
                final=dep.lifecycle(im,seat) if facts else baseline,heartbeats=rt.heartbeat_count(im),
                room=im.dm,computer=device,asset_sha256=im._helper._assets(),
                member_identity={'id':OWNER,'workspace':WORKSPACE,'role':'member'})})
            need(member == transcript, 'NATIVE_SQL_HISTORY_DRIFT')
            other=rt.g_im._people._Company
            by_api=other.view(im,PEER,im.other);by_db=other.sql(im,im.other)
            rt.emit('observation',{'peer_native':dict(room=im.other,member=compact(by_api),sql=compact(by_db))})
            need(by_api==by_db,'PEER_SQL_HISTORY_DRIFT')
    if worker:
        need(f.worker_gone(worker),'WORKER_STILL_LIVE')
        rt.emit('observation',{'worker_gone':True})
    rt.emit('observation',{'slot_owned':True})


def main(action,nonce,mode="private"):
    need(mode in ("private","member-web","online-web","resident-web","resident-first","resident-recover"),"ENTRY_MODE")
    from tempfile import TemporaryDirectory
    need(action == 'accept' and re.fullmatch('[a-f0-9]{16}',nonce), 'GUEST_INPUT')
    scope = f'/system.slice/weyai-tenant-runtime-{nonce}.scope'
    need(Path('/proc/self/cgroup').read_text().strip() == '0::'+scope and
         Path('/sys/fs/cgroup'+scope,'memory.swap.max').read_text().strip() == '0', 'SCOPE')
    f.ORG = 'windows-chat-'+nonce
    os.environ['PATH'] = str(rt.seats.NODE.parent)+':'+os.environ['PATH']
    rt.mark('native_cumora_prepaired')
    persistent=mode in ('resident-first','resident-recover')
    recovering=mode=='resident-recover'
    if persistent:
        sys.path.insert(0,str(HERE.parents[1]/'de-im/resident'))
        import resident_im
        state=Path('/run/resident')
        resident_im._scope(state)
        if recovering:
            need(all((state/'im'/n).is_file() for n in ('identity.json','device.json','pg/PG_VERSION')),'RESTORE_REQUIRED')
        else:
            need(not any(state.iterdir()),'STATE_OCCUPIED')
        rt.emit('observation',{'guest_ns':os.readlink('/proc/self/ns/mnt')})
    company=resident_im.company(prior,state) if persistent else prior.native_company()
    with TemporaryDirectory(dir='/tmp', prefix='tenant-single-console-') as tmp, company as im:
        if persistent:
            rt.emit('observation',dict(pg_started=im._query('SELECT to_json(pg_postmaster_start_time());'),
                                       init_ticks=Path('/proc/1/stat').read_text().rsplit(')',1)[1].split()[19]))
        auth = im._api(OWNER,'/api/auth/me')[1]
        need(auth['user']['id']==OWNER and [(c['id'],c['role']) for c in auth['companies']]==[(WORKSPACE,'member')], 'ORDINARY_MEMBER')
        need(im.sql(im.dm)==im.view(OWNER,im.dm) and (recovering or not im.sql(im.dm)), 'ORIGINAL_ROOM_NOT_EMPTY')
        if not persistent:
            _,other=im._api(PEER,'/api/conversations/direct',method='POST',body={'otherId':EMP},expected=201)
            im.other=im._id(other['id']);im._verify_room(im.other,'direct',(PEER,EMP))
        need(im.other!=im.dm and not rt.g_im._people._Company.sql(im,im.other),'OTHER_DM')
        target=dict(tenant=WORKSPACE,employee=EMP,host=HOST)
        device,token=resident_im.enroll(im,rt,target,state) if persistent else rt.w.enrolled(im,target)
        initial = rt.device_state(im,device)
        need(initial['employee']==EMP and initial['workspace']==WORKSPACE and initial['devices']==1 and (recovering or rt.heartbeat_count(im)==0), 'DEVICE_BASELINE')
        box=model.Mailbox(online=persistent or mode in ('online-web','resident-web'))
        box.persistent=persistent
        if persistent or mode=='resident-web':box.wait_seconds=135
        box.recovering=recovering
        box.resident=persistent or mode=='resident-web'
        with model.serve(box) as port:
            try:
                reply(ok=dict(computer=device,room=im.dm,other=im.other,port=im.port));control(Path(tmp),im,device,token,port,initial,box)
            finally:
                facts=dict(origins=box.calls,results=box.outcomes)
                if box.resident:facts.update(kind='resident-host')
                elif box.online:facts.update(kind='online',name='gpt-6.2-sol')
                else:facts.update(kind='local-ollama',name=model.MODEL,paid_calls=0)
                rt.emit('observation',{'model':facts})
    rt.emit('result',dict(status='CLEAN',im_source='c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b'))


if __name__=='__main__':
    dep=f.load('_single_console_net_driver',QA/'tenant-departure/scenario.py')
    dep.main=main
    try:
        dep.run_in_seat_network(*sys.argv[1:])
    except Exception as exc:
        rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(exc.__traceback__)[-7:]]))
        sys.exit(2)