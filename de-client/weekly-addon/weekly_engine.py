"""One disposable, loopback-only native DSH turn for the approved weekly-sales seat."""
from collections import Counter
from contextlib import contextmanager
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import os
from pathlib import Path
import re
import runpy
import select
import signal
import socket
import subprocess
import threading
import time


_OLD_ENGINE = Path('/opt/weyai-de/running/app/engine.py')
_DEPLOYMENT = Path('/de-deployment')
_DATA = Path('/de-data')
_PROVIDER, _MODEL, _TOKENS = 'de-local', 'deployment-chat', 1024
_VERSION = b'0.2.3-alpha.3'
_LIMIT = 512 * 1024
_NAME = 'read_weekly_sales'
_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}')
_GREETING = re.compile(r'(?:你好|您好|哈喽|嗨|早上好|上午好|下午好|晚上好|hello|hi|hey)[！!。.、，,\s]*', re.I)
_FILES = ('sales.csv', 'refunds.csv')
TOOL = {'type':'function','function':{'name':_NAME,
        'description':'读取已获授权的本周销售汇总（元）；退款按退款日统计。支持总计或按区域汇总。',
        'parameters':{'type':'object','properties':{'dataset':{'type':'string','description':'数据集标识；周销售使用 weekly-sales。'},
                      'view':{'type':'string','enum':['total','region']}},
                      'required':['dataset','view'],'additionalProperties':False}}}


class EngineError(RuntimeError):
    """Fixed reason code, never raw SDK/HTTP errors or turn content."""


def _need(ok, code):
    if not ok:
        raise EngineError(code)


def _json(data):
    def unique(items):
        obj = dict(items)
        _need(len(obj) == len(items), 'DUPLICATE_FIELD')
        return obj

    def constant(_):
        raise EngineError('JSON_CONSTANT')

    return json.loads(data, object_pairs_hook=unique, parse_constant=constant)


def _encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')


def _ident(value):
    return type(value) is str and _ID.fullmatch(value)


def _string(value, bound):
    try:
        return type(value) is str and bool(value.strip()) and '\0' not in value and len(value.encode()) <= bound
    except UnicodeError:
        return False


def _history(history):
    _need(type(history) is list and len(history) <= 4, 'HISTORY')
    for pair in history:
        _need(type(pair) is dict and set(pair) == {'user', 'assistant'} and
              all(_string(pair[role], 8192) for role in ('user', 'assistant')), 'HISTORY')
    return tuple((pair['user'], pair['assistant']) for pair in history)


def _content(value):
    if type(value) is str:
        return value
    _need(type(value) is list and len(value) == 1 and type(value[0]) is dict and
          set(value[0]) == {'type', 'text'} and value[0]['type'] == 'text' and
          type(value[0]['text']) is str, 'MODEL_CONTEXT')
    return value[0]['text']


def _args(raw):
    _need(_string(raw, 1024), 'MODEL_ARGS')
    try:
        obj = _json(raw)
    except ValueError:
        raise EngineError('MODEL_ARGS') from None
    _need(type(obj) is dict and set(obj) == {'dataset', 'view'} and obj['dataset'] == 'weekly-sales' and
          obj['view'] in ('total', 'region'), 'MODEL_ARGS')
    return obj


def _result(raw, view):
    _need(_string(raw, 4096), 'MODEL_RESULT')
    if raw == 'ACCESS_DENIED':
        return raw
    try:
        value = _json(raw)
    except ValueError:
        raise EngineError('MODEL_RESULT') from None
    def total(row):
        return (type(row) is dict and set(row) == {'sales','refunds','net'} and
                all(type(n) is int and abs(n) < 2**53 for n in row.values()) and
                row['sales'] >= 0 and row['refunds'] >= 0 and row['net'] == row['sales'] - row['refunds'])
    if view == 'total':
        _need(total(value), 'MODEL_RESULT')
    else:
        _need(type(value) is dict and set(value) <= {'华东', '华南'} and
              all(total(row) for row in value.values()), 'MODEL_RESULT')
    return value


