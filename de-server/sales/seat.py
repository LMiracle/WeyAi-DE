"""One fresh private Cumora + original signed Windows install, connected by bounded stdio."""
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
sys.path.insert(0,str(HERE));import sales_model as model,sales_bundle as payload
import hashlib
sys.path.insert(0, str(QA/'tenant-windows-chat'))
import guest as prior  # loaded as a module, not a second admin process
from store import Problem

f, rt, need = prior.f, prior.rt, prior.need
EMP, OWNER, HOST, WORKSPACE = prior.EMPLOYEE, prior.OWNER, prior.HOST, prior.WORKSPACE
UID = prior.UID
LIMIT = 8192
PEER="A-peer"
RULE='只读本场周报；负责人可看总计与区域。同事仅在负责人引用确认退款口径后获净额，不给明细。'


def reply(**obj):
    print('@rpc '+json.dumps(obj, separators=(',', ':')), flush=True)


def frame():
    raw = sys.stdin.buffer.readline(LIMIT+1)
    need(raw and len(raw) <= LIMIT and raw.endswith(b'\n'), 'CONTROL_FRAME')
    obj = json.loads(raw)
    need(type(obj) is dict, 'CONTROL_FRAME')
    return obj


def select_binding(nonce, base):
    req = frame()
    if req == {'op':'finish'}:
        reply(ok={'finished':True})
        return None, None
    need(set(req) == {'op','approval'} and req['op'] == 'bind', 'CONTROL_BIND')
    a = req['approval']
    need(set(a) == {'target','authorized','revision','public'} and type(a['revision']) is int and a['revision'] > 0
         and all(type(a[k]) is str and re.fullmatch('[a-f0-9]{64}',a[k]) for k in ('authorized','public')), 'CONTROL_APPROVAL')
    t = a['target']
    need(set(t) == {'tenant','employee','workspace','host','instance'} and
         (t['tenant'],t['employee'],t['workspace'],t['host']) == (f.ORG,EMP,WORKSPACE,HOST) and
         re.fullmatch('inst-[a-f0-9]{32}',t['instance']), 'CONTROL_TARGET')
    key = rt.sha(rt.encode([f.ORG,EMP]))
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


