"""Career-profile installed DM employee (adds authenticated per-turn origin): native Cumora input → installed DSH → private model relay.

The relay owns model selection and outbound authorization/budget. No shop data
is opened here; the pinned weekly tool alone reads the authorized aggregates.
This entrypoint never starts the legacy scripted provider or desk.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import socket
import sys
import tempfile

ORG, EMPLOYEE, OWNER = 'A', 'A-sales', 'A-backup'
MODE = 'live-model'
MODEL = 'gpt-6.2-sol'  # approval label; DSH speaks the deployment-chat alias
LAYER = Path('/de-live')
LEGACY = Path('/opt/weyai-de/demo/employee.py')
DIGEST = re.compile(r'[0-9a-f]{64}')
IDENT = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}')
CALL_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}')
MODEL_BASE = re.compile(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})/v1')
IM_BASE = re.compile(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})')
PERSONA = ('你是销售同事。按这条私聊原问用简洁的中文正常对话；无需数据就直接回答。'
           '需要本周销售数据时，只能使用已授权的只读 read_weekly_sales 工具；'
           '只能依据工具返回的演示汇总作答，说明退款按退款日扣除，不编造金额。'
           '不执行写入、发送、转述其他会话或索要凭据。')
UNAVAILABLE = '这次没能完成，具体原因未确认。'
DENIED = '这次未获授权读取周销售汇总，没有返回数据。未自动重试。'
_COMMUNICATION = '这次未能完成模型通信，具体原因未确认。'
_TIMEOUT = '这次处理超时，未能取得可验证的回复。'
_SDK_UNAVAILABLE = '本地助手未能完成这次处理，具体原因未确认。'
_INVALID_REPLY = '这次回复未通过本地校验，没有返回结果。'
# These are observations made by the pinned engine, not upstream causes.
_ENGINE_HINTS = (dict.fromkeys(('MODEL_HTTP', 'MODEL_PROTOCOL', 'MODEL_STREAM', 'MODEL_INCOMPLETE'), _COMMUNICATION)
                 | dict.fromkeys(('SDK_TIMEOUT', 'MODEL_TIMEOUT'), _TIMEOUT)
                 | dict.fromkeys(('SDK_FAILURE', 'SDK_RUNTIME', 'CLI_VERSION', 'SDK_EXIT', 'SDK_EOF', 'SDK_RPC'),
                                 _SDK_UNAVAILABLE)
                 | dict.fromkeys(('MODEL_OUTPUT', 'MODEL_DELTA', 'MODEL_CALL', 'MODEL_CALL_COUNT', 'MODEL_ARGS',
                                  'SDK_ANSWER', 'SDK_AUDIT', 'SDK_TURN'), _INVALID_REPLY))


class Gate(RuntimeError):
    pass


def need(condition, reason):
    if not condition:
        raise Gate(reason)


def matches(pattern, value):
    return type(value) is str and bool(pattern.fullmatch(value))


def port_of(pattern, url):
    match = pattern.fullmatch(url) if type(url) is str else None
    need(match and int(match[1]) <= 65535, 'LOOPBACK_ENDPOINT')
    return int(match[1])


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def emit(event, **fields):
    print(json.dumps(dict(event=event, **fields), ensure_ascii=True), flush=True)


def safe_text(text):
    try:
        return (type(text) is str and bool(text.strip()) and len(text.encode()) <= 4096 and
                all(ord(c) >= 32 and ord(c) != 127 or c in '\t\n\r' for c in text))
    except UnicodeError:
        return False


def postable(text):
    return (safe_text(text) and text == text.strip() and not text.startswith('\ufeff') and not text.endswith('\ufeff')
            and text != '--as' and not text.startswith('--as=')
            and not re.search(r'</?(?:tool_call|function_call)>', text, re.I))


@dataclass(frozen=True)
class Outcome:
    reply: str
    kind: str
    model_requests: int  # only SDK-proven completions; 0 does not mean zero relay attempts
    tool: dict | None = None


class DshTurn:
    def __init__(self, engine, active, tmp, url, room, session):
        self.engine, self.active, self.tmp = engine, active, tmp
        self.url, self.room, self.session = url, room, session

    def __call__(self, text, mid):
        try:
            with tempfile.TemporaryDirectory(prefix='de-live-', dir=self.tmp) as home:
                reply, proof = self.engine.answer(self.active, Path(home), self.url, PERSONA + "\nCAREER_ORIGIN " + self.room + " " + mid,
                                                  ORG, EMPLOYEE, self.room, text, [])
        except self.engine.EngineError as exc:
            # The pinned guard flattens relay refusals into HTTP/stream failures.
            # Match only exact local engine codes; never parse or display errors.
            code = exc.args[0] if len(exc.args) == 1 and type(exc.args[0]) is str else None
            return self._unavailable(mid, _ENGINE_HINTS.get(code, UNAVAILABLE))
        except (Gate, OSError, ValueError, KeyError, TypeError):
            return self._unavailable(mid, UNAVAILABLE)
        try:
            return self.verified_outcome(reply, proof)
        except (Gate, OSError, ValueError, KeyError, TypeError):
            return self._unavailable(mid, _INVALID_REPLY)

    def _unavailable(self, mid, hint):
        # The already-verified room and quoted message ID match the relay's
        # free_origins digest. Neither native identifier is shown or logged.
        ref = sha((self.room + ':' + mid).encode('ascii'))
        return Outcome(hint + '未自动重试。诊断编号：' + ref, 'unavailable', 0)

    def verified_outcome(self, reply, proof):
        need(proof['session'] == self.session and proof['sdk_exit'] == 0 and proof['finish'] == 'completed', 'DSH_PROOF')
        calls, requests = proof['calls'], proof['model_requests']
        need(type(calls) is list and len(calls) <= 1 and type(requests) is int and requests == 1 + len(calls), 'DSH_PROOF')
        if not calls:
            need(postable(reply), 'MODEL_TEXT')
            return Outcome(reply, 'answered', requests)
        call, = calls
        need(matches(CALL_ID, call['id']) and call['view'] in ('total', 'region'), 'DSH_PROOF')
        if call['is_error'] is True:
            need(call['result'] == 'ACCESS_DENIED' and call['data_reads'] == {}, 'DSH_PROOF')
            return Outcome(DENIED, 'access_denied', requests)
        need(call['is_error'] is False and call['data_reads'] == {'sales.csv': 1, 'refunds.csv': 1}
             and type(call['result']) is dict and postable(reply), 'DSH_PROOF')
        # Do not render a scripted answer from the tool result: DSH's verified
        # model message is the reply. Only a bounded proof projection leaves stdio.
        tool = dict(call_id=call['id'], view=call['view'], result_sha256=sha(canonical(call['result'])),
                    reply_sha256=sha(reply.encode()))
        return Outcome(reply, 'answered', requests, tool)


class Desk:
    def __init__(self, io, room, answer, report=emit):
        need(matches(IDENT, room), 'ROOM_SCOPE')
        self.io, self.room, self.answer, self.report = io, room, answer, report
        self.seen = set()

    def receive(self, room, mid):
        if room != self.room or not matches(IDENT, mid) or mid in self.seen:
            return
        if not self.io.authorized(room, OWNER):
            return
        msg = self.io.verified(room, mid)
        if not msg or msg.author != OWNER or not safe_text(msg.text):
            return
        self.seen.add(mid)  # consume before inference or a possible ambiguous send
        outcome = self.answer(msg.text, mid)
        if not self.io.authorized(room, OWNER) or self.io.verified(room, mid) != msg:
            return
        self.io.post(room, outcome.reply, mid)  # native write + exact readback; never auto-retry
        if outcome.tool:
            self.report('tool', **outcome.tool)
        self.report('turn', outcome=outcome.kind, model_requests=outcome.model_requests)


def installed(path, limit):
    st = path.stat()
    need(path == path.resolve(strict=True) and path.is_file() and st.st_uid == 0 and not st.st_mode & 0o022 and
         os.statvfs(path).f_flag & os.ST_RDONLY and 0 < st.st_size <= limit, 'LIVE_READ_ONLY_INSTALL')
    return path.read_bytes()


def native_class(offline):
    class Native(offline['Native']):
        def post(self, room, text, quote):
            need(self.rooms.get(room) == OWNER and postable(text) and matches(IDENT, quote), 'OUTBOUND_SCOPE')
            # Literal body argv: no option interpretation or unescapeChat conversion.
            effect, = self.cli('reply', room, '--quote', quote, '--', text)['sideEffects']
            fields = ('event', 'command', 'medium', 'companyId', 'conversationId', 'authorId', 'quotedMessageId')
            mid = effect.get('messageId')
            need([effect.get(k) for k in fields] == ['message.posted', 'reply', 'chat', ORG, room, EMPLOYEE, quote]
                 and matches(IDENT, mid) and mid != quote and
                 self.verified(room, mid) == offline['Message'](mid, EMPLOYEE, text, quote), 'POST_READBACK')
            return mid
    return Native


def main():
    need(os.geteuid() == 61124 and {n for _, n in socket.if_nameindex()} == {'lo'} and not Path('/mnt').exists(),
         'WORKER_SCOPE')
    os.umask(0o077)
    line = sys.stdin.buffer.readline(8193)
    need(0 < len(line) <= 8192 and line.endswith(b'\n') and not sys.stdin.buffer.read(1), 'BOOT_FRAME')
    sys.stdin.close()
    boot = json.loads(line)
    need(type(boot) is dict and set(boot) == {'release', 'live_release', 'entry_sha256', 'legacy_sha256', 'computer',
                                            'device_token', 'im_base', 'model_base', 'requester_room'} and
         all(matches(DIGEST, boot[k]) for k in ('release', 'live_release', 'entry_sha256', 'legacy_sha256')) and
         boot['release'] != boot['live_release'] and matches(IDENT, boot['computer']) and
         matches(IDENT, boot['requester_room']) and type(boot['device_token']) is str and
         0 < len(boot['device_token']) <= 2048, 'BOOT_FRAME')
    need(port_of(IM_BASE, boot['im_base']) != port_of(MODEL_BASE, boot['model_base']), 'ENDPOINT_COLLISION')
    need(Path(__file__) == LAYER/'live_employee.py' and sha(installed(Path(__file__), 262144)) == boot['entry_sha256'] and
         sha(installed(LAYER/'manifest.json', 16384)) == boot['live_release'], 'LIVE_RELEASE_PIN')
    need(sha(installed(LEGACY, 262144)) == boot['legacy_sha256'], 'LEGACY_PIN')
    offline = runpy.run_path(str(LEGACY))
    review, session, engine, transport = offline['deployment'](boot)
    need(review['owner'] == OWNER and review['requester_room'] == boot['requester_room'], 'OWNER_SCOPE')
    # These are this child's private module globals, not changes to the old
    # installation or approval. Reuse its scope checks, polling and wake parser.
    namespace = offline['listen'].__globals__
    namespace.update(MODE=MODE, safe_text=safe_text)
    io = native_class(offline)(boot, review, transport)
    room = review['room']
    io.rooms = {room: OWNER}
    turn = DshTurn(engine, offline['IMAGE']/'active', Path('/tmp'), boot['model_base'], room, session)
    del boot['device_token']
    offline['listen'](io, Desk(io, room, turn), boot['computer'])


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        code = str(exc) if type(exc).__name__ == 'Gate' and re.fullmatch(r'[A-Z][A-Z0-9_]{0,70}', str(exc)) else 'LIVE_EMPLOYEE_FAILURE'
        emit('stopped', code=code)
        sys.exit(2)