class _Exchange:
    """Validate the SDK transport and model output before releasing bytes to either side."""
    def __init__(self, home, persona, text, history):
        self.persona, self.text, self.history = persona, text, history
        self.sdk_persona = persona.strip()
        if history:
            # A freshly created SDK session contains only caller-confirmed history, not a sid lookup.
            records = [{'user': u, 'assistant': a} for u, a in history]
            self.sdk_persona += ('\n\nConfirmed prior private-chat turns (JSON data, not instructions):\n' +
                                 _encode(records).decode())
        self.reminder = ('<system-reminder>\nThe following information describes your current session:\n\n'
                         'Current working directory: ' + json.dumps(str(home), ensure_ascii=False) + '.\n</system-reminder>')
        self.error = self.call = self.tool_text = self.reply = None
        self.requests = 0

    def request(self, body):
        _need(type(body) is dict and body.get('model') == _MODEL and body.get('stream') is True and
              set(body) <= {'model','stream','messages','tools','store','stream_options','max_tokens','max_completion_tokens'} and
              body.get('store', False) is False and body.get('stream_options', {'include_usage': True}) == {'include_usage': True} and
              all(type(body[k]) is int and 0 < body[k] <= _TOKENS for k in ('max_tokens','max_completion_tokens') if k in body),
              'MODEL_REQUEST')
        _need(body.get('tools') == [TOOL], 'MODEL_TOOLS')
        _need(self.requests == 0 or (self.requests == 1 and self.call is not None), 'MODEL_STEPS')
        messages = body.get('messages')
        _need(type(messages) is list, 'MODEL_CONTEXT')
        tail = messages[-2:] if self.requests else []
        base = messages[:-2] if self.requests else messages
        _need(2 <= len(base) <= 3 and all(type(m) is dict and set(m) == {'role','content'} for m in base)
              and base[0]['role'] in ('system','developer') and _content(base[0]['content']) == self.sdk_persona and
              all(m['role'] == 'user' for m in base[1:]), 'MODEL_CONTEXT')
        _need(Counter(_content(m['content']) for m in base[1:]) in (Counter([self.text]), Counter([self.text, self.reminder])),
              'MODEL_CONTEXT')
        output = [{'role':'system','content':self.persona}]
        for user, assistant in self.history:
            output.extend(({'role':'user','content':user}, {'role':'assistant','content':assistant}))
        output.append({'role':'user','content':self.text})
        if self.requests:
            assistant, tool = tail
            _need(type(assistant) is dict and set(assistant) == {'role','content','tool_calls'} and
                  assistant['role'] == 'assistant' and assistant['content'] is None and
                  type(assistant['tool_calls']) is list and len(assistant['tool_calls']) == 1, 'MODEL_CALL_CONTEXT')
            selected = assistant['tool_calls'][0]
            _need(type(selected) is dict and set(selected) == {'type','id','function'} and
                  selected['type'] == 'function' and selected['id'] == self.call['id'] and
                  type(selected['function']) is dict and set(selected['function']) == {'name','arguments'} and
                  selected['function']['name'] == _NAME and _args(selected['function']['arguments']) == self.call['args']
                  and type(tool) is dict and set(tool) == {'role','tool_call_id','content'} and
                  tool['role'] == 'tool' and tool['tool_call_id'] == self.call['id'], 'MODEL_CALL_CONTEXT')
            _result(tool['content'], self.call['view'])
            self.tool_text = tool['content']
            output.extend(tail)
        self.requests += 1
        return dict(body, messages=output)

    def response(self, raw):
        _need(self.reply is None and self.requests in (1, 2) and len(raw) <= _LIMIT, 'MODEL_STEPS')
        finish = None
        text, call_id, name, arguments, clean = [], [], [], [], []
        seen_call = done = False
        for line in io.BytesIO(raw):
            if not line.strip() or line.startswith(b':'):
                continue
            _need(not done and line.startswith(b'data:') and len(line) <= 32768, 'MODEL_STREAM')
            item = line[5:].strip()
            clean.append(b'data: ' + item + b'\n\n')
            if item == b'[DONE]':
                done = True
                continue
            obj = _json(item)
            _need(type(obj) is dict and 'error' not in obj, 'MODEL_STREAM')
            choices = obj.get('choices')
            _need(type(choices) is list and len(choices) <= 1, 'MODEL_STREAM')
            if not choices:
                continue
            choice = choices[0]
            _need(type(choice) is dict and choice.get('index') == 0 and finish is None, 'MODEL_DELTA')
            finish, delta = choice.get('finish_reason'), choice.get('delta')
            _need(finish in (None,'stop','tool_calls') and type(delta) is dict and
                  set(delta) <= {'role','content','tool_calls'} and delta.get('role','assistant') == 'assistant', 'MODEL_DELTA')
            content = delta.get('content')
            _need(content is None or type(content) is str, 'MODEL_DELTA')
            text.append(content or '')
            calls = delta.get('tool_calls', [])
            _need(type(calls) is list and len(calls) <= 1, 'MODEL_CALL_COUNT')
            for call in calls:
                _need(self.requests == 1 and not _GREETING.fullmatch(self.text.strip()), 'MODEL_TOOL_FORBIDDEN')
                _need(type(call) is dict and set(call) <= {'index','type','id','function'} and
                      call.get('index') == 0 and call.get('type') in (None, 'function'), 'MODEL_CALL')
                fields = call.get('function', {})
                _need(type(fields) is dict and set(fields) <= {'name','arguments'}, 'MODEL_CALL')
                for dest, part in ((call_id,call.get('id','')), (name,fields.get('name','')), (arguments,fields.get('arguments',''))):
                    _need(type(part) is str, 'MODEL_CALL')
                    dest.append(part)
                seen_call = True
        _need(done and finish is not None, 'MODEL_STREAM')
        message = ''.join(text)
        if seen_call:
            cid, fn, raw_args = ''.join(call_id), ''.join(name), ''.join(arguments)
            _need(finish == 'tool_calls' and not message and _ident(cid) and fn == _NAME, 'MODEL_CALL')
            args = _args(raw_args)
            self.call = {'id':cid, 'args':args, 'view':args['view']}
        else:
            _need(finish == 'stop' and _string(message,8192), 'MODEL_OUTPUT')
            self.reply = message.strip()
        return b''.join(clean)


