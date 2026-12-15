"""One WSL scope: signed departure, real Cumora/DSH, independent readback."""
from contextlib import ExitStack, closing, contextmanager
from http.client import HTTPConnection
import ctypes
import json
import os
from pathlib import Path
import re
import socket
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixture import (ADMIN, EMPLOYEE, ORG, OWNER, PEER, PEER_OWNER, ROOT, SERVICE, WORKSPACE,
                     activation, emit, identity, need, prepare, private_file, rt, snapshot,
                     worker_gone, worker_identity)
from driver import trigger

NATIVE_PIN = 'c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b'


@contextmanager
def native_company():
    g = rt.g_im
    original = g._host_overlay

    def observe(source):
        source = original(source)
        imports = 'import {readFileSync,writeSync}'
        routes = "app.use('/api',api); app.use('/runtime',runtimeRouter)"
        need(source.count(imports) == source.count(routes) == 1, 'CUMORA_HOST_TEMPLATE')
        return source.replace(imports, 'import {appendFileSync,readFileSync,writeSync}').replace(routes, r'''
          app.use((req,res,next)=>{
            if ((req.method==='DELETE' && /^\/api\/(computers|agents)\/[A-Za-z0-9_-]+$/.test(req.path)) ||
                (req.method==='POST' && req.path==='/api/computers/heartbeat')) {
              const path=req.path, method=req.method;
              res.once('finish',()=>appendFileSync('../home/departure-wire',
                JSON.stringify({method,path,status:res.statusCode})+'\n',{mode:0o600}));
            }
            next();
          }); ''' + routes)
    g._host_overlay = observe
    try:
        with g.company() as im:
            yield im
    finally:
        g._host_overlay = original


def wire(im):
    path = im._directory/'home/departure-wire'
    with path.open('rb') as stream:
        raw = stream.read(16385)
    need(len(raw) <= 16384, 'NATIVE_OBSERVER_SIZE')
    return [json.loads(line) for line in raw.splitlines()]


def device_access(im, token):
    with closing(HTTPConnection('127.0.0.1', im.port, timeout=8)) as connection:
        connection.request('GET', '/api/computers/me/agents', headers={
            'Authorization': 'Bearer '+token, 'X-Company-Id': WORKSPACE})
        with connection.getresponse() as response:
            data = response.read(65537)
            need(len(data) <= 65536, 'DEVICE_RESPONSE_LIMIT')
            return response.status, [r['id'] for r in json.loads(data)] if response.status == 200 else None


def lifecycle(im, seat):
    return im._query('''SELECT json_build_object('computer',c.id,'employee',p.id,'workspace',p.company_id,
       'revoked',c.revoked_at IS NOT NULL,'departed',p.departed_at IS NOT NULL,
       'worker_version',c.daemon_version)
       FROM participants p JOIN computers c ON c.id=:'computer' AND c.company_id=p.company_id
       WHERE p.company_id='A' AND p.id=:'employee';''', computer=seat.computer, employee=seat.employee)


def history(im, room):
    rows, member = im.sql(room), im.view(OWNER, room)
    _, page = im._api(OWNER, f'/api/conversations/{room}/messages?limit=100')
    need(rows == member and len(page) == len(rows) == 2 and all(r['kind'] == 'text' for r in page)
         and page[0]['quoted'] is None and page[0]['quotedMessageId'] is None, 'MEMBER_SQL_HISTORY')
    a, q = page[0], page[1]['quoted']
    need(q is not None and {k:q[k] for k in ('id','sequence','authorId','kind','body')} ==
         {k:a[k] for k in ('id','sequence','authorId','kind','body')} and
         page[1]['quotedMessageId'] == a['id'], 'NATIVE_QUOTE_EXPANSION')
    return rows


def await_history(im, room, origin):
    end = time.monotonic() + 72
    while time.monotonic() < end:
        rows = im.sql(room)
        if len(rows) >= 2:
            need(len(rows) == 2 and rows == [dict(id=origin, room=room, author=OWNER, body=rt.QUESTION, quote=None),
                dict(id=rows[1]['id'], room=room, author=EMPLOYEE, body=rt.ANSWER, quote=origin)], 'WORKER_QUOTED_REPLY')
            return history(im, room)
        time.sleep(.2)
    raise ValueError('WORKER_REPLY_TIMEOUT')


