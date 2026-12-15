"""G-01 fixture only: bridge one scoped request to the installed weekly DSH engine."""
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys
from tempfile import TemporaryDirectory

APP = Path('/app')
ACTIVE = Path('/opt/weyai-de/running/active')
STATE = Path('/state')
CFG = Path('/cfg')
POLICY = Path('/turn-config')
FILES = ('sales.csv', 'refunds.csv')
IDENT = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}')
GREETING = re.compile(r'(?:你好|您好|哈喽|嗨|早上好|上午好|下午好|晚上好|hello|hi|hey)[！!。.、，,\s]*', re.I)


def _need(test, code):
    if not test:
        raise ValueError(code)


def _encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True,
                      allow_nan=False).encode('utf-8')


def _digest(value):
    return sha256(_encode(value)).hexdigest()


def _decode(raw, bound):
    def unique(pairs):
        obj = dict(pairs)
        _need(len(obj) == len(pairs), 'TURN_JSON')
        return obj

    def invalid(_):
        raise ValueError('TURN_JSON')

    _need(0 < len(raw) <= bound, 'TURN_JSON')
    return json.loads(raw.decode('utf-8'), object_pairs_hook=unique, parse_constant=invalid)


def _protected_json(path):
    attrs = path.lstat()
    _need(stat.S_ISREG(attrs.st_mode) and attrs.st_uid == 0 and attrs.st_mode & 0o222 == 0 and
          os.statvfs(path).f_flag & os.ST_RDONLY, 'TURN_CONFIG')
    with path.open('rb') as stream:
        return _decode(stream.read(8193), 8192)


def _scope():
    _need(sys.platform == 'linux' and os.geteuid() != 0, 'TURN_NONROOT')
    attrs = STATE.lstat()
    _need(stat.S_ISDIR(attrs.st_mode) and attrs.st_uid == os.geteuid() and
          stat.S_IMODE(attrs.st_mode) == 0o700 and os.statvfs(APP).f_flag & os.ST_RDONLY and
          os.statvfs(ACTIVE).f_flag & os.ST_RDONLY, 'TURN_SANDBOX')
    seat = _protected_json(CFG/'seat.json')
    provider = _protected_json(POLICY/'provider.json')
    _need(type(provider) is dict and set(provider) == {'port'} and type(provider['port']) is int and
          0 < provider['port'] < 65536, 'TURN_CONFIG')
    return seat, provider['port']


def _route(cfg, request):
    _need(type(cfg) is dict and set(cfg) == {'org','employee','group','dm','human','employees','instance'} and
          cfg['org'] == 'A' and cfg['human'] == 'A-backup' and cfg['employee'] in ('A-finance', 'A-sales') and
          type(request) is dict and set(request) == {'room','text','employee','org','instance'} and
          all(request[k] == cfg[k] for k in ('employee', 'org', 'instance')) and
          all(type(request[k]) is str and IDENT.fullmatch(request[k]) for k in ('room', 'instance')),
          'TURN_SCOPE')
    text = request['text']
    _need(type(text) is str and text.strip() and '\0' not in text and len(text.encode('utf-8')) <= 8192,
          'TURN_SCOPE')
    if cfg['employee'] == 'A-sales':
        _need(request['room'] == cfg['dm'] != cfg['group'] and GREETING.fullmatch(text.strip()), 'TURN_SCOPE')
    else:
        _need(cfg['dm'] is None and request['room'] == cfg['group'], 'TURN_SCOPE')
    return request['room']


def _engine():
    # Python -I excludes the script directory. Load exactly the protected public adapter.
    spec = importlib.util.spec_from_file_location('g01_weekly_engine', APP/'weekly_engine.py')
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    return engine


def _project(cfg, request, answer, proof, *, expected_calls=None):
    sid = 'de-' + _digest([cfg['org'], cfg['employee'], request['room']])[:24]
    if expected_calls is None: expected_calls = int(cfg['employee'] == 'A-finance')
    _need(type(proof) is dict and proof.get('session') == sid and type(proof.get('sdk_exit')) is int and
          proof['sdk_exit'] == 0 and type(proof.get('model_requests')) is int and
          proof['model_requests'] == 1 + expected_calls and type(proof.get('calls')) is list and
          len(proof['calls']) == expected_calls and type(answer) is str and answer.strip(), 'TURN_PROOF')
    calls = []
    for call in proof['calls']:
        _need(type(call) is dict and type(call.get('id')) is str and IDENT.fullmatch(call['id']) and
              call.get('is_error') is False and type(call.get('result')) is dict and
              type(call.get('data_reads')) is dict and set(call['data_reads']) == set(FILES) and
              all(type(count) is int and count == 1 for count in call['data_reads'].values()), 'TURN_PROOF')
        calls.append(dict(id=call['id'], result_sha256=_digest(call['result']),
                          read_files=[name for name in FILES if name in call['data_reads']]))
    return dict(answer=answer, session=proof['session'], calls=calls,
                model_requests=proof['model_requests'], sdk_exit=proof['sdk_exit'])


def _turn(request):
    cfg, port = _scope()
    room = _route(cfg, request)
    employee = cfg['employee']
    persona = ('你是财务助手。只根据获准的本周数据核对退款。' if employee == 'A-finance' else
               '你是销售助手。请简短回应问候，不查询业务数据。')
    with TemporaryDirectory(prefix='turn-', dir=STATE) as home:
        answer, proof = _engine().answer(ACTIVE, Path(home), f'http://127.0.0.1:{port}/v1', persona,
                                         cfg['org'], employee, room, request['text'], [])
    return _project(cfg, request, answer, proof)


def main():
    try:
        result = _turn(_decode(sys.stdin.buffer.read(65537), 65536))
    except Exception as error:
        # Only fixed local/engine reason codes go to stderr, never exception arguments from I/O.
        code = str(error)
        if not (type(error) is ValueError or type(error).__name__ == 'EngineError') or not re.fullmatch(r'[A-Z][A-Z_0-9]{0,63}', code):
            code = 'TURN_FAILED'
        print(code, file=sys.stderr)
        return 2
    sys.stdout.buffer.write(_encode(result) + b'\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