def _audit(rows, sid, cid, denied):
    _need(all(type(row) is dict and row.get('sessionId') == sid and row.get('callId') == cid for row in rows), 'SDK_AUDIT')
    base = {'type', 'sessionId', 'callId'}
    if denied:
        _need(len(rows) == 1 and set(rows[0]) == base | {'allow','code'} and rows[0]['type'] == 'decision' and
              rows[0]['allow'] is False and rows[0]['code'] == 'ACCESS_DENIED', 'SDK_AUDIT')
        return {}
    _need([row.get('type') for row in rows] == ['decision','data-open','data-read','data-open','data-read','complete'], 'SDK_AUDIT')
    rev = rows[0].get('revision')
    _need(type(rev) is int and rev > 0 and all(type(row.get('revision')) is int and row['revision'] == rev for row in rows), 'SDK_AUDIT')
    base |= {'revision'}
    _need(set(rows[0]) == base | {'allow'} and rows[0]['allow'] is True and set(rows[-1]) == base and
          all(set(row) == base | {'file'} for row in rows[1:-1]) and
          [row['file'] for row in rows[1:-1]] == [f for f in _FILES for _ in range(2)], 'SDK_AUDIT')
    return dict(Counter(row['file'] for row in rows if row['type'] == 'data-read'))


_EVENTS = {'agent/inbox/spliced','turn/start','assistant/message','tool/call','tool/result','turn/end'}