def exercise(root, first, second, store, profile, im, requests, mode, launcher):
    from tenant_activation import CHECKS
    from tenant_departure import DepartureControl
    need(im.sql(im.dm) == im.view(OWNER, im.dm) == [], 'TARGET_ROOM_NOT_EMPTY')
    _, room = im._api(PEER_OWNER, '/api/conversations/direct', method='POST', body={'otherId': PEER}, expected=201)
    peer_room = im._id(room['id'])
    need(peer_room not in (im.dm, im.group), 'PEER_ROOM_BINDING')
    im._verify_room(peer_room, 'direct', (PEER, PEER_OWNER))
    devices = [rt.w.enrolled(im, dict(tenant=WORKSPACE, employee=seat.employee,
                                     host=rt.HOST if seat is first else rt.HOST+'-neighbor'))
               for seat in (first, second)]
    need(devices[0][0] != devices[1][0], 'DEVICE_COLLISION')
    with rt.model(profile, (*[d[1] for d in devices], *im._tokens.values()), requests) as port:
        for seat, (computer, token), room in zip((first, second), devices, (im.dm, peer_room)):
            need(device_access(im, token) == (200, [seat.employee]), 'NATIVE_EXCLUSIVE_ASSIGNMENT')
            seat.checks = CHECKS
            seat.register(computer, token, room, im.port, port)
        need(not (first.state.exists() or second.state.exists()), 'WORKSPACE_NOT_FRESH')
        private_file(first.registry/(first.key+'.im-manage'), im.owner.encode())
        private_file(first.registry/(first.key+'.im-member'), im._tokens[OWNER].encode())
        private_file(first.registry/f'workspace-{WORKSPACE}.im-retire.lock', b'')
        with ExitStack() as stack:
            rt.mark('real_brokers')
            for seat in (first, second):
                stack.enter_context(seat.broker(launcher == 'strict'))
            try:
                for seat in (first, second):
                    ack = seat.runtime.activate(ADMIN, ORG, seat.employee, seen=seat.digest)
                    need(ack == dict(state='start_requested', digest=seat.digest), 'ACTIVATION_ACK')
                rt.mark('real_workers')
                live = [seat.ready() for seat in (first, second)]
            finally:
                emit('observation', {'startup_receiver': {seat.employee:seat.receipts for seat in (first,second)}})
            before = [worker_identity(seat) for seat in (first, second)]
            need(before[0]['pid'] != before[1]['pid'] and before[0]['namespaces']['pid'] != before[1]['namespaces']['pid'] and
                 before[0]['namespaces']['mnt'] != before[1]['namespaces']['mnt'] and
                 all(w['state']['dev'] == root.stat().st_dev and w['state']['mode'] == 0o700 for w in before), 'WORKSPACES_NOT_EXCLUSIVE')
            emit('observation', {'worker_before': before, 'ready': live, 'runtime_sha256': rt.ARCHIVE_SHA})
            rt.mark('owner_dm_before')
            origin = im.post(OWNER, im.dm, rt.QUESTION)
            transcript = await_history(im, im.dm, origin)
            emit('observation', {'dm_before': transcript})
            need(len(requests) == 1 and requests[0]['status'] == 'accepted', 'ONE_DSH_CALL')
            peer_proc, peer_files = before[1], snapshot(second.home)
            # Snapshot neighboring installation and workspace with byte+inode inventory.
            peer_reg = identity(second.registry/(second.key+'.json'))
            peer_device = identity(second.registry/(second.key+'.device'))
            parents = {p:identity(p) for p in (first.home, first.base, first.state.parent, first.registry)}
            target_before, peer_before = lifecycle(im, first), lifecycle(im, second)
            need(all(v is not None and v['revoked'] is False and v['departed'] is False and
                     v['worker_version'] == 'weyai-tenant/1' for v in (target_before, peer_before)), 'IM_LIFECYCLE_BASELINE')
            initial_wire = wire(im)
            need(not any(x['method'] == 'DELETE' for x in initial_wire) and
                 sum(x['status'] == 200 for x in initial_wire) >= 2, 'NATIVE_WIRE_BASELINE')
            rt.mark('single_signed_departure')
            driver_error = None
            try:
                try:
                    trigger(root, first, mode)
                except Exception as exc:
                    driver_error = exc
                    emit('observation', {'trigger_error': {'code':rt.safe_code(exc)}})
                rt.mark('independent_readback')
                observe_after(im, first, second, store, devices, before[0], peer_proc, peer_files,
                              peer_reg, peer_device, parents, peer_before, transcript)
                if driver_error is not None:
                    raise driver_error
                need(len(requests) == 1, 'POST_RETIRE_MODEL_ACTIVITY')
            finally:
                emit('observation', {'receiver': {seat.employee:seat.receipts for seat in (first,second)}})
    return dict(status='PASS', driver=mode, retired=first.employee, preserved=second.employee,
                external_calls=0, paid_calls=0, scripted_loopback_model_calls=len(requests),
                im_source=NATIVE_PIN, departure_writes=1, formal_release=False)


