"""One approved Windows demo gateway. See live_provider_contract.md.

The caller owns IM authorization, routing and native tool execution. This
adapter permits only fixed synthetic turns and never executes the tool.
"""
import http.client
import json
from pathlib import Path
import queue
import re
import secrets
import socket
import sqlite3
import ssl
import threading
import time
from urllib.parse import urlsplit

HELLO_TEXT = '你好，销售同事，这是一条合成测试。请用一句话介绍你能做什么。'
TOTAL_TEXT = '请根据演示数据汇总本周销售，按退款日扣除。'
REGION_TEXT = '请根据演示数据按区域汇总本周销售，按退款日扣除。'

_HOST, _PIN, _ALIAS = 'api.weytoken.com', 'gpt-6.2-sol', 'deployment-chat'
_URL, _MODEL, _KEY = ('WEY_DE_TEST_LLM_MODEL_URL', 'WEY_DE_TEST_LLM_MODEL', 'WEY_DE_TEST_LLM_MODEL_API_KEY')
_SETTING = re.compile(r'\s*(?:export\s+)?(' + '|'.join((_URL, _MODEL, _KEY)) + r')\b(.*)')
_VALUE = re.compile(r'''\s*=\s*(?:"([^"\r\n]*)"|'([^'\r\n]*)'|([^\s#'\"]+))(?:\s+#.*|\s*)''')
_BEARER = re.compile(r'[A-Za-z0-9._~+/-]+={0,2}')
_PATHS = {'': '/v1/chat/completions', '/v1': '/v1/chat/completions',
          '/v1/models': '/v1/chat/completions', '/v1/chat/completions': '/v1/chat/completions',
          '/models': '/chat/completions', '/chat/completions': '/chat/completions'}
_INPUT_KEYS = {'model', 'messages', 'stream', 'store', 'stream_options', 'max_tokens', 'max_completion_tokens', 'tools'}
_STEPS = {HELLO_TEXT: (1, None), TOTAL_TEXT: (2, 'total'), REGION_TEXT: (4, 'region')}
_TOOL_NAME, _DATASET, _WIRE_CALL_ID = 'read_weekly_sales', 'weekly-sales', 'call_weekly_sales'
_TOOL_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}')
_KNOWN = {'total': {'sales': 230, 'refunds': 30, 'net': 200},
          'region': {'华东': {'sales': 150, 'refunds': 20, 'net': 130},
                     '华南': {'sales': 80, 'refunds': 10, 'net': 70}}}
_SYSTEM = ('你是销售数字员工。本次只处理公开合成演示，使用中文。'
           '不得推断权限、数据集、接收人或索取凭据。销售结果仅使用只读工具给出的演示汇总，按退款日扣除。')
_BUDGET, _MAX_TOKENS, _MAX_RESPONSE = 4, 1024, 256 * 1024
_SOCKET_TIMEOUT, _TOTAL_TIMEOUT = 20.0, 60.0