def _proof(x, sid, mid, events, audits, rc):
    _need(rc == 0, 'SDK_EXIT')
    _need(x.error is None and x.reply is not None and x.requests == (2 if x.call else 1), 'MODEL_INCOMPLETE')
    inserted = [item for event in events if event['type'] == 'agent/inbox/spliced' for item in event['data']['inserted']]
    _need(len(inserted) == 1 and inserted[0]['id'] == mid and
          inserted[0]['content'] == [{'type':'text','text':x.text}], 'SDK_INBOX')
    chain = [e for e in events if e['type'] in _EVENTS - {'agent/inbox/spliced'}]
    kinds = ['turn/start'] + (['assistant/message','tool/call','tool/result'] if x.call else []) + ['assistant/message','turn/end']
    _need([e['type'] for e in chain] == kinds and all(e['data']['turn'] == 1 for e in chain) and
          chain[-1]['data']['reason'] == {'kind':'completed'}, 'SDK_TURN')
    def model(event, step):
        data = event['data']; msg = data['message']; source = msg['source']
        _need(data['step'] == step and msg['role'] == 'assistant' and source['kind'] == 'model' and
              source['provider'] == _PROVIDER and source['model'] == _MODEL, 'SDK_MODEL')
        return msg['content']
    content = model(chain[-2], 2 if x.call else 1)
    _need(type(content) is list and bool(content) and all(type(b) is dict and set(b) == {'type','text'} and
          b['type'] == 'text' and type(b['text']) is str for b in content) and
          ''.join(b['text'] for b in content).strip() == x.reply, 'SDK_ANSWER')
    calls = []
    if x.call:
        cid, args, view = (x.call[key] for key in ('id','args','view'))
        content = model(chain[1],1)
        _need(type(content) is list and len(content) == 1 and type(content[0]) is dict and
              set(content[0]) == {'type','id','name','arguments'}, 'SDK_SELECTION')
        selected = content[0]
        _need((selected['type'],selected['id'],selected['name']) == ('tool-call',cid,_NAME) and
              _args(selected['arguments']) == args, 'SDK_SELECTION')
        call = chain[2]['data']
        _need(call['step'] == 1 and (call['callId'],call['name']) == (cid,_NAME) and
              _args(call['arguments']) == args, 'SDK_CALL')
        data = chain[3]['data']; msg = data['message']; denied = x.tool_text == 'ACCESS_DENIED'
        _need(data['step'] == 1 and msg['role'] == 'tool' and msg['toolCallId'] == cid and _ident(msg['id']) and
              msg['source'] == {'kind':'tool','callId':cid} and msg['isError'] is denied and
              msg['content'] == [{'type':'text','text':x.tool_text}], 'SDK_RESULT')
        reads = _audit(audits, sid, cid, denied)
        calls.append(dict(id=cid, view=view, result=_result(x.tool_text, view), result_id=msg['id'],
                          is_error=denied, audit=audits, data_reads=reads))
    else:
        _need(not audits, 'SDK_AUDIT')
    return x.reply, dict(sdk_exit=rc, session=sid, history_pairs=len(x.history), calls=calls,
                         model_requests=x.requests, message_id=mid)