def observe_after(im, first, second, store, devices, worker, peer_proc, peer_files,
                  peer_reg, peer_device, parents, peer_before, transcript):
    from tenant_departure import DepartureControl
    key = first.key
    with store.tx() as db:
        rows = [dict(r) for r in db.execute('SELECT employee,request_id,state,checks FROM departures WHERE org=?', (ORG,))]
    for row in rows:
        row['checks'] = json.loads(row['checks'])
    control = DepartureControl(first.delivery).preview(ADMIN, ORG, first.employee)
    need(DepartureControl(second.delivery).preview(ADMIN, ORG, second.employee)['state'] == 'eligible', 'PEER_CONTROL_FENCED')
    proof = first.registry/(key+'.retire-proof')
    durable = json.loads(proof.read_bytes()) if proof.is_file() else None
    gone = worker_gone(worker)
    targets = {'workspace': first.state, 'install': first.slot, 'device_credential': first.registry/(key+'.device'),
               'active_registration': first.registry/(key+'.json')}
    local = dict(stopped=gone, absent={k:not os.path.lexists(p) for k,p in targets.items()},
                 parents_intact=all(p.exists() and identity(p) == v for p,v in parents.items()),
                 archive_exact=(first.registry/(key+'.retired-registration')).is_file() and
                      json.loads((first.registry/(key+'.retired-registration')).read_bytes()) == first.cfg,
                 receiver_fence=(first.sock_dir/(key+'-retired')).is_file())
    peer = dict(process_unchanged=worker_identity(second) == peer_proc, files_unchanged=snapshot(second.home) == peer_files,
                registration_intact=identity(second.registry/(second.key+'.json')) == peer_reg,
                device_file_intact=identity(second.registry/(second.key+'.device')) == peer_device,
                device_status=device_access(im, devices[1][1])[0], lifecycle_unchanged=lifecycle(im, second) == peer_before)
    status, _ = device_access(im, devices[0][1])
    native = lifecycle(im, first)
    _, active = im._api(rt.g_im.ADMIN, '/api/computers')
    active_ids = sorted(r['id'] for r in active)
    _, people = im._api(OWNER, '/api/participants')
    tombstone = next(r['departedAt'] for r in people if r['id'] == first.employee)
    _, conversations = im._api(OWNER, '/api/conversations')
    indexed = im.dm in [r['id'] for r in conversations]
    retained = history(im, im.dm)
    deletes = [r for r in wire(im) if r['method'] == 'DELETE']
    emit('observation', {'control_sql': rows, 'durable_broker_proof': durable, 'target_after': local,
            'peer_after': peer, 'dm_after': retained, 'native_after': dict(lifecycle=native,
             stale_device_status=status, active_computers=active_ids, tombstone=tombstone,
             room_listed=indexed, deletes=deletes)})
    expected = dict.fromkeys(first.checks, True)
    calls = [r for r in first.receipts if r['op'] == 'retire']
    need(len(calls) == len(rows) == 1 and rows[0]['employee'] == first.employee and
         calls[0]['format'] == 'de-retire/1' and calls[0]['signed'] and calls[0]['request_id'] == rows[0]['request_id'] and
         durable is not None and durable['binding'] == first.binding and durable['request_id'] == rows[0]['request_id'], 'SIGNED_BROKER_PROOF')
    need(gone and all(local['absent'].values()) and all(local[k] for k in ('parents_intact','archive_exact','receiver_fence')), 'TARGET_CLEANUP_INCOMPLETE')
    need(all(peer[k] for k in peer if k != 'device_status') and peer['device_status'] == 200, 'NEIGHBOR_AFFECTED')
    need(native['revoked'] is native['departed'] is True and status == 401 and tombstone and not indexed and
         active_ids == [second.computer] and retained == transcript, 'NATIVE_DEPARTURE_INCOMPLETE')
    need(deletes == [dict(method='DELETE', path='/api/computers/'+first.computer, status=200),
                     dict(method='DELETE', path='/api/agents/'+first.employee, status=200)], 'NATIVE_DELETE_SEQUENCE')
    need(calls[0].get('ack') == dict(state='departed',digest=first.digest,request_id=rows[0]['request_id'],checks=expected) and
         rows[0]['state'] == control['state'] == 'departed' and
         rows[0]['checks'] == control['checks'] == durable['checks'] == expected, 'SIX_CHECKS_NOT_TERMINAL')


