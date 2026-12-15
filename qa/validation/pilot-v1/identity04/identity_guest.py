"""A-04 native membership fixture. Runs only inside the private pilot namespace."""
from contextlib import closing, ExitStack
import json
import os
from pathlib import Path
import signal
import sqlite3
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT/'de-server/pilot'))
import seat as pilot

f, rt, need = pilot.f, pilot.rt, pilot.need
g = rt.g_im
people = g._people._Company
OWNER, PEER, EMP, VIEWER = pilot.OWNER, pilot.PEER, pilot.EMP, 'A-viewer'
YES = '按退款日扣除'
ASK = '同事想了解本周销售净额。是否按退款日扣除？请引用本条消息回复「按退款日扣除」。'
QUERY = '汇总本周销售，按退款日扣除'
PUBLIC = '这条群公告仅用于确认普通成员可读。'


def observe(**facts):
    rt.emit('observation', facts)


def seed():
    # Same pinned native server and downstream patches; only the synthetic roster differs.
    g.ACTORS = (OWNER, PEER, VIEWER)
    overlay = g._host_overlay

    def names(source):
        source = overlay(source)
        need(source.count('displayName:id') == 1, 'NAME_TEMPLATE')
        return source.replace('displayName:id', "displayName:['A-backup','A-peer'].includes(id)?'同名联系人':id")

    class Company(g._Company):
        def _provision(self):
            for actor in (g.ADMIN, *g.ACTORS):
                me = self._api(actor, '/api/auth/me')[1]
                role = 'owner' if actor==g.ADMIN else 'member'
                need(me['user']['id']==actor and [(c['id'],c['role']) for c in me['companies']]==[('A',role)], 'ROLE')
            observe(names=people.names(self))
            self.dm = self._id(self._api(OWNER, '/api/conversations/direct', method='POST',
                                        body={'otherId':EMP}, expected=201)[1]['id'])
            self.group = self._id(self._api(OWNER, '/api/conversations', method='POST',
                body={'title':'A-04 同名独立群', 'members':[PEER,EMP,VIEWER]},expected=201)[1]['id'])
            self._verify_room(self.dm,'direct',(OWNER,EMP))
            self._verify_room(self.group,'group',(*g.ACTORS,EMP))
            need(self.dm != self.group and not self.sql(self.group), 'GROUP_BASELINE')

    g._Company, g._host_overlay = Company, names


def wait_for(code, read, timeout=18):
    until = time.monotonic()+timeout
    while True:
        result = read()
        if result:
            return result
        need(time.monotonic()<until, code)
        time.sleep(.085)


def committed(im, actor, room, text, quote=None):
    mid = people.post(im, actor, room, text, quote)
    expected = dict(id=mid, room=room, author=actor, body=text, quote=quote)
    def found():
        return expected in people.view(im, actor, room) and expected in people.sql(im, room)
    wait_for('MESSAGE_NOT_COMMITTED', found)
    return mid


def read_state(seat):
    path = seat.state/'progress.sqlite'
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('BEGIN')
        return dict(pending=db.execute('SELECT origin,ask,decision,reply FROM pending ORDER BY rowid').fetchall(),
                    claims=[r[0] for r in db.execute('SELECT id FROM claims ORDER BY rowid')],
                    settled=[e['mid'] for e in (json.loads(r[0]) for r in db.execute('SELECT entry FROM trace ORDER BY n')) if e['stage']=='settled'])


def history(im, actor, room):
    rows = people.view(im, actor, room)
    need(rows==people.sql(im, room), 'HISTORY')
    return rows


def visibility(im, notice):
    group = history(im, VIEWER, im.group)
    need(group==[dict(id=notice,room=im.group,author=VIEWER,body=PUBLIC,quote=None)], 'NOT_PUBLIC_ONLY')
    blocked = [people.blocked(im, VIEWER, r) for r in (im.dm, im.other)]
    observe(last_viewer_status=blocked)
    need(all(code in (403,404) for code in blocked), 'DM_LEAK')
    return dict(blocked=blocked, viewer_public_only=True, public_id=notice)