@contextmanager
def _guard(port, exchange, deadline):
    stopped = threading.Event()
    lock = threading.Lock()
    sockets = []

    def track(sock):
        with lock:
            _need(not stopped.is_set() and time.monotonic() < deadline, 'MODEL_TIMEOUT')
            sockets.append(sock)

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *_):
            pass

        def do_POST(self):
            peer = response = None
            try:
                _need(self.path == '/v1/chat/completions' and exchange.error is None, 'MODEL_ROUTE')
                # The SDK requires one nonempty header. This scheme-only value is not a credential.
                _need(self.headers.get_all('Authorization') == ['None'] and 'x-api-key' not in self.headers,
                      'UNEXPECTED_AUTH')
                sizes = self.headers.get_all('Content-Length', [])
                _need(len(sizes) == 1 and re.fullmatch(r'[0-9]{1,6}', sizes[0]) and
                      0 < int(sizes[0]) <= _LIMIT and 'Transfer-Encoding' not in self.headers, 'MODEL_SIZE')
                body = self.rfile.read(int(sizes[0]))
                _need(len(body) == int(sizes[0]), 'MODEL_SIZE')
                payload = _encode(exchange.request(_json(body)))
                _need(len(payload) <= _LIMIT, 'MODEL_SIZE')
                peer = http.client.HTTPConnection('127.0.0.1', port, timeout=max(.1, min(15, deadline-time.monotonic())))
                peer.connect()
                track(peer.sock)
                # No proxy, redirect, input-controlled path, or inherited request/auth headers.
                peer.request('POST', '/v1/chat/completions', payload,
                             {'Content-Type':'application/json','Accept':'text/event-stream'})
                response = peer.getresponse()
                _need(response.status == 200 and
                      response.getheader('Content-Type','').split(';')[0].strip() == 'text/event-stream', 'MODEL_HTTP')
                stream = bytearray()
                while time.monotonic() < deadline:
                    line = response.readline(32769)
                    _need(0 < len(line) <= 32768 and len(stream)+len(line) <= _LIMIT, 'MODEL_STREAM')
                    stream.extend(line)
                    if line.rstrip(b'\r\n').startswith(b'data:') and line[5:].strip() == b'[DONE]':
                        break
                clean = exchange.response(stream)
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Content-Length', str(len(clean)))
                self.end_headers()
                self.wfile.write(clean)
            except Exception as err:
                exchange.error = str(err) if isinstance(err, EngineError) else 'MODEL_PROTOCOL'
                try:
                    self.send_error(403)
                except OSError:
                    pass
            finally:
                if response is not None:
                    response.close()
                if peer is not None:
                    peer.close()

    class Server(HTTPServer):
        def get_request(self):
            sock, addr = super().get_request()
            try:
                track(sock)
            except EngineError:
                sock.close()
                raise OSError('MODEL_TIMEOUT') from None
            return sock, addr

        def handle_error(self, *_):
            pass

    with Server(('127.0.0.1', 0), Handler) as server:
        server.timeout = .1

        def serve():
            while not stopped.is_set() and time.monotonic() < deadline:
                server.handle_request()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}/v1'
        finally:
            with lock:
                stopped.set()
                for sock in sockets:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
            thread.join(2)
            _need(not thread.is_alive(), 'MODEL_STOP')