def main(action, nonce, mode, launcher):
    need(action == 'accept' and mode in ('api','ui') and launcher in ('qa','strict') and
         re.fullmatch('[a-f0-9]{16}', nonce) and __debug__, 'ENTRY')
    rt.seats.preflight()
    cg = f'/system.slice/weyai-tenant-runtime-{nonce}.scope'
    need(Path('/proc/self/cgroup').read_text().strip() == '0::'+cg and
         Path('/sys/fs/cgroup'+cg, 'memory.swap.max').read_text().strip() == '0' and
         {name for _,name in socket.if_nameindex()} == {'lo'}, 'SCOPE')
    sys.path[:0] = [str(ROOT/'de-server/tenant'), str(SERVICE), str(rt.SVC_SOURCES['tenant_profile_receiver.py'].parent)]
    from employees import Employees
    os.environ['PATH'] = str(rt.seats.NODE.parent)+':'+os.environ['PATH']
    emit('observation', {'boundaries': dict(driver=mode, external_network='no interfaces/routes except lo',
         broker='production main and launcher' if launcher == 'strict' else 'production Broker and retirement; QA launcher with private procfs',
         target_transport='QA Linux bwrap runs unchanged non-root receiver; not Windows WslTarget',
         native='A02/G01 seeded accounts; observational HTTP completion log only', model='scripted loopback peer; actual pinned DSH')})
    profile, requests = rt.Profile(nonce), []
    try:
        with TemporaryDirectory(prefix='tenant-departure-', dir='/tmp') as tmp:
            root = Path(tmp)
            rt.mark('isolated_runtime')
            jail = root/'broker-root'
            jail.mkdir(mode=0o755)
            jail.chmod(0o755)  # account must be able to traverse / after pivot; outer root stays 0700
            first, second = prepare(jail)
            rt.mark('signed_installations')
            store = Employees(root/'control.sqlite')
            store.provision(ORG, 'Tenant Departure QA', WORKSPACE, ADMIN)
            for owner in (OWNER,PEER_OWNER):
                store.resource(ORG, 'owner', owner, 'QA '+owner)
            store.resource(ORG, 'host', rt.HOST, 'QA host')
            first.install(store, profile.fields)
            second.install(store, profile.fields | dict(owner=PEER_OWNER, name='Neighbor QA Seat'))
            rt.mark('native_cumora')
            with native_company() as im:
                result = exercise(root, first, second, store, profile, im, requests, mode, launcher)
        rt.mark('private_state_removed')
        need(not Path(tmp).exists(), 'PRIVATE_STATE_EXISTS')
        emit('result', result)
    finally:
        emit('observation', {'model': {'kind':'scripted-loopback', 'requests':requests}})


def run_in_seat_network(*args):
    # A02 uses its Python PID 1 as the guest driver. The product checks that
    # /proc/1 lives in a different NET namespace, as on a deployed machine.
    # After A02 admission, keep this thread and all its children in the original
    # private loopback namespace, and move only the PID 1 leader into an
    # additional empty NET namespace. /proc PID numbers remain aligned.
    rt.seats.preflight()
    print('@namespace '+os.readlink('/proc/self/ns/mnt'), flush=True)
    admitted = os.readlink('/proc/thread-self/ns/net')
    go, errors = Event(), []

    def scenario():
        go.wait(5)
        try:
            need(os.readlink('/proc/thread-self/ns/net') == admitted and
                 os.readlink('/proc/1/ns/net') != admitted, 'PRIVATE_PRODUCT_NETWORK')
            main(*args)
        except BaseException as exc:
            errors.append(exc)

    thread = Thread(target=scenario, name='departure-private-network')
    thread.start()
    try:
        rc = ctypes.CDLL(None, use_errno=True).unshare(0x40000000)  # CLONE_NEWNET
    finally:
        go.set()
        thread.join()
    need(rc == 0, 'PID1_NETWORK_SPLIT')
    if errors:
        raise errors[0]


if __name__ == '__main__':
    try:
        run_in_seat_network(*sys.argv[1:])
    except Exception as exc:
        emit('error', dict(stage=rt.phase, code=rt.safe_code(exc), sites=[f'{Path(f.filename).name}:{f.lineno}'
             for f in traceback.extract_tb(exc.__traceback__)[-7:]]))
        sys.exit(2)
