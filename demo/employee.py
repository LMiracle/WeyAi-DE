"""Installed sales employee: native Cumora input and quoted replies, native DSH tool.

The input pipe carries one provisioning frame and closes. Message identifiers,
text, authors and quotations are read by this process from Cumora, never from
its supervisor. The local scripted model is not real model inference.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import socket
import sys
import tempfile
import threading

MODE = 'scripted-loopback'
ORG, EMPLOYEE, REQUESTER = 'A', 'A-sales', 'A-requester'
OWNERS = ('A-backup', 'A-peer')
ASK = '请引用你要确认的那条问题，并回复「按退款日扣除」。'
ACK = '已将确认后的销售汇总回复给对应的发起人。'
TOOL = 'read_weekly_sales'
IMAGE = Path('/opt/weyai-de/running')
WEEKLY = Path('/opt/weyai-de/weekly')
POLICY = Path('/de-deployment')
DATA = Path('/de-data')
MODULES = {'weekly_engine.py', 'weekly_resident.py', 'core.mjs', 'dsh.mjs', 'aggregate.mjs'}
APPROVE = re.compile(r'(?:确认(?:[：:，,]\s*|\s+))?(?:扣除|按退款日扣除(?:退款)?)[。！!]?')


class Gate(RuntimeError):
    pass


def need(ok, code):
    if not ok:
        raise Gate(code)


def ident(s):
    return type(s) is str and bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}', s))


def sha(s):
    return hashlib.sha256(s).hexdigest()


def canon(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def emit(event, **fields):
    print(json.dumps(dict(event=event, **fields), ensure_ascii=True), flush=True)


def safe_text(text):
    return (type(text) is str and 0 < len(text.encode()) <= 4096 and not text.startswith('-') and
            not any(ord(c) < 32 or ord(c) == 127 for c in text))


@dataclass(frozen=True)
class Message:
    mid: str
    author: str
    text: str
    quote: str | None


@dataclass(frozen=True)
class Pending:
    origin: Message
    question: Message
    view: str


def sales_view(text):
    if '本周' in text and '销售' in text and not re.search('不要|无需|别汇总|不扣除|不按退款日', text):
        return 'region' if re.search('区域|分区', text) else 'total'
    return None


class Desk:
    """Deployment-lifetime correlations. Ambiguous writes never trigger retry."""
    def __init__(self, io, owner, manager_dm, requester_dm, compute):
        need(owner in OWNERS and ident(manager_dm) and ident(requester_dm) and manager_dm != requester_dm, 'ROOM_SCOPE')
        self.io, self.owner, self.manager_dm, self.requester_dm, self.compute = io, owner, manager_dm, requester_dm, compute
        self.pending = {}
        self.finished = set()
        self.seen = set()

    def current(self, room, message):
        return self.io.verified(room, message.mid) == message

    def authorized(self):
        return self.io.authorized(self.manager_dm, self.owner) and self.io.authorized(self.requester_dm, REQUESTER)

    def receive(self, room, mid):
        if room not in (self.manager_dm, self.requester_dm) or not ident(mid) or (room, mid) in self.seen:
            return
        expected = self.owner if room == self.manager_dm else REQUESTER
        msg = self.io.verified(room, mid)
        if not msg or msg.author != expected:
            return
        self.seen.add((room, mid))
        if not self.io.authorized(room, expected):
            return
        text = msg.text.strip()
        view = sales_view(text)
        if room == self.requester_dm:
            if not view or msg.quote or len(self.pending) >= 64 or not self.authorized():
                return
            which = '按区域' if view == 'region' else '总计'
            question = f'同事询问本周销售（{which}）。是否按退款日扣除退款？请引用这条消息确认。'
            qid = self.io.post(self.manager_dm, question, None)
            self.pending[qid] = Pending(msg, Message(qid, EMPLOYEE, question, None), view)
            return
        # D2: the approved owner may request their own aggregate with the explicit basis.
        # An unquoted D2 request does not select or resume any other person's pending work.
        if not msg.quote and view and any(APPROVE.fullmatch(p.strip()) for p in re.split('[，,；;]', text)[1:]):
            if self.current(room, msg):
                answer = self.compute(view)
                if self.io.authorized(room, self.owner) and self.current(room, msg):
                    self.io.post(room, answer, mid)
            return
        # D3: only the current owner's native quote can select a pending discussion.
        if msg.quote in self.finished or not self.pending:
            return
        pending = self.pending.get(msg.quote)
        if not pending or not APPROVE.fullmatch(text):
            if APPROVE.fullmatch(text) or pending:
                self.io.post(room, ASK, mid)
            return

        def scope():
            return (self.current(self.requester_dm, pending.origin) and self.current(room, pending.question) and
                    self.current(room, msg) and self.authorized())

        if not scope():
            return
        # Consume the exact acknowledgement before inference (or a possible ambiguous send).
        del self.pending[msg.quote]
        self.finished.add(msg.quote)
        answer = self.compute(pending.view)
        if not scope():
            return
        self.io.post(self.requester_dm, answer, pending.origin.mid)
        if self.io.authorized(room, self.owner) and self.current(room, msg):
            self.io.post(room, ACK, mid)


def render(view, result):
    def amounts(row):
        need(type(row) is dict and set(row) == {'sales', 'refunds', 'net'} and
             all(type(v) is int for v in row.values()) and row['sales'] - row['refunds'] == row['net'], 'NATIVE_RESULT')
        return '销售%d元，退款%d元，净额%d元' % (row['sales'], row['refunds'], row['net'])
    if view == 'total':
        return '本周' + amounts(result) + '（按退款日扣除）。'
    need(view == 'region' and type(result) is dict and result and set(result) <= {'华东', '华南'}, 'NATIVE_RESULT')
    return '本周按区域：' + '；'.join(name+'：'+amounts(result[name]) for name in sorted(result)) + '（按退款日扣除）。'


def scripted_response(req, prompt, view, call_id):
    need(req['stream'] is True and req['model'] == 'deployment-chat' and len(req['tools']) == 1 and
         req['tools'][0]['function']['name'] == TOOL, 'MODEL_PROTOCOL')
    messages = req['messages']
    need([m['content'] for m in messages if m['role'] == 'user'] == [prompt], 'MODEL_INPUT')
    last = messages[-1]
    args = dict(dataset='weekly-sales', view=view)
    if last['role'] == 'user':
        return {'tool_calls': [dict(index=0, id=call_id, type='function',
                                    function=dict(name=TOOL, arguments=json.dumps(args)))]}, 'tool_calls'
    need(last['role'] == 'tool' and last['tool_call_id'] == call_id, 'MODEL_PROTOCOL')
    selected, = messages[-2]['tool_calls']
    need(selected['id'] == call_id and selected['function']['name'] == TOOL and
         json.loads(selected['function']['arguments']) == args, 'MODEL_PROTOCOL')
    raw = last['content']
    return {'content': '数据访问未获授权。' if raw == 'ACCESS_DENIED' else render(view, json.loads(raw))}, 'stop'


@contextmanager
def local_model(prompt, view, call_id):
    class Peer(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *_):
            pass

        def do_POST(self):
            try:
                n = int(self.headers['Content-Length'])
                need(self.path == '/v1/chat/completions' and 0 < n <= 131072 and not self.headers.get('Authorization')
                     and not self.headers.get('x-api-key'), 'MODEL_PROTOCOL')
                delta, reason = scripted_response(json.loads(self.rfile.read(n)), prompt, view, call_id)
                body = b''.join(b'data: '+canon(dict(id='demo-local', object='chat.completion.chunk',
                        model='deployment-chat', choices=[dict(index=0, delta=d, finish_reason=r)]))+b'\n\n'
                        for d, r in ((dict(role='assistant', **delta), None), ({}, reason))) + b'data: [DONE]\n\n'
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except Exception:
                self.send_error(400)

    with HTTPServer(('127.0.0.1', 0), Peer) as server:
        peer = threading.Thread(target=server.serve_forever, daemon=True)
        peer.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}/v1'
        finally:
            server.shutdown()
            peer.join(6)


def installed(path, limit):
    attrs = path.stat()
    need(path == path.resolve(strict=True) and path.is_file() and attrs.st_uid == 0 and not attrs.st_mode & 0o022
         and os.statvfs(path).f_flag & os.ST_RDONLY and 0 < attrs.st_size <= limit, 'READ_ONLY_INSTALL')
    return path.read_bytes()


def deployment(boot):
    raw = installed(POLICY/'release.json', 16384)
    need(sha(raw) == boot['release'], 'APPROVAL_PIN')
    review = json.loads(raw)
    policy = json.loads(installed(POLICY/'seat.json', 8192))
    base = installed(IMAGE/'release.json', 16384)
    target = review['target']
    need(sha(base) == policy['base_release'] and json.loads(base)['target'] == target == policy['target'] and
         target['tenant'] == ORG and target['employee'] == EMPLOYEE and target['host'] == socket.gethostname(), 'BASE_BINDING')
    need(review['format'] == 'weyai-de-demo-sales/1' and review['result_scope'] == 'aggregate-only' and
         review['capability'] == TOOL and review['model'] == MODE and policy['review'] == boot['release'] and
         review['owner'] == policy['owner'] and review['owner'] in OWNERS and
         review['room'] == policy['room'] and ident(review['room']) and review['room'] != boot['requester_room'], 'APPROVED_POLICY')
    need(sha(installed(Path(__file__), 262144)) == review['employee_sha256'], 'EMPLOYEE_PIN')
    files = review['weekly_sha256']
    need(files == policy['files'] and set(files) == MODULES and
         all(sha(installed(WEEKLY/n, 2 << 20)) == h for n, h in files.items()), 'WEEKLY_PIN')
    # The tool owns the data reads. Delivery has already verified the CSV bytes;
    # do not open the data here, even for a startup digest check.
    need(DATA == DATA.resolve(strict=True) and DATA.is_dir() and DATA.stat().st_uid == 0 and
         os.statvfs(DATA).f_flag & os.ST_RDONLY, 'DATA_MOUNT')
    actor = dict(org_id=ORG, employee_id=EMPLOYEE, instance_id=target['instance'])
    session = 'de-' + sha(canon([ORG, EMPLOYEE, review['room']]))[:24]
    binding = json.loads(installed(POLICY/'binding.json', 8192))
    grant = json.loads(installed(POLICY/'grants.json', 8192))
    need(binding == review['session_binding'] == dict(actor, session_id=session) and grant == review['grant'] and
         sha(canon(grant)) == policy['grant_sha256'] and all(grant.get(k) == v for k, v in actor.items()) and
         grant['enabled'] is True and grant['datasets'] == ['weekly-sales'], 'WEEKLY_GRANT')
    legacy = json.loads(base)
    for filename in ('employee.py', 'engine.py'):
        need(sha(installed(IMAGE/'app'/filename, 2 << 20)) == legacy['employee_files'][filename], 'BASE_APP')
    sys.path.insert(0, str(WEEKLY))
    import weekly_engine
    transport = runpy.run_path(str(IMAGE/'app/employee.py'))
    return review, session, weekly_engine, transport


class Native:
    def __init__(self, boot, review, transport):
        self.device = boot['device_token']
        self.api = transport['Loopback'](boot['im_base'], ORG)
        self.recipient = transport['recipient']
        self.rooms = {review['room']: review['owner'], boot['requester_room']: REQUESTER}
        need(self.assignment(), 'ASSIGNMENT')
        self.jwt = self.api.open('/api/agents/'+EMPLOYEE+'/runtime-token', self.device, {})['token']
        who = self.rows('whoami')
        chunk = self.jwt.split('.')[1]
        claims = json.loads(base64.urlsafe_b64decode(chunk+'='*(-len(chunk)%4)))
        need((who['id'], who['kind']) == (EMPLOYEE, 'agent') and self.jwt != self.device and
             [claims[key] for key in ('sub', 'companyId', 'computerId', 'scope')] ==
             [EMPLOYEE, ORG, boot['computer'], 'agent-runner'] and ident(claims['assignmentId']), 'NATIVE_IDENTITY')

    def assigned(self):
        return self.api.open('/api/computers/me/agents', self.device)

    def assignment(self):
        return [row.get('id') for row in self.assigned()] == [EMPLOYEE]

    def cli(self, *args):
        result = self.api.open('/runtime/cli', self.jwt, {'argv': list(args)})
        need(result['ok'] is True and result['exitCode'] == 0, 'NATIVE_CLI')
        return result

    def rows(self, *args):
        return json.loads(self.cli(*args, '--json')['text'])

    def history(self, room):
        need(room in self.rooms, 'ROOM_SCOPE')
        rows = self.rows('messages', room)
        need(type(rows) is list and len(rows) <= 200, 'NATIVE_HISTORY')
        ids, seq = set(), -1
        for row in rows:
            mid, after = row.get('id'), row.get('sequence')
            need(ident(mid) and mid not in ids and type(after) is int and after > seq, 'NATIVE_HISTORY')
            ids.add(mid)
            seq = after
        return rows

    def verified(self, room, mid):
        hits = [r for r in self.history(room) if r['id'] == mid]
        if len(hits) != 1:
            return None
        row = hits[0]
        who, text, quote = (row.get(k) for k in ('author_id','body','quoted_message_id'))
        if not ((who in (EMPLOYEE, self.rooms[room])) and safe_text(text) and (quote is None or ident(quote)) and
                row.get('kind') == 'text' and not (row.get('attachments') or row.get('attachment'))):
            return None
        ctx = self.api.open('/runtime/context', self.jwt, {'conversationIds': [room]})['rows']
        facts = [r for r in ctx if r.get('id') == mid]
        expected = [ORG, room, 'direct', who, 'agent' if who == EMPLOYEE else 'human', text, 'text']
        fields = ('company_id','conversation_id','conversation_kind','author_id','author_kind','body','kind')
        if len(facts) == 1 and [facts[0].get(k) for k in fields] == expected:
            return Message(mid, who, text, quote)
        return None

    def authorized(self, room, user):
        return self.rooms.get(room) == user and self.recipient(EMPLOYEE, user, self.rows('members', room),
                                                               self.rows('participants'), self.assigned())

    def post(self, room, text, quote):
        need(room in self.rooms and safe_text(text) and (quote is None or ident(quote)), 'OUTBOUND_SCOPE')
        effect, = self.cli('reply', room, text, *([] if quote is None else ['--quote', quote]))['sideEffects']
        fields = ('event','command','medium','companyId','conversationId','authorId','quotedMessageId')
        mid = effect.get('messageId')
        need([effect.get(k) for k in fields] == ['message.posted','reply','chat',ORG,room,EMPLOYEE,quote] and
             ident(mid) and mid != quote and self.verified(room, mid) == Message(mid, EMPLOYEE, text, quote), 'POST_READBACK')
        return mid

    def heartbeat(self):
        need(self.assignment() and self.api.open('/api/computers/heartbeat', self.device,
                                                 {'version': 'weyai-de-sales-demo/1'})['ok'] is True, 'NATIVE_HEARTBEAT')
        emit('pulse')


def frames(response):
    name, parts, count = None, [], 0
    while True:
        line = response.readline(16385)
        need(line.endswith(b'\n') and len(line) <= 16384, 'WAKE_STREAM_CLOSED')
        count += len(line)
        need(count <= 65536, 'WAKE_FRAME')
        line = line.rstrip(b'\r\n')
        if not line:
            if name and parts:
                yield name, json.loads(b'\n'.join(parts))
            name, parts, count = None, [], 0
        elif line.startswith(b': ping'):
            yield 'ping', {}
        elif line.startswith(b'event:'):
            name = line[6:].strip().decode('ascii')
        elif line.startswith(b'data:'):
            parts.append(line[5:].lstrip())


def listen(io, desk, computer):
    conn, response = io.api.open('/runtime/wake-stream', io.jwt, stream=True)
    cursors = {}

    def scan(room):
        rows = io.history(room)
        anchor = cursors[room]
        need(anchor is None or any((r['id'], r['sequence']) == anchor for r in rows), 'HISTORY_GAP')
        for row in rows:
            if anchor is None or row['sequence'] > anchor[1]:
                if row.get('author_id') == io.rooms[room]:
                    desk.receive(room, row['id'])
                cursors[room] = row['id'], row['sequence']

    try:
        stream = frames(response)
        name, greeting = next(stream)
        need(name == 'ready' and greeting.get('agentId') == EMPLOYEE, 'WAKE_IDENTITY')
        for room, who in io.rooms.items():
            need(io.authorized(room, who), 'ROOM_AUTHORITY')
            rows = io.history(room)
            cursors[room] = (rows[-1]['id'], rows[-1]['sequence']) if rows else None
        io.heartbeat()
        emit('ready', computer=computer, mode=MODE)
        for name, event in stream:
            if name == 'ping':
                io.heartbeat()
                for room in io.rooms:
                    scan(room)
            elif name == 'wake' and event.get('kind') == 'wake' and event.get('reason') == 'message.new':
                room = event.get('conversationId')
                if room in io.rooms:
                    scan(room)
    finally:
        response.close()
        conn.close()


def main():
    need(os.geteuid() == 61124 and {n for _, n in socket.if_nameindex()} == {'lo'} and not Path('/mnt').exists(), 'WORKER_SCOPE')
    os.umask(0o077)
    line = sys.stdin.buffer.readline(8193)
    need(0 < len(line) <= 8192 and line.endswith(b'\n') and not sys.stdin.buffer.read(1), 'BOOT_FRAME')
    sys.stdin.close()
    boot = json.loads(line)
    need(set(boot) == {'release', 'computer', 'device_token', 'im_base', 'requester_room'} and
         bool(re.fullmatch('[0-9a-f]{64}', boot['release'])) and ident(boot['computer']) and ident(boot['requester_room']) and
         type(boot['device_token']) is str and 0 < len(boot['device_token']) <= 2048, 'BOOT_FRAME')
    review, session, engine, transport = deployment(boot)
    io = Native(boot, review, transport)

    def compute(view):
        # The grant is bound to the approved OWNER session. No requester room is
        # impersonated, and no requester text, IM token or message ID enters DSH.
        prompt = {'total': '汇总本周销售总计，按退款日扣除退款。',
                  'region': '按区域汇总本周销售，按退款日扣除退款。'}[view]
        cid = 'call-' + secrets.token_hex(12)
        with tempfile.TemporaryDirectory(prefix='de-weekly-', dir='/tmp') as home, local_model(prompt, view, cid) as url:
            try:
                reply, proof = engine.answer(IMAGE/'active', Path(home), url, '只返回已授权的周销售汇总。',
                                             ORG, EMPLOYEE, review['room'], prompt, [])
            except engine.EngineError as err:
                code = str(err) if re.fullmatch('[A-Z0-9_]{1,64}', str(err)) else 'NATIVE_ENGINE'
                raise Gate(code) from None
        call, = proof['calls']
        need(proof['sdk_exit'] == 0 and proof['session'] == session and call['id'] == cid and call['view'] == view, 'NATIVE_PROOF')
        need(call['is_error'] is False and call['data_reads'] == {'sales.csv':1, 'refunds.csv':1} and
             reply == render(view, call['result']), 'NATIVE_RESULT')
        emit('tool', call_id=cid, result_sha256=sha(canon(call['result'])), reply_sha256=sha(reply.encode()), view=view)
        return reply

    desk = Desk(io, review['owner'], review['room'], boot['requester_room'], compute)
    listen(io, desk, boot['computer'])


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        code = str(exc) if (isinstance(exc, Gate) or type(exc).__name__ == 'Gate') and re.fullmatch('[A-Z0-9_]{1,64}', str(exc)) else 'EMPLOYEE_FAILURE'
        emit('stopped', code=code)
        sys.exit(2)
