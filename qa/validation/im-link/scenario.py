"""Private Linux PID 1: real frozen Cumora/PG and archived DE worker across IM TLS."""
import hashlib
import http.client
import json
import os
import re
import resource
import select
import socket
import sqlite3
import subprocess as sp
import sys
import time
import traceback
from contextlib import ExitStack
from pathlib import Path

H = Path(__file__).resolve().parent
R = H.parents[2]
sys.path.insert(0, str(H))
import tls_fixture as tls

PY = ['/usr/bin/python3', '-IB']
SELF = [*PY, str(Path(__file__).resolve())]
CLEAN = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C.UTF-8', 'HOME': '/tmp', 'TMPDIR': '/tmp'}
TRANSIT = '192.0.2.1'
PRODUCT = R / 'de-client/transport/im-link/im_link.py'
SNAPSHOT = Path('/tmp/im-link-product/im_link.py')
PHASE = 'bootstrap'


def phase(name):
    global PHASE
    PHASE = name


def event(name, **data):
    print(json.dumps(dict(stage=name, data=data), ensure_ascii=True, sort_keys=True), flush=True)


def check(condition, code):
    if not condition:
        raise RuntimeError(code)


def command(*args):
    p = sp.run([*map(str, args)], stdin=sp.DEVNULL, capture_output=True, env=CLEAN, timeout=25)
    if p.returncode:
        # Only call with fixture setup commands that accept no credentials.
        event('command_error', command=list(map(str, args)), exit=p.returncode,
              stderr=p.stderr.decode(errors='replace')[:400])
        raise RuntimeError('SETUP_COMMAND')
    return p.stdout.decode().strip()


def snapshot_product(expected):
    source = PRODUCT.read_bytes()
    check(hashlib.sha256(source).hexdigest() == expected, 'PRODUCT_DRIFT_BEFORE_EXEC')
    SNAPSHOT.parent.mkdir(mode=0o755)
    SNAPSHOT.write_bytes(source)
    SNAPSHOT.chmod(0o444)
    return expected


def as_user(uid=65534, gid=65534):
    return ['setpriv', '--reuid='+str(uid), '--regid='+str(gid), '--clear-groups',
            '--no-new-privs', '--bounding-set=-all', '--inh-caps=-all', '--ambient-caps=-all']


def enter(keeper):
    return ['nsenter', '--target', str(keeper.pid), '--net', '--']