class ProviderError(RuntimeError):
    """Fixed diagnostic code only; no provider body, credentials or transport details."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _need(ok, code):
    if not ok:
        raise ProviderError(code)


def _fields(obj, exact):
    return type(obj) is dict and set(obj) == exact


def _json(value, code):
    def unique(pairs):
        obj = dict(pairs)
        if len(pairs) != len(obj):
            raise ValueError
        return obj

    def invalid(_):
        raise ValueError

    try:
        return json.loads(value, object_pairs_hook=unique, parse_constant=invalid)
    except (ValueError, RecursionError):
        pass
    raise ProviderError(code)


def _encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _bounded_text(value, limit):
    if type(value) is not str or not value or len(value) > limit or '\0' in value:
        return False
    try:
        return len(value.encode('utf-8')) <= limit
    except UnicodeError:
        return False


def _local_text(value, limit):
    if type(value) is list:
        _need(len(value) == 1 and _fields(value[0], {'type', 'text'}) and value[0]['type'] == 'text', 'MODEL_INPUT')
        value = value[0]['text']
    _need(_bounded_text(value, limit), 'MODEL_INPUT')
    return value


def _config(root):
    """Parse only the dedicated file; never source shell, interpolate, or read env."""
    code = 'MODEL_CONFIG'
    path = root / '.env.test.local'
    try:
        _need(path.resolve(strict=True) == path and path.is_file(), code)
        with path.open('rb') as source:
            raw = source.read(16385)
        _need(0 < len(raw) <= 16384, code)
        settings = {}
        for line in raw.decode('utf-8-sig').splitlines():
            field = _SETTING.fullmatch(line)
            if field:
                name, assignment = field.groups()
                match = _VALUE.fullmatch(assignment)
                _need(name not in settings and match is not None, code)
                settings[name] = next(v for v in match.groups() if v is not None)
        _need(set(settings) == {_URL, _MODEL, _KEY} and settings[_MODEL] == _PIN, code)
        url, key = settings[_URL], settings[_KEY]
        _need(0 < len(key) <= 1024 and _BEARER.fullmatch(key), code)
        _need(0 < len(url) <= 1024 and all(33 <= ord(c) <= 126 for c in url)
              and not any(c in url for c in '?#\\'), code)
        loc = urlsplit(url)
        _need(loc.scheme == 'https' and loc.netloc.lower() in (_HOST, _HOST + ':443'), code)
        # The existing gateway supports root, API base, /models and full completion URL.
        endpoint = loc.path.removesuffix('/')
        _need(endpoint in _PATHS, code)
        return _PATHS[endpoint], key
    except (OSError, ValueError, RuntimeError):
        pass
    raise ProviderError(code)


def weekly_tool():
    """Return the local OpenAI-format native weekly-sales schema, not a grant."""
    return {'type': 'function', 'function': {'name': _TOOL_NAME,
            'description': '读取已获授权的本周销售汇总（元）；退款按退款日统计。支持总计或按区域汇总。',
            'parameters': {'type': 'object', 'properties': {
                'dataset': {'type': 'string', 'description': '数据集标识；周销售使用 weekly-sales。'},
                'view': {'type': 'string', 'enum': ['total', 'region']}},
                'required': ['dataset', 'view'], 'additionalProperties': False}}}


def _wire_tool(view):
    tool = weekly_tool()
    fields = tool['function']['parameters']['properties']
    fields['dataset'] = {'type': 'string', 'enum': [_DATASET]}
    fields['view']['enum'] = [view]
    return tool


def _call(call_id, view):
    return {'id': call_id, 'type': 'function', 'function': {'name': _TOOL_NAME,
            'arguments': _encode({'dataset': _DATASET, 'view': view})}}


def _call_shape(value, view, code):
    _need(_fields(value, {'id', 'type', 'function'}) and value['type'] == 'function' and
          type(value['id']) is str and _TOOL_ID.fullmatch(value['id']), code)
    fn = value['function']
    _need(_fields(fn, {'name', 'arguments'}) and fn['name'] == _TOOL_NAME and
          _bounded_text(fn['arguments'], 512), code)
    _need(_json(fn['arguments'], code) == {'dataset': _DATASET, 'view': view}, code)
    return value['id']


def _single_call(calls, view, code):
    _need(type(calls) is list and len(calls) == 1, code)
    return _call_shape(calls[0], view, code)


def _result_matches(actual, known):
    if type(known) is int:
        return type(actual) is int and actual == known
    return _fields(actual, set(known)) and all(_result_matches(actual[k], v) for k, v in known.items())


def _project(body):
    code = 'MODEL_INPUT'
    _need(type(body) is dict and set(body) <= _INPUT_KEYS and body.get('model') == _ALIAS and
          type(body.get('stream', False)) is bool and body.get('store', False) is False and
          all(type(body[k]) is int and 0 < body[k] <= _MAX_TOKENS
              for k in ('max_tokens', 'max_completion_tokens') if k in body) and
          not {'max_tokens', 'max_completion_tokens'} <= set(body), code)
    if 'stream_options' in body:
        flags = body['stream_options']
        _need(_fields(flags, {'include_usage'}) and flags['include_usage'] is True, code)
    tools = body.get('tools', [])
    _need(type(tools) is list and (not tools or (len(tools) == 1 and tools == [weekly_tool()])), code)
    messages = body.get('messages')
    _need(type(messages) is list and 1 <= len(messages) <= 4, code)
    head = messages[0]
    if _fields(head, {'role', 'content'}) and head['role'] in ('system', 'developer'):
        _local_text(head['content'], 16384)  # Validate shape, never forward local persona.
        messages = messages[1:]
    _need(len(messages) in (1, 3) and _fields(messages[0], {'role', 'content'}) and messages[0]['role'] == 'user', code)
    text = _local_text(messages[0]['content'], 512)
    _need(text in _STEPS, code)
    step, view = _STEPS[text]
    wire = {'model': _PIN, 'stream': False, 'store': False, 'max_tokens': _MAX_TOKENS,
            'messages': [{'role': 'system', 'content': _SYSTEM}, {'role': 'user', 'content': text}]}
    local_id = None
    if len(messages) == 3:
        assistant, tool = messages[1:]
        _need(view is not None and _fields(assistant, {'role', 'content', 'tool_calls'}) and
              assistant['role'] == 'assistant' and assistant['content'] is None, code)
        local_id = _single_call(assistant['tool_calls'], view, code)
        _need(_fields(tool, {'role', 'content', 'tool_call_id'}) and tool['role'] == 'tool' and
              tool['tool_call_id'] == local_id, code)
        result = _json(_local_text(tool['content'], 2048), code)
        _need(_result_matches(result, _KNOWN[view]), code)
        wire['messages'].extend([
            {'role': 'assistant', 'content': None, 'tool_calls': [_call(_WIRE_CALL_ID, view)]},
            {'role': 'tool', 'tool_call_id': _WIRE_CALL_ID, 'content': _encode(_KNOWN[view])}])
        wire['messages'][0]['content'] += '根据给出的汇总作答，不再调用工具。'
        step += 1
    elif view is not None:
        wire['tools'] = [_wire_tool(view)]
        wire['messages'][0]['content'] += '先调用一次提供的只读工具，取得演示汇总后再回答。'
    return step, view, local_id, _encode(wire).encode('utf-8')


def _reserve(ledger, step):
    """Take one irreversible slot; no data besides fixed step ordinals is written."""
    code = 'MODEL_LEDGER'
    db = None
    try:
        _need(ledger.parent.is_dir() and not ledger.is_symlink() and
              (not ledger.exists() or ledger.resolve(strict=True) == ledger and ledger.is_file()), code)
        db = sqlite3.connect(ledger, timeout=5.0, isolation_level=None)
        db.execute('PRAGMA synchronous=FULL')
        _need(db.execute('PRAGMA journal_mode').fetchone()[0] in ('delete', 'wal', 'truncate', 'persist'), code)
        db.execute('BEGIN IMMEDIATE')
        version, = db.execute('PRAGMA user_version').fetchone()
        objects = db.execute("SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
        if version == 0 and not objects:
            db.execute('CREATE TABLE usage(step INTEGER PRIMARY KEY CHECK(step BETWEEN 1 AND 5))')
            db.execute('PRAGMA user_version=1')
        else:
            _need(version == 1 and objects == [('table', 'usage')], code)
        rows = db.execute('SELECT step FROM usage').fetchmany(6)
        taken = {row[0] for row in rows}
        _need(len(rows) == len(taken) <= _BUDGET and taken <= {1, 2, 3, 4, 5} and
              (3 not in taken or 2 in taken) and (5 not in taken or 4 in taken), code)
        _need(step not in taken, 'MODEL_REPLAY')
        _need(len(taken) < _BUDGET, 'MODEL_BUDGET')
        _need(step not in (3, 5) or step - 1 in taken, code)
        db.execute('INSERT INTO usage(step) VALUES (?)', (step,))
        db.execute('COMMIT')  # Always committed before starting the network worker.
    except (OSError, sqlite3.Error):
        code = 'MODEL_LEDGER'
    else:
        return
    finally:
        if db is not None:
            db.close()  # Rolls back on rejection; a committed slot is never released.
    raise ProviderError(code)


class _Cancellation:
    """Cancel pending IO even if the peer keeps the read timeout from firing."""

    def __init__(self):
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self._socket = None

    def is_set(self):
        return self._stopped.is_set()

    def bind(self, sock):
        with self._lock:
            _need(not self.is_set(), 'MODEL_TIMEOUT')
            self._socket = sock

    def cancel(self):
        with self._lock:
            self._stopped.set()
            sock = self._socket
        if sock is not None:
            try:
                # HTTPResponse may own the still-open descriptor; bypass TLS close-notify.
                socket.socket.shutdown(sock, socket.SHUT_RDWR)
            except OSError:
                pass


def _post(path, key, wire, deadline, cancelled):
    """Exactly one direct verified HTTPS POST, no proxies, redirects or retries."""
    def remaining():
        left = deadline - time.monotonic()
        _need(not cancelled.is_set() and left > 0, 'MODEL_TIMEOUT')
        return min(left, _SOCKET_TIMEOUT)

    # Unlike create_default_context(), this does not opt into SSLKEYLOGFILE.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs(ssl.Purpose.SERVER_AUTH)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    conn = http.client.HTTPSConnection(_HOST, 443, timeout=remaining(), context=context)
    conn.set_debuglevel(0)
    reply = None
    try:
        conn.connect()
        # DNS/TLS can finish after the outer wall-clock deadline. Do not send then.
        cancelled.bind(conn.sock)
        conn.sock.settimeout(remaining())
        conn.request('POST', path, body=wire, headers={'Authorization': 'Bearer ' + key,
                     'Content-Type': 'application/json', 'Accept': 'application/json'})
        conn.sock.settimeout(remaining())
        reply = conn.getresponse()
        if reply.status != 200:
            # Preserve the legacy reason. Career may classify the status only;
            # never read the error body or inspect/follow Location.
            error = ProviderError('MODEL_HTTP')
            error.http_status = reply.status
            raise error
        _need(reply.getheader('Content-Type', '').partition(';')[0].strip().lower() == 'application/json' and
              reply.getheader('Content-Encoding', 'identity').lower() == 'identity', 'MODEL_RESPONSE')
        declared = reply.getheader('Content-Length')
        if declared is not None:
            _need(declared.isascii() and declared.isdecimal() and len(declared) <= 8 and
                  0 < int(declared) <= _MAX_RESPONSE, 'MODEL_RESPONSE')
        remaining()
        raw = reply.read(_MAX_RESPONSE + 1)
        _need(0 < len(raw) <= _MAX_RESPONSE and (declared is None or len(raw) == int(declared)), 'MODEL_RESPONSE')
        return raw
    finally:
        if reply is not None:
            reply.close()
        conn.close()


def _response(raw, key, tool_view):
    code = 'MODEL_RESPONSE'
    _need(type(raw) is bytes and 0 < len(raw) <= _MAX_RESPONSE, code)
    obj = _json(raw, code)
    _need(type(obj) is dict and 'error' not in obj and obj.get('model', _PIN) == _PIN, code)
    choices = obj.get('choices')
    _need(type(choices) is list and len(choices) == 1 and type(choices[0]) is dict, code)
    choice = choices[0]
    index = choice.get('index', 0)
    msg = choice.get('message')
    _need(type(index) is int and index == 0 and type(msg) is dict and
          msg.get('role') == 'assistant' and msg.get('refusal') in (None, '') and
          msg.get('function_call') is None, code)
    finish = choice.get('finish_reason')
    content = msg.get('content')
    if tool_view is None:
        _need(finish == 'stop' and msg.get('tool_calls') in (None, []) and _bounded_text(content, 8192) and
              content.strip() and key not in content and all(c in '\t\r\n' or ord(c) >= 32 for c in content), code)
        message = {'role': 'assistant', 'content': content}
    else:
        _need(finish == 'tool_calls' and content in (None, ''), code)
        _single_call(msg.get('tool_calls'), tool_view, code)
        # Never return a gateway/request identifier to the native DSH side.
        message = {'role': 'assistant', 'content': None, 'tool_calls': [_call('call_' + secrets.token_hex(16), tool_view)]}
    return {'choices': [{'message': message, 'finish_reason': finish}]}


def _once(path, key, wire, tool_view):
    """A wall-clock deadline also bounds stalled DNS and slow-drip HTTP reads."""
    deadline = time.monotonic() + _TOTAL_TIMEOUT
    cancelled = _Cancellation()
    handoff = queue.Queue(maxsize=1)

    def run():
        try:
            outcome = None, _response(_post(path, key, wire, deadline, cancelled), key, tool_view)
        except ProviderError as error:
            outcome = error.code, None
        except TimeoutError:
            outcome = 'MODEL_TIMEOUT', None
        except Exception:
            outcome = 'MODEL_TRANSPORT', None
        handoff.put_nowait(outcome)

    try:
        threading.Thread(target=run, daemon=True).start()
        code, result = handoff.get(timeout=max(0.0, deadline - time.monotonic()))
    except queue.Empty:
        cancelled.cancel()
        code, result = 'MODEL_TIMEOUT', None
    except RuntimeError:
        code, result = 'MODEL_TRANSPORT', None
    if code is not None:
        raise ProviderError(code)
    return result


class Provider:
    """Construct with the project root and one operator-owned persistent ledger path."""

    def __init__(self, root: Path, ledger: Path):
        try:
            self._root = root.resolve(strict=True)
            self._ledger = ledger.parent.resolve(strict=True) / ledger.name
            _need(self._root.is_dir() and self._ledger != self._root / '.env.test.local', 'MODEL_LEDGER')
        except (AttributeError, OSError, ValueError):
            pass
        else:
            self._pending = {}
            self._lock = threading.Lock()
            return
        raise ProviderError('MODEL_LEDGER')

    @staticmethod
    def approve_text(text):
        return type(text) is str and text in _STEPS

    def complete(self, body) -> dict:
        try:
            return self._complete(body)
        except ProviderError as error:
            code = error.code
        # Do not expose transport/config frames (including their locals) to callers.
        raise ProviderError(code)

    def _complete(self, body):
        step, view, local_id, wire = _project(body)
        with self._lock:
            if local_id is not None:
                _need(self._pending.get(local_id) == view, 'MODEL_INPUT')
            path, key = _config(self._root)
            _reserve(self._ledger, step)
            if local_id is not None:
                del self._pending[local_id]
        result = _once(path, key, wire, view if local_id is None else None)
        if view is not None and local_id is None:
            issued = result['choices'][0]['message']['tool_calls'][0]['id']
            with self._lock:
                self._pending[issued] = view
        return result