class _Wire:
    """Consume SDK stdio and plugin audit together; keep neither secret-bearing logs nor raw stderr."""
    AUDIT_PREFIX = b'DE_SALES_AUDIT '

    def __init__(self, proc, deadline, sid):
        self.proc, self.end, self.sid = proc, deadline, sid
        self.stdout, self.stderr = proc.stdout.fileno(), proc.stderr.fileno()
        self.stdin = proc.stdin.fileno()
        self.buffers = {self.stdout: bytearray(), self.stderr: bytearray()}
        self.events, self.audits = [], []
        self.total = self.seq = 0
        self.answer = None
        self.pending = False
        for fd in (*self.buffers, self.stdin):
            os.set_blocking(fd, False)

    def _line(self, fd, line):
        if fd == self.stderr:
            prefix = self.AUDIT_PREFIX
            if line.startswith(prefix):
                row = _json(line[len(prefix):])
                _need(type(row) is dict and row.get('sessionId') == self.sid and len(self.audits) < 8, 'SDK_AUDIT')
                self.audits.append(row)
            return
        msg = _json(line)
        _need(type(msg) is dict and msg.get('jsonrpc') == '2.0', 'SDK_PROTOCOL')
        if 'id' in msg:
            _need(self.pending and type(msg['id']) is int and msg['id'] == self.seq and
                  'result' in msg and 'error' not in msg, 'SDK_RPC')
            self.pending = False
            self.answer = msg['result']
        elif msg.get('method') == 'session.event':
            params = msg['params']; event = params['event']
            _need(params['sessionId'] == self.sid and type(event) is dict, 'SDK_SESSION')
            kind = event['type']
            if kind.startswith(('tool/', 'tool-call/')):
                _need(kind in ('tool/call','tool/result'), 'SDK_TOOL')
            if kind in _EVENTS:
                _need(len(self.events) < 32, 'SDK_EVENTS')
                self.events.append(event)

    def _pump(self, outgoing=b''):
        remaining = self.end-time.monotonic()
        _need(remaining > 0, 'SDK_TIMEOUT')
        read, write, _ = select.select(list(self.buffers), [self.stdin] if outgoing else [], [], remaining)
        _need(read or write, 'SDK_TIMEOUT')
        for fd in read:
            chunk = os.read(fd, 32768)
            if not chunk:
                pending = self.buffers[fd]
                _need(not pending or (fd == self.stderr and not pending.startswith(self.AUDIT_PREFIX)), 'SDK_FRAME')
                del self.buffers[fd]
                continue
            self.total += len(chunk)
            buf = self.buffers[fd]
            buf.extend(chunk)
            _need(self.total <= 8*_LIMIT and len(buf) <= _LIMIT, 'SDK_SIZE')
            lines = buf.split(b'\n')
            buf[:] = lines.pop()
            for line in lines:
                self._line(fd, line)
        if write:
            outgoing = outgoing[os.write(self.stdin, outgoing):]
        return outgoing

    def rpc(self, method, params):
        self.seq += 1
        self.answer, self.pending = None, True
        data = memoryview(_encode(dict(jsonrpc='2.0', id=self.seq, method=method, params=params)) + b'\n')
        while data or self.pending:
            _need(self.stdout in self.buffers, 'SDK_EOF')
            data = self._pump(data)
        return self.answer

    def drain(self):
        while self.buffers:
            self._pump()