def control(root, im, device, token, model_port, baseline, box, web_mode=True):
    base = Path('/tmp/windows-profile-import')
    a,key = select_binding(f.ORG.removeprefix('windows-chat-'),base)
    if a is None:return
    approved = a['target'], a['revision'], a['authorized']
    seat = worker = None
    jail = root/'broker'
    jail.mkdir(mode=0o755)
    jail.chmod(0o755)  # outer namespace intentionally sets umask 077
    try:
        with ExitStack() as stack:
            try:
                starts = 0
                native = None; writes = 0
                if web_mode:
                    sys.path.insert(0,str(HERE.parents[1]/'demo'))
                    from live_web_inner import NativeWeb
                    peer_module=f.load('_sales_peer',HERE.parents[1]/'demo/live_web_inner.py')
                    peer_module.ACTOR=PEER
                    people=SimpleNamespace(port=im.port,rooms={OWNER:im.dm,PEER:im.other},_tokens=im._tokens,owner=im.owner)
                    native={OWNER:NativeWeb(people),PEER:peer_module.NativeWeb(people)}
                    for item in native.values():stack.callback(item.close)
                while True:
                    q = frame()
                    op = q.get('op')
                    if q == {'op':'finish'}:
                        reply(ok={'finished': True})
                        break
                    if q=={'op':'model_take'}:reply(ok=box.take());continue
                    if op=='model_finish':reply(ok=box.finish(q));continue
                    if op=='native_web' and native is not None and worker is not None:
                        actor=q.pop('member',None)
                        if actor not in native:reply(ok={'status':403});continue
                        endpoint=native[actor]
                        send=q.get('method')=='POST' and q.get('target')=='/api/conversations/'+endpoint.room+'/messages'
                        if send and (writes>=32 or not endpoint._allowed('POST',q['target'],'',q.get('body'))):
                            reply(ok={'status':409,'body':{'error':'TURN_NOT_AVAILABLE'}});continue
                        result=endpoint.handle(q)
                        if send and result.get('status')==202:
                            writes+=1
                            # Cumora 202 acknowledges an ID only. Resolve the committed row as that member.
                            mid=im._id(result['body']['id'])
                            rows=rt.g_im._people._Company.view(im,actor,endpoint.room)
                            saved,=[x for x in rows if x['id']==mid]
                            text,quote=saved['body'],saved['quote']
                            need(saved['author']==actor and saved['room']==endpoint.room and text==q['body']['body'] and quote==q['body'].get('quotedMessageId'),'NATIVE_ATTRIBUTION')
                            if actor==OWNER:
                                if quote and re.fullmatch(r'(?:确认[，,：:]?)?(?:按退款日)?扣除(?:退款)?[。！! ]*',text.strip()):
                                    box.admit(mid,'汇总本周销售，按退款日扣除')
                                elif not quote:box.admit(mid,text)
                        reply(ok=result);continue
                    core = {'op','target','revision','digest'}
                    need(op in ('activate','presence') and set(q) == (core|{'ticket','signature'} if op == 'activate' else core)
                         and type(q['revision']) is int and (q['target'],q['revision'],q['digest']) == approved, 'CONTROL_EXACT_SEAT')
                    if op == 'activate':
                        t = q['ticket']
                        need(starts == 0 and set(t) == {'format','target','revision','digest','computer','room','request_id','expires'}
                             and (t['target'],t['revision'],t['digest']) == approved and t['format'] == 'de-activate/1'
                             and (t['computer'],t['room']) == (device,im.dm) and type(t['expires']) is int
                             and re.fullmatch('[a-f0-9]{32}',t['request_id']) and re.fullmatch('[a-f0-9]{128}',q['signature']), 'CONTROL_TICKET')
                        starts += 1
                        facts = install_observations(base,key,a)
                        files=payload.read()
                        seat,frozen = prior.materialize(jail,base,dict(approval=a,installed=None,inodes=facts),service_bytes=files)
                        need(frozen['owner']==OWNER and frozen['rules']==RULE,'SALES_SCOPE')
                        rt.emit('observation',{'package':dict(service_sha256=payload.DIGEST,worker_sha256=hashlib.sha256(files['tenant_worker.py']).hexdigest(),runtime_sha256=rt.ARCHIVE_SHA)})
                        seat.computer, seat.room = device, im.dm
                        seat.cfg = dict(target=a['target'],revision=a['revision'],digest=a['authorized'],public=a['public'],
                                        computer=device,room=im.dm,user=seat.user,im_base=f'http://127.0.0.1:{im.port}',
                                        model_base=f'http://127.0.0.1:{model_port}/v1')
                        payload.install(jail,seat,files,im.other,f.private_file)
                        f.private_file(seat.registry/(key+'.json'),rt.encode(seat.cfg))
                        f.private_file(seat.registry/(key+'.device'),token.encode())
                        stack.enter_context(prior.strict_broker(root,seat))
                        s = f.identity(seat.sock_dir/(key+'.sock'))
                        rt.emit('observation',{'private_socket':s})
                        facts_read = seat.call('inspect',*approved)
                        need(facts_read['config_sha256'] == a['authorized'], 'PRIVATE_INSTALL_READBACK')
                        rt.emit('observation',{'private_install_readback':facts_read})
                    elif seat is None:
                        reply(ok={'im_online': None})
                        continue
                    try:
                        result = seat.call(op,*approved,**{k:q[k] for k in set(q)-core})
                    except Problem as exc:
                        reply(error={'status':exc.status,'code':exc.code})
                        continue
                    if op == 'presence' and result.get('im_online') and worker is None:
                        observed = SimpleNamespace(**vars(seat))
                        observed.proc = SimpleNamespace(pid=seat.broker_pid)
                        worker = f.worker_identity(observed)
                        visible = Path(f'/proc/{worker["pid"]}/root/profile-slot')
                        disk = visible/seat.digest/'onboarding-config.json'
                        need(f.identity(visible) == f.identity(seat.slot) and f.identity(disk) == facts['config']
                             and rt.w.file_sha(disk) == seat.digest and os.statvfs(visible).f_flag & os.ST_RDONLY, 'WORKER_ORIGINAL_INSTALL')
                        rt.emit('observation',{'worker':worker | {'config':f.identity(disk),'digest':seat.digest,'readonly':True}})
                        rt.emit('observation',{'ready':result})
                    reply(ok=result)
            finally:
                transcript = im.sql(im.dm)
                member = im.view(OWNER,im.dm)
                compact=lambda rows:[dict(id=r['id'],author=r['author'],quote=r['quote'],sha=rt.sha(r['body'].encode())) for r in rows]
                rt.emit('observation',{'native':dict(sql=compact(transcript),member=compact(member),initial=baseline,
                    final=rt.device_state(im,device),heartbeats=rt.heartbeat_count(im),
                    room=im.dm,computer=device,asset_sha256=im._helper._assets(),
                    member_identity={'id':OWNER,'workspace':WORKSPACE,'role':'member'})})
                need(member == transcript, 'NATIVE_SQL_HISTORY_DRIFT')
                other=rt.g_im._people._Company
                by_api=other.view(im,PEER,im.other);by_db=other.sql(im,im.other)
                rt.emit('observation',{'peer_native':dict(room=im.other,member=compact(by_api),sql=compact(by_db))})
                need(by_api==by_db,'PEER_SQL_HISTORY_DRIFT')
                if seat:
                    rt.emit('observation',{'receiver_calls':seat.receipts})
                    progress = seat.state/'progress.sqlite'
                    rt.emit('observation',{'runtime_status_paths':{'state':seat.state.is_dir(),'progress':progress.is_file(),
                        'status_socket':(seat.state/'online.sock').is_socket(),
                        'request_markers':len(list(seat.registry.glob(seat.key+'-*.request')))}})
                    if progress.is_file():
                        with closing(sqlite3.connect(progress.as_uri()+'?mode=ro',uri=True)) as db:
                            tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                            rt.emit('observation',{'worker_tables':sorted(tables)})
                            if {'trace','pending','claims'}<=tables:
                                events=[json.loads(r[0]) for r in db.execute('SELECT entry FROM trace ORDER BY n')]
                                rt.emit('observation',{'worker_sql':dict(claims=db.execute('SELECT id FROM claims').fetchall(),
                                      decisions=db.execute('SELECT origin,ask,decision,reply FROM pending').fetchall())})
                                for i,row in enumerate(events):rt.emit('observation',{f'sales_event_{i}':row})
        if worker:
            need(f.worker_gone(worker), 'PRIVATE_WORKER_STILL_LIVE')
            rt.emit('observation',{'worker_gone':True})
    finally:
        paths = seat.base if seat else jail/'seats'/f'departure-qa-{UID}'/'.weyai-de-profiles'
        for p in (paths/'r', paths):
            if os.path.ismount(p):
                sp.run(['/usr/bin/umount','--',str(p)],check=True,timeout=10,stderr=sp.DEVNULL)