def close_process(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(5)
        except sp.TimeoutExpired:
            p.kill()
            p.wait(5)
    for f in (p.stdin, p.stdout):
        if f:
            f.close()


def keeper(stack):
    p = sp.Popen(['unshare', '--net', '--', *SELF, 'hold'], env=CLEAN, stdin=sp.PIPE, stdout=sp.PIPE, bufsize=0)
    stack.callback(close_process, p)
    check(bool(select.select([p.stdout], [], [], 5)[0]), 'NET_KEEPER_START_TIMEOUT')
    check(p.stdout.readline(64) == b'NET_READY\n', 'NET_KEEPER_START')
    return p


def employee_listener(employee):
    parent, child = socket.socketpair()
    with parent, child:
        p = sp.Popen([*enter(employee), *as_user(), *SELF, 'listen', str(child.fileno())],
                     env=CLEAN, pass_fds=(child.fileno(),), stdin=sp.DEVNULL)
        child.close()
        try:
            parent.settimeout(8)
            message, fds, _, _ = socket.recv_fds(parent, 64, 1)
            check(message == b'LISTEN' and len(fds) == 1 and p.wait(timeout=5) == 0, 'LISTENER_FD_HANDOFF')
            return socket.socket(fileno=fds[0])
        finally:
            close_process(p)


def open_link(stack, employee, egress, cfg, release, ca, product_sha):
    with employee_listener(employee) as listener:
        host, port = listener.getsockname()
        check(host == '127.0.0.1', 'LISTENER_NOT_LOOPBACK')
        p = sp.Popen([*enter(egress), *as_user(), *SELF, 'link', str(listener.fileno()),
                      str(release), ca, product_sha], env=CLEAN, pass_fds=(listener.fileno(),),
                     stdin=sp.PIPE, stdout=sp.PIPE, bufsize=0)
        stack.callback(close_process, p)
        p.stdin.write(json.dumps(cfg).encode()+b'\n')
        p.stdin.close()
        check(bool(select.select([p.stdout], [], [], 8)[0]), 'LINK_START_TIMEOUT')
        report = json.loads(p.stdout.readline(4096))
        check(report == dict(sha256=product_sha, net=os.readlink(f'/proc/{egress.pid}/ns/net'), uid=65534,
                             listener=[host, port]), 'LINK_EXEC_IDENTITY')
    return p, port


def prober(employee, port, token, path, body=None):
    frame = json.dumps(dict(port=port, token=token, path=path, body=body)).encode()+b'\n'
    run = sp.run([*enter(employee), *as_user(), *SELF, 'probe'], input=frame, capture_output=True, env=CLEAN, timeout=17)
    check(run.returncode == 0, 'EMPLOYEE_PROBE_EXIT_'+str(run.returncode))
    return json.loads(run.stdout)


def probe():
    f = json.loads(sys.stdin.buffer.readline(8193))
    headers = {'x-company-id': 'A', 'Authorization': 'Bearer '+f['token']}
    body = None if f['body'] is None else json.dumps(f['body'])
    if body is not None:
        headers['Content-Type'] = 'application/json'
    conn = http.client.HTTPConnection('127.0.0.1', f['port'], timeout=14)
    try:
        conn.request('GET' if body is None else 'POST', f['path'], body, headers)
        res = conn.getresponse()
        data = json.loads(res.read(1048576))
        # Deliberately project only fixed outcomes; never expose token/body/errors from a peer.
        codes = {'IM_LINK_DENIED', 'IM_UPSTREAM_UNAVAILABLE', 'IM_UPSTREAM_REFUSED'}
        code = data.get('error') if isinstance(data, dict) else None
        print(json.dumps(dict(status=res.status, error=code if code in codes else None,
                              assigned=data == [{'id': 'A-sales'}],
                              cli_ok=isinstance(data, dict) and data.get('ok') is True and data.get('exitCode') == 0)))
    finally:
        conn.close()


def start_worker(stack, q, account, employee, boot):
    uid, gid = account['uid'], account['observer_gid']
    state, run = '/var/lib/weyai-de-worker', '/run/weyai-de'
    for name, mode in ((state, 0o700), (run, 0o750)):
        p = q.target(name)
        p.mkdir(mode=mode)
        os.chown(p, uid, gid)
    p = sp.Popen([*enter(employee), 'chroot', q.ROOT, '/usr/bin/setpriv', *as_user(uid, gid)[1:],
                  '/usr/bin/env', '-i', 'PATH=/usr/bin:/bin', 'LANG=C.UTF-8', 'HOME='+state, 'TMPDIR='+state,
                  *PY, '/opt/weyai-de/service/resident.py'], env=CLEAN, stdin=sp.PIPE, stdout=sp.PIPE,
                 stderr=sp.DEVNULL, bufsize=0, umask=0o077)
    stack.callback(close_process, p)
    p.stdin.write(json.dumps(boot).encode()+b'\n')
    p.stdin.close()
    return p


def worker_event(p, name, timeout):
    check(bool(select.select([p.stdout], [], [], timeout)[0]), 'WORKER_EVENT_TIMEOUT_'+name)
    raw = p.stdout.readline(4097)
    check(0 < len(raw) <= 4096, 'WORKER_EVENT_EOF_'+name+'_'+str(p.poll()))
    value = json.loads(raw)
    if value.get('event') == 'stopped' and re.fullmatch('[A-Z0-9_]{1,64}', value.get('code', '')):
        event('resident_stopped', code=value['code'])
    check(value.get('event') == name, 'WORKER_EVENT_'+name)
    return value


def pg(query):
    return json.loads(command('setpriv', '--reuid=postgres', '--regid=postgres', '--clear-groups',
                              '/usr/lib/postgresql/16/bin/psql', '-XAtqw', '-h', '/tmp/im/s', '-p', '35432',
                              '-d', 't03_test', '-c', query))


def main(product_sha, host_mnt, host_uts, host_net, host_pid):
    check(__debug__ and os.getpid() == 1 and os.geteuid() == 0 and socket.if_nameindex() == [(1, 'lo')], 'NOT_ISOLATED_PID1')
    namespaces = {n: os.readlink('/proc/self/ns/'+n) for n in ('mnt', 'uts', 'net', 'pid')}
    check(all(namespaces[n] != old for n, old in zip(namespaces, (host_mnt, host_uts, host_net, host_pid))), 'HOST_NAMESPACES')
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    phase('private_mounts')
    command('mount', '-t', 'tmpfs', '-o', 'mode=1777,nosuid,nodev,size=1800M', 'im-link-qa', '/tmp')
    check(command('stat', '-f', '-c', '%T', '/tmp') == 'tmpfs', 'PRIVATE_TMPFS')
    socket.sethostname(b'A-test-linux')
    command('ip', 'link', 'set', 'lo', 'up')
    event('isolated', namespaces=namespaces, initial_interfaces=['lo'], tmpfs=True, provider_egress=False)
    snap = snapshot_product(product_sha)
    phase('frozen_install')
    sys.path.insert(0, str(H.parent/'systemd-worker'))
    import isolated_manager as existing
    q = existing.q
    digest, account = existing.prepare('im-link-qa')
    q.bind(q.target(q.STORE), q.target('/opt/weyai-de/running'))
    release = q.target('/opt/weyai-de/running/release.json')
    target = json.loads(release.read_bytes())['target']
    check(q.filehash(release) == digest and os.statvfs(release).f_flag & os.ST_RDONLY, 'PUBLISHED_RELEASE')
    image = release.parent
    inventory = lambda: {p.relative_to(image).as_posix(): q.filehash(p) for p in image.rglob('*') if p.is_file()}
    before = inventory()
    for p in (q.target('/opt/weyai-de/service/resident.py'), image/'active/deepseek-harness-sdk-runtime-linux-x64'):
        check(p.is_file(), 'ARCHIVED_WORKER_OR_DSH_MISSING')
    imcase = existing.load('im_fixture', H.parent/'resident/scenario.py')
    phase('cumora_boot')
    with ExitStack() as stack:
        # The fixed starter verifies its only interface is lo; build the transit after it is ready.
        im, im_port, (owner, user, outsider) = imcase.start_im()
        stack.callback(close_process, im)
        check(pg('select to_json(current_setting(\'server_version\'));').startswith('16.'), 'PG16_FIXTURE')
        event('cumora_ready', pg_major=16, commit='c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b', real_http=True)
        phase('network_topology')
        employee, egress = keeper(stack), keeper(stack)
        enet, xnet = (os.readlink(f'/proc/{p.pid}/ns/net') for p in (employee, egress))
        check(len({enet, xnet, namespaces['net'], host_net}) == 4, 'NETWORK_NAMESPACES_NOT_DISTINCT')
        command(*enter(employee), 'ip', 'link', 'set', 'lo', 'up')
        command(*enter(egress), 'ip', 'link', 'set', 'lo', 'up')
        command('ip', 'link', 'add', 'tls-transit', 'type', 'veth', 'peer', 'name', 'link-transit')
        command('ip', 'link', 'set', 'link-transit', 'netns', egress.pid)
        command('ip', 'addr', 'add', '192.0.2.2/30', 'dev', 'tls-transit')
        command('ip', 'addr', 'add', tls.IP+'/32', 'dev', 'tls-transit')
        command('ip', 'link', 'set', 'tls-transit', 'up')
        command(*enter(egress), 'ip', 'addr', 'add', TRANSIT+'/30', 'dev', 'link-transit')
        command(*enter(egress), 'ip', 'link', 'set', 'link-transit', 'up')
        command(*enter(egress), 'ip', 'route', 'add', tls.IP+'/32', 'via', '192.0.2.2', 'dev', 'link-transit')
        for ns, names in (([], {'lo', 'tls-transit'}), (enter(egress), {'lo', 'link-transit'}),
                          (enter(employee), {'lo'})):
            found = {r['ifname'] for r in json.loads(command(*ns, 'ip', '-json', 'link', 'show'))}
            check(found == names, 'UNEXPECTED_INTERFACES')
            for family in ('-4', '-6'):
                check(not command(*ns, 'ip', family, 'route', 'show', 'default'), 'DEFAULT_ROUTE')
        routes = json.loads(command(*enter(egress), 'ip', '-j', 'route', 'get', tls.IP))
        check(len(routes) == 1 and routes[0]['dev'] == 'link-transit' and routes[0]['prefsrc'] == TRANSIT, 'TLS_ROUTE')
        event('isolated_routes', employee=enet, employee_interfaces=['lo'], egress=xnet, cumora=namespaces['net'],
              egress_route=routes[0], default_routes=0, endpoint=tls.IP, transit='192.0.2.0/30')
        phase('cumora_enroll')
        api = imcase.call_api
        try:
            code = api(im_port, '/api/computers', owner, {}, 201)['code']
            pair = api(im_port, '/api/computers/pair', payload={'code':code, 'hostName':target['host'], 'engines':['claude']})
            computer, device = pair['computerId'], pair['deviceToken']
            check(pair['companyId'] == target['tenant'] and re.fullmatch(r'comp-[0-9a-f-]+', computer), 'FIXTURE_PAIR_SCOPE')
            api(im_port, '/api/agents/A-sales/computer', owner, {'computerId':computer, 'engine':'claude'})
        except AssertionError as exc:
            event('cumora_http_error', route=exc.args[0][0], status=exc.args[0][1])
            raise
        phase('tls_certificates')
        # The directory contents never leave tmpfs. Only the CA's public PEM must be traversable by nobody.
        tlsdir = Path('/tmp/im-link-certs')
        ca, leaves = tls.certificates(tlsdir)
        ca_public = Path('/tmp/im-link-product/enrolled-ca.pem')
        ca_public.write_bytes(Path(ca).read_bytes())
        ca_public.chmod(0o444)
        ca = str(ca_public)
        cfg = dict(release=digest, org=target['tenant'], employee=target['employee'], im=target['im'],
                   computer=computer, device_sha256=hashlib.sha256(device.encode()).hexdigest(),
                   host=tls.HOST, ip=tls.IP, port=0, cert_sha256=leaves['pinned'][1])
        phase('wrong_certificates')
        for case in ('wrong-leaf', 'wrong-hostname', 'untrusted-ca'):
            context, offered_pin = leaves[case]
            with ExitStack() as attempt:
                wrong = attempt.enter_context(tls.TlsIngress(context))
                pin = cfg['cert_sha256'] if case == 'wrong-leaf' else offered_pin
                _, port = open_link(attempt, employee, egress, dict(cfg, port=wrong.server_address[1], cert_sha256=pin), release, ca, snap)
                reply = prober(employee, port, device, '/api/computers/me/agents')
                check(wrong.finished.wait(5), 'TLS_NEGATIVE_ATTEMPT_NOT_OBSERVED')
                stats = wrong.stats()
                event('tls_negative', case=case, response=reply, observed=stats, configured_pin=pin, offered_pin=offered_pin)
                check(reply['status'] == 502 and reply['error'] == 'IM_UPSTREAM_UNAVAILABLE', 'TLS_NEGATIVE_RESPONSE')
                check(stats == dict(tcp_accepts=1, tls_handshakes=int(case == 'wrong-leaf'),
                                    tls_failures=int(case != 'wrong-leaf'), server_names=[tls.HOST],
                                    source_ips=[TRANSIT], errors=[], http_application_bytes=0, http_requests=0),
                      'TLS_NEGATIVE_APP_BYTES_OR_HANDSHAKE')
        phase('resident_start')
        relay = stack.enter_context(tls.TlsIngress(leaves['pinned'][0], im_port))
        link, link_port = open_link(stack, employee, egress, dict(cfg, port=relay.server_address[1]), release, ca, snap)
        assigned = prober(employee, link_port, device, '/api/computers/me/agents')
        check(assigned == dict(status=200, error=None, assigned=True, cli_ok=False), 'TLS_POSITIVE_ASSIGNMENT')
        question, answer = '请汇总两笔合成金额：104元和207元，只返回合计。', '合计311元。'
        model = stack.enter_context(tls.ScriptedModel(employee_listener(employee), question, answer))
        model_port = model.server_address[1]
        boot = dict(im_base=f'http://127.0.0.1:{link_port}', model_base=f'http://127.0.0.1:{model_port}/v1',
                    computer=computer, release=digest, device_token=device)
        w = start_worker(stack, q, account, employee, boot)
        ready = worker_event(w, 'ready', 25)
        check(ready['computer'] == computer and relay.wake_token and not relay.stream_origin_eof.is_set(), 'LIVE_RESIDENT_STREAM')
        worker_ns = os.readlink(f'/proc/{w.pid}/ns/net')
        check(worker_ns == enet and os.readlink(f'/proc/{link.pid}/ns/net') == xnet, 'ACTUAL_PROCESS_NETNS')
        resident_status = Path(f'/proc/{w.pid}/status').read_text().splitlines()
        get = lambda key: next(line for line in resident_status if line.startswith(key+':')).split(':', 1)[1].split()
        check(get('Uid') == [str(account['uid'])]*4 and int(get('CapEff')[0], 16) == 0 and get('NoNewPrivs') == ['1'], 'RESIDENT_PRIVILEGES')
        event('resident_ready', release=digest, computer=computer, worker_namespace=worker_ns, link_namespace=xnet,
              im_listener=['127.0.0.1', link_port], model_listener=['127.0.0.1', model_port], worker_uid=account['uid'],
              im_link_sha256=snap, dsh_sha256=before['active/deepseek-harness-sdk-runtime-linux-x64'], read_only=True)
        phase('dm_and_history')
        room = api(im_port, '/api/conversations/direct', user, {'otherId':'A-sales'}, 201)['id']
        path = f'/api/conversations/{room}/messages'
        mid = api(im_port, path, user, {'body':question, 'clientId':'im-link-fixed-qa-1'}, 202)['id']
        posted = worker_event(w, 'posted', 75)
        check(posted['room'] == room and posted['origin'] == mid and posted['sdk_exit'] == 0, 'DSH_POST')
        rows = [dict(id=mid, room=room, author='A-requester', body=question, quote=None),
                dict(id=posted['reply'], room=room, author='A-sales', body=answer, quote=mid)]

        def history():
            return [dict(id=m['id'], room=m['conversationId'], author=m['authorId'], body=m['body'],
                         quote=m.get('quotedMessageId')) for m in api(im_port, path, user)]

        check(history() == rows and model.counts() == dict(requests=1, matched=1), 'USER_HISTORY_OR_DSH')
        api(im_port, path, outsider, expected=404)
        event('user_history', messages=rows, nonparticipant_status=404, sdk_exit=posted['sdk_exit'], model=model.counts())
        phase('device_revocation')
        old = relay.wake_token
        proof = {'argv':['whoami', '--json']}
        check(prober(employee, link_port, old, '/runtime/cli', proof)['cli_ok'], 'ORIGINAL_RUNTIME_NOT_AUTHORIZED')
        check(w.poll() is None and not relay.stream_origin_eof.is_set(), 'STREAM_CLOSED_BEFORE_REVOCATION')
        api(im_port, '/api/computers/'+computer, owner, method='DELETE')
        revoked_at = time.monotonic()
        denied = prober(employee, link_port, old, '/runtime/cli', proof)
        reply_denied = prober(employee, link_port, old, '/runtime/cli', {'argv':['reply', room, '撤权后不应写入。', '--quote', mid]})
        wake_denied = prober(employee, link_port, old, tls.WAKE)
        for denial in (denied, reply_denied, wake_denied):
            check(denial['status'] == 403 and denial['error'] == 'IM_UPSTREAM_REFUSED', 'OLD_RUNTIME_NOT_NATIVE_REFUSAL')
        check(relay.stream_origin_eof.wait(30), 'NO_NATIVE_STREAM_EOF_AFTER_REVOCATION')
        stopped = worker_event(w, 'stopped', 5)
        check(stopped.get('code') == 'STREAM_CLOSED' and w.wait(5) == 2, 'RESIDENT_WAKE_STREAM_DID_NOT_CLOSE')
        with relay.lock:
            statuses = relay.origin[:]
        check(sum(r == dict(method='POST', path='/runtime/cli', origin_status=403) for r in statuses) == 2 and
              sum(r == dict(method='GET', path=tls.WAKE, origin_status=403) for r in statuses) == 1, 'REVOKE_ORIGIN_HTTP')
        event('device_revoked', native_statuses=[403, 403, 403], denied_operations=['whoami', 'quoted_reply', 'wake-stream'],
              original_stream_native_eof=True, resident_exit=2, resident_code=stopped['code'],
              stream_closure_elapsed_ms=round((time.monotonic()-revoked_at)*1000))
        phase('sql_readback')
        db = pg("select json_build_object('messages',(select json_agg(json_build_object('id',id,'room',conversation_id,"
                "'author',author_id,'body',body,'quote',quoted_message_id) order by sequence) from messages where company_id='A'),"
                "'runs',(select count(*) from agent_runs),'llm',(select count(*) from llm_calls),"
                "'revoked',(select count(*) from computers where id='"+computer+"' and company_id='A' and revoked_at is not null));")
        check(db == dict(messages=rows, runs=0, llm=0, revoked=1) and history() == rows and
              model.counts() == dict(requests=1, matched=1), 'SQL_OR_REVOKED_WRITE')
        with sqlite3.connect(q.target(q.STATE).as_uri()+'?mode=ro', uri=True) as db_local:
            check(db_local.execute('select room,id from origin').fetchall() == [(room,mid)], 'RESIDENT_ORIGIN_READBACK')
        stats = relay.stats()
        check(stats['source_ips'] == [TRANSIT] and stats['server_names'] == [tls.HOST] and not stats['errors'] and
              stats['tls_failures'] == 0 and stats['http_requests'] == len(statuses), 'POSITIVE_TLS_BOUNDARY')
        check(before == inventory(), 'FROZEN_PUBLISH_CHANGED')
        event('sql_readback', **db, resident_origin_count=1, tls_positive=stats, relay_origin=statuses,
              published_snapshot_unchanged=True)
    event('complete', status='PASS_LOCAL_ISOLATED_IM_LINK', product_sha256=snap, release=digest,
          systemd_socket_activation=False, host_packages_modified=False, ssh_used=False, external_model_used=False)


def dispatch():
    if sys.argv[1] == 'hold':
        check(socket.if_nameindex() == [(1, 'lo')], 'KEEPER_ISOLATION')
        print('NET_READY', flush=True)
        sys.stdin.buffer.read(1)
    elif sys.argv[1] == 'listen':
        tls.employee_listener(int(sys.argv[2]))
    elif sys.argv[1] == 'link':
        fd, release, ca, expected = sys.argv[2:]
        raw = SNAPSHOT.read_bytes()
        actual = hashlib.sha256(raw).hexdigest()
        check(actual == expected and os.geteuid() == 65534, 'LINK_PRODUCT_SNAPSHOT')
        module = {'__name__':'candidate_im_link', '__file__':str(SNAPSHOT)}
        exec(compile(raw, str(SNAPSHOT), 'exec'), module)
        with socket.socket(fileno=int(fd)) as listener:
            cfg = json.loads(sys.stdin.buffer.readline(8193))
            print(json.dumps(dict(sha256=actual, net=os.readlink('/proc/self/ns/net'), uid=os.geteuid(),
                                  listener=listener.getsockname())), flush=True)
            module['serve'](listener, cfg, Path(release).read_bytes(), ca)
    elif sys.argv[1] == 'probe':
        probe()
    elif sys.argv[1] == 'scenario':
        main(*sys.argv[2:])
    else:
        raise RuntimeError('SCENARIO_MODE')


if __name__ == '__main__':
    try:
        dispatch()
    except Exception as exc:
        # Evidence may retain locations/OS codes, but not arbitrary exception values or process output.
        trace = traceback.extract_tb(exc.__traceback__)
        code = exc.args[0] if type(exc) is RuntimeError and exc.args and isinstance(exc.args[0], str) else ''
        event('failure', phase=PHASE, mode=sys.argv[1], type=type(exc).__name__,
              code=code if re.fullmatch('[A-Z0-9_-]{1,95}', code) else None,
              errno=getattr(exc, 'errno', None), at=[f'{Path(x.filename).name}:{x.lineno}:{x.name}' for x in trace[-5:]])
        raise SystemExit(2) from None