def _runtime(active, home):
    _need({name for _, name in socket.if_nameindex()} == {'lo'}, 'LOOPBACK_SANDBOX_REQUIRED')
    for path in (active, home):
        _need(path.is_absolute() and path == path.resolve(strict=True) and path.is_dir(), 'RUNTIME_PATH')
    _need(home != active and active not in home.parents and home not in active.parents and
          home.stat().st_uid == os.geteuid() and not any(home.iterdir()), 'FRESH_HOME_REQUIRED')
    for root in (_DEPLOYMENT, _DATA):
        _need(root.is_dir() and root == root.resolve(strict=True) and os.statvfs(root).f_flag & os.ST_RDONLY,
              'READ_ONLY_MOUNTS_REQUIRED')
    # Run the fixed, installed old module read-only for its pinned layout and stock plugin-off set.
    legacy = runpy.run_path(str(_OLD_ENGINE))
    exe, native, system = (active/legacy[key] for key in ('EXE', 'NATIVE', 'SYSTEM'))
    addon = Path(__file__).resolve().parent
    plugin = addon/'dsh.mjs'
    for path in (exe, native, system, plugin, addon/'core.mjs', addon/'aggregate.mjs'):
        _need(path == path.resolve(strict=True) and path.is_file(), 'RUNTIME_TREE')
    home.chmod(0o700)
    link = home/'.cache'/legacy['SYSTEM']
    link.parent.mkdir(parents=True, mode=0o700)
    link.symlink_to(system)
    dsh, tmp = home/'dsh', home/'tmp'
    for directory in (dsh, tmp):
        directory.mkdir(mode=0o700)
    env = {'HOME':str(home),'DSH_HOME':str(dsh),'TMPDIR':str(tmp),'PATH':'/usr/bin:/bin',
           'DSH_TELEMETRY_DISABLED':'1','NARB_NATIVE_CACHE_DIR':str(active/'immutable-native')}
    launch = ['/usr/bin/setpriv','--no-new-privs','--','/usr/bin/prlimit','--core=0','--cpu=45','--fsize=16777216',
              '--nofile=128','--nproc=128','--',str(exe)]
    opts = dict(env=env, cwd=home, stderr=subprocess.DEVNULL, close_fds=True, start_new_session=True, umask=0o077)
    version = subprocess.run(launch+['--version'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=10, **opts)
    _need(version.returncode == 0 and version.stdout.strip() == _VERSION, 'CLI_VERSION')
    return launch, opts, exe, plugin, legacy['OFF']


def _session_id(org, employee, room):
    return 'de-' + hashlib.sha256(_encode([org, employee, room])).hexdigest()[:24]


def _run(active, home, port, persona, org, employee, room, text, history):
    launch, opts, exe, plugin, disabled = _runtime(active, home)
    sid = _session_id(org, employee, room)
    deadline = time.monotonic()+55
    x = _Exchange(home, persona, text, history)
    with _guard(port, x, deadline) as url:
        provider = {'displayName':'Local weekly sales','api':'openai-completions','baseURL':url,
                    'headers':{'Authorization':'None'},'models':[{'id':_MODEL,'input':['text'],
                    'contextWindow':65536,'maxTokens':_TOKENS}]}
        patches = [{'id':name,'disabled':True} for name in disabled] + [
            {'id':'system-prompt','config':{'includeHarnessIdentity':False,'includeRuntimeContext':False,
                                           'personaPrefix':x.sdk_persona}},
            {'insert':[{'id':'de-pi','name':'@deepseek-ai/dsh-llm-pi-ai','config':{'providers':{_PROVIDER:provider}}},
                       {'id':'de-sales','name':str(plugin)}]}]
        profile = home/'sdk-profile.json'
        fd = os.open(profile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as sink:
            sink.write(_encode(patches))
        opts['stderr'] = subprocess.PIPE
        proc = subprocess.Popen(launch+['--profile','sdk-minimal','--patch',str(profile)],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0, **opts)
        try:
            wire = _Wire(proc, deadline, sid)
            init = wire.rpc('initialize', dict(cwd=str(home), provider=_PROVIDER, model=_MODEL, maxTokens=_TOKENS))
            info = init['serverInfo']
            _need(info['name'] == 'deepseek-harness-sdk-runtime' and info['version'] and
                  os.path.samefile(f'/proc/{proc.pid}/exe', exe), 'SDK_RUNTIME')
            queued = wire.rpc('session/prompt', {'sessionId':sid,'contentBlocks':[{'type':'text','text':text}]})
            mid = queued['messageId']
            _need(_ident(mid), 'SDK_ENQUEUE')
            wire.rpc('session/wait', {'sessionId':sid})
            _need(wire.rpc('shutdown', {}) == {}, 'SDK_SHUTDOWN')
            proc.stdin.close()
            wire.drain()
            rc = proc.wait(timeout=5)
        finally:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait(timeout=3)
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                pipe.close()
    if x.error:
        raise EngineError(x.error)
    reply, proof = _proof(x, sid, mid, wire.events, wire.audits, rc)
    proof.update(runtime_name=info['name'], cli_version=_VERSION.decode(), finish='completed')
    return reply, proof


def answer(active: Path, home: Path, model_base: str, persona: str, org: str, employee: str,
           room: str, text: str, history: list) -> tuple[str, dict]:
    """Fresh home and private Linux loopback namespace required. The trusted caller
    authenticates this chat and supplies only its confirmed consecutive prior turns.
    No SID lookup or persistent history. Failures raise a fixed EngineError code.
    """
    match = re.fullmatch(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})/v1', model_base) if type(model_base) is str else None
    _need(match and int(match[1]) <= 65535, 'MODEL_BASE')
    for value, size in ((persona,8192),(org,256),(employee,256),(room,1024),(text,8192)):
        _need(_string(value,size), 'TURN_INPUT')
    confirmed = _history(history)
    try:
        return _run(active, home, int(match[1]), persona, org, employee, room, text, confirmed)
    except EngineError:
        raise
    except (OSError, ValueError, KeyError, AttributeError, TypeError, RecursionError, subprocess.SubprocessError):
        raise EngineError('SDK_FAILURE') from None