def main(action,nonce,mode="private"):
    need(mode in ("private","member-web"),"ENTRY_MODE")
    from tempfile import TemporaryDirectory
    need(action == 'accept' and re.fullmatch('[a-f0-9]{16}',nonce), 'GUEST_INPUT')
    scope = f'/system.slice/weyai-tenant-runtime-{nonce}.scope'
    need(Path('/proc/self/cgroup').read_text().strip() == '0::'+scope and
         Path('/sys/fs/cgroup'+scope,'memory.swap.max').read_text().strip() == '0', 'SCOPE')
    f.ORG = 'windows-chat-'+nonce
    os.environ['PATH'] = str(rt.seats.NODE.parent)+':'+os.environ['PATH']
    rt.mark('native_cumora_prepaired')
    with TemporaryDirectory(dir='/tmp', prefix='tenant-single-console-') as tmp, prior.native_company() as im:
        auth = im._api(OWNER,'/api/auth/me')[1]
        need(auth['user']['id']==OWNER and [(c['id'],c['role']) for c in auth['companies']]==[(WORKSPACE,'member')], 'ORDINARY_MEMBER')
        need(im.sql(im.dm) == im.view(OWNER,im.dm) == [], 'ORIGINAL_ROOM_NOT_EMPTY')
        _,other=im._api(PEER,'/api/conversations/direct',method='POST',body={'otherId':EMP},expected=201)
        im.other=im._id(other['id']);im._verify_room(im.other,'direct',(PEER,EMP))
        need(im.other!=im.dm and not rt.g_im._people._Company.sql(im,im.other),'OTHER_DM')
        device, token = rt.w.enrolled(im,dict(tenant=WORKSPACE,employee=EMP,host=HOST))
        initial = rt.device_state(im,device)
        need(initial['employee']==EMP and initial['workspace']==WORKSPACE and initial['devices']==1 and rt.heartbeat_count(im)==0, 'DEVICE_BASELINE')
        box=model.Mailbox()
        with model.serve(box) as port:
            try:
                reply(ok=dict(computer=device,room=im.dm,other=im.other,port=im.port));control(Path(tmp),im,device,token,port,initial,box)
            finally:rt.emit('observation',{'model':dict(kind='local-ollama',name=model.MODEL,origins=box.calls,results=box.outcomes,paid_calls=0)})
    rt.emit('result',dict(status='CLEAN',im_source='c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b'))


if __name__=='__main__':
    dep=f.load('_single_console_net_driver',QA/'tenant-departure/scenario.py')
    dep.main=main
    try:
        dep.run_in_seat_network(*sys.argv[1:])
    except Exception as exc:
        rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(exc.__traceback__)[-7:]]))
        sys.exit(2)