def submit(im, seat, text):
    mid = committed(im, PEER, im.other, text)
    wait_for('NOT_ASKED', lambda:mid in read_state(seat)['settled'])
    ask = history(im, OWNER, im.dm)[-1]
    need((ask['author'],ask['body'],ask['quote'])==(EMP,ASK+'（'+mid[-6:]+'）',None), 'QUESTION')
    need(read_state(seat)['pending'][-1]==(mid,ask['id'],None,None), 'NOT_PENDING')
    return mid, ask['id']


def confirm(im, ask, box):
    # Admit the same fixed question as seat.control after the member's native 202 and readback.
    mid = committed(im, OWNER, im.dm, YES, ask)
    box.admit(mid, QUERY)
    return mid


def begin(im, seat, box):
    rt.mark('namesake')
    notice = committed(im, VIEWER, im.group, PUBLIC)
    visibility(im, notice)
    origin, ask = submit(im, seat, '核对这周的销售净额，确认后告诉我。')
    impostor = committed(im, PEER, im.other, YES, origin)
    wait_for('NAMESAKE_UNSEEN', lambda:impostor in read_state(seat)['settled'])
    peer = history(im, PEER, im.other)
    need(len(peer)==3 and peer[2]['author']==EMP and peer[2]['quote']==impostor and
         peer[2]['body']=='同事试用入口仅可询问本周销售净额，需由负责人确认口径。','SELF_ANSWER')
    need(read_state(seat)['pending']==[(origin,ask,None,None)] and len(history(im,OWNER,im.dm))==1
         and not box.calls, 'FALSE_GRANT')
    need(people.blocked(im,PEER,im.dm) in (403,404), 'OWNER_DM_VISIBLE')
    rt.mark('authorized')
    decision = confirm(im, ask, box)
    return dict(origin=origin, ask=ask, namesake=impostor, confirm=decision, denied_self=True, public_id=notice)


def stopped(pid):
    return (Path('/proc')/str(pid)/'status').read_text().split('State:',1)[1].strip().startswith('T')


def departed(worker):
    if not f.worker_gone(worker):
        try:
            os.waitpid(worker['pid'], os.WNOHANG)
        except ChildProcessError:
            pass
    return f.worker_gone(worker)


def revoke(im, seat, worker, box, result):
    decision, notice = result['confirm'], result['public_id']
    wait_for('NO_POSITIVE_CONTROL', lambda:decision in read_state(seat)['settled'])
    peer, owner = history(im, PEER, im.other), history(im, OWNER, im.dm)
    need(len(peer)==4 and len(owner)==3 and peer[-1]['author']==EMP and peer[-1]['quote']==result['origin'] and
         peer[-1]['body']=='按退款日扣除，本周销售净额 200 元。' and owner[-1]['author']==EMP and
         owner[-1]['quote']==decision and owner[-1]['body']=='已按确认的退款口径将净额回复给原提问人。', 'DISCLOSURE')
    need(box.calls==[decision,decision], 'MODEL_SCOPE')
    result.update(visibility(im,notice), net=peer[-1]['body'],reply=peer[-1]['id'],quoted=True,
                  group_members=sorted((*g.ACTORS,EMP)), history_equal=True, owner=owner, requester=peer)
    observe(authorized=result)
    rt.mark('pending_revocation')
    origin, ask = submit(im,seat,'另有一条本周销售净额问题，需要确认后再回复。')
    before = read_state(seat)
    need(len(before['pending'])==2 and before['pending'][0]==(result['origin'],result['ask'],decision,peer[-1]['id']), 'CONTROL_STATE')
    # Stop only this fixture's attested interpreter, not the broker, IM, model or WSL itself.
    pid = worker['pid']
    need(pid>1 and f.worker_identity(seat)==worker, 'PID_CHANGED')
    fd = os.pidfd_open(pid)
    try:
        need(f.worker_identity(seat)==worker, 'PID_REUSED')
        signal.pidfd_send_signal(fd,signal.SIGSTOP)
        try:
            wait_for('WORKER_BARRIER', lambda:stopped(pid), 4)
            stale = confirm(im,ask,box)
            original = history(im,OWNER,im.dm)
            requester = history(im,PEER,im.other)
            need(original[-1]['id']==stale and original[-1]['quote']==ask and stopped(pid) and
                 before==read_state(seat) and stale not in before['claims'], 'NOT_QUEUED')
            observe(queued=dict(mid=stale,ask=ask,origin=origin,owner=original,requester=requester,pending=before['pending']))
            status = people.remove_owner(im)
            blocked = people.blocked(im, OWNER, im.dm)
            observe(removed=dict(membership=status,owner_history=blocked))
            need(blocked in (401,403,404) and stopped(pid), 'STILL_AUTHORIZED')
        finally:
            signal.pidfd_send_signal(fd,signal.SIGCONT)
    finally:
        os.close(fd)
    rt.mark('released_after_removal')
    wait_for('STALE_WORKER_ACTIVE', lambda:departed(worker), 34)
    after = read_state(seat)
    need(after==before and stale not in after['claims'] and box.calls==[decision,decision], 'STALE_CLAIM')
    need(im.sql(im.dm)==original and history(im,PEER,im.other)==requester, 'STALE_REPLY')
    observe(revoked=dict(visibility(im,notice),stale=stale,origin=origin,ask=ask,queued_while_stopped=True,
                         membership_removed=status,owner_status=blocked,worker_exited=True,pending=after['pending'],
                         same_pending=True,no_new_reply=True,not_claimed=True,owner_sql=original,requester=requester))


def control(root, im, device, token, model_port, baseline, box):
    files = pilot.payload.read()
    seat = pilot.provision(root,files)
    approved = worker = facts = result = None
    finished = False
    rt.mark('identity_control')
    with ExitStack() as stack:
        try:
            while True:
                q = pilot.frame()
                op = q['op']
                if q=={'op':'finish'}:
                    pilot.reply(ok={'finished':True})
                    break
                if q=={'op':'exercise'} and worker and result is None:
                    result = begin(im,seat,box)
                    pilot.reply(ok={'accepted':True})
                    continue
                if q=={'op':'model_take'} and result and not finished:
                    pilot.reply(ok=box.take())
                    continue
                if op=='model_finish' and result and not finished:
                    pilot.reply(ok=box.finish(q))
                    continue
                if q=={'op':'revoke'} and result and not finished:
                    revoke(im,seat,worker,box,result)
                    finished=True
                    pilot.reply(ok={'verified':True})
                    continue
                need(op in ('bind','authorize','apply','inspect','activate','presence') and result is None, 'TEST_SEQUENCE')
                if op=='activate':
                    need(approved and not facts and (q['target'],q['revision'],q['digest'])==approved, 'NOT_APPROVED')
                    facts=pilot.start(root,seat,files,token,device,im,model_port,approved,stack)
                try:
                    ack=pilot.dispatch(q,seat,approved,im,worker,box)
                except pilot.Problem as e:
                    pilot.reply(error={'status':e.status,'code':e.code})
                    continue
                if op=='authorize':
                    seat.approval=ack
                    approved=ack['target'],ack['revision'],ack['authorized']
                if op=='presence' and ack.get('im_online') and not worker:
                    worker=f.worker_identity(seat)
                    visible=Path('/proc')/str(worker['pid'])/'root'
                    disk=visible/'profile-slot'/seat.digest/'onboarding-config.json'
                    code=visible/'svc/tenant_worker.py'
                    need(f.identity(disk)==facts['config'] and rt.w.file_sha(disk)==seat.digest and
                         all(os.statvfs(p).f_flag & os.ST_RDONLY for p in (disk,code)) and
                         code.read_bytes()==files['tenant_worker.py'] and ack['computer']==device, 'INSTALLED_BYTES')
                    observe(online=dict(readonly=True,computer=device,heartbeats=rt.heartbeat_count(im),
                                        code=rt.w.file_sha(code),uid=worker['uid']))
                pilot.reply(ok=ack)
        finally:
            observe(receiver_calls=seat.receipts)
            if worker:
                pilot.snapshot(seat)
    if worker:
        wait_for('OWNED_WORKER_LIVE',lambda:departed(worker),4)
        observe(worker_gone=True)
    need(finished, 'INCOMPLETE')


if __name__=='__main__':
    # The entry and preflight from the frozen pilot remain authoritative for the WSL scope.
    dep=f.load('_identity_net_driver',pilot.QA/'tenant-departure/scenario.py')
    seed()
    pilot.dep=dep
    pilot.control=control
    dep.main=pilot.main
    try:
        dep.run_in_seat_network(*sys.argv[1:])
    except Exception as exc:
        rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),
            sites=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(exc.__traceback__)[-7:]]))
        sys.exit(2)
