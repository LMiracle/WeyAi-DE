"""Verify one native Career DM in a disposable seat (Windows).

  python demo/verify_career_weekly_report.py fixture
  WEYAI_AUTHORIZE_CAREER_WEEKLY_REPORT=1 python demo/verify_career_weekly_report.py live

Both modes use the installed employee/DSH and official browser. Only fixture
replaces the model transport. Live has one persistent experiment (<=2 HTTPS
attempts), not one per run folder. Do not clear the latch or replay on failure.
"""
import argparse
import csv
from contextlib import ExitStack, closing
from datetime import datetime, timedelta
from decimal import Decimal
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import unicodedata
from unittest.mock import patch

import career
import free_chat
import live
import live_provider as model
import live_web
from career_admin import admin, proof_matches
from onboard_control import need, put

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
HOME = ROOT / 'qa/evidence/career-weekly-report'
PORTS = {'fixture': (18483, 18484), 'live': (18485, 18486)}
AUTH = 'WEYAI_AUTHORIZE_CAREER_WEEKLY_REPORT'
QUESTION = '帮我查询一下本周销售总额和各区域的销售汇总吧'
CONFIG = {'name': '销售顾问小禾', 'capability': 'weekly', 'server': 'wsl-local'}
MEMBER, EMPLOYEE = 'A-backup', 'A-sales'
WINDOW = datetime.fromisoformat('2026-11-30T00:00:00+08:00')
REGIONS = ('华东', '华南')
TOTAL = '全周'
METRICS = ('sales', 'refunds', 'net')
EXPECTED = dict(zip((TOTAL, *REGIONS), (230, 150, 80)))
ID = re.compile(r'[A-Za-z0-9_-]{1,128}')
MID = re.compile(r'm-[A-Za-z0-9_-]{1,126}')


def source_truth(folder):
    """Independent reconstruction from the published test CSVs; no model constants."""
    raw = {name: (folder / name).read_bytes() for name in ('sales.csv', 'refunds.csv')}
    end = WINDOW + timedelta(days=7)

    def rows(name, fields):
        table = csv.DictReader(io.StringIO(raw[name].decode('utf-8')))
        need(table.fieldnames == fields, 'WEEKLY_CSV_HEADER')
        return list(table)

    def in_week(stamp):
        saved = datetime.fromisoformat(stamp)
        need(saved.utcoffset() == WINDOW.utcoffset(), 'WEEKLY_CSV_OFFSET')
        return WINDOW <= saved < end

    def amount(row):
        token = row['cny']
        need(re.fullmatch(r'[0-9]+', token) is not None, 'WEEKLY_CSV_AMOUNT')
        return int(token)  # published amounts are whole CNY

    by_region = {r: dict.fromkeys(METRICS, 0) for r in REGIONS}
    orders, refunds = {}, set()
    for row in rows('sales.csv', ['order', 'sold_at', 'region', 'cny']):
        oid, region = row['order'], row['region']
        need(oid not in orders and region in by_region, 'WEEKLY_CSV_ORDER')
        orders[oid] = region
        if in_week(row['sold_at']):
            by_region[region]['sales'] += amount(row)
    for row in rows('refunds.csv', ['refund', 'order', 'refunded_at', 'cny']):
        rid, oid = row['refund'], row['order']
        need(rid not in refunds and oid in orders, 'WEEKLY_CSV_REFUND')
        refunds.add(rid)
        if in_week(row['refunded_at']):
            by_region[orders[oid]]['refunds'] += amount(row)
    for item in by_region.values():
        item['net'] = item['sales'] - item['refunds']
    total = {k: sum(row[k] for row in by_region.values()) for k in METRICS}
    need({r: v['sales'] for r, v in {TOTAL: total, **by_region}.items()} == EXPECTED,
         'WEEKLY_CSV_GROSS')
    return {'from': WINDOW.isoformat(), 'until_exclusive': end.isoformat(), 'currency': 'CNY',
            'source_sha256': {name: live.sha(blob) for name, blob in raw.items()},
            'region_sha256': live.sha(live.canon(by_region)), 'by_region': by_region, 'total': total}


_SCOPE = re.compile(r'华东|华南|总计|合计|全周|本周|全部|总额')
_LABEL = re.compile(r'(?:扣(?:除|减)|减去)?退款后(?:的)?(?:销售(?:额|金额|总额)?)?|'
                    r'(?:未扣|扣除)?退款前(?:的)?销售(?:额|金额|总额)?|'
                    r'净销售(?:额|金额)?|销售净(?:额|金额)|净(?:额|销售|金额)|退款(?:总额|合计|金额|额)?|'
                    r'毛销售(?:额|金额)?|销售(?:总金额|总额|金额|额|收入|合计)?')
_MONEY = re.compile(r'(?<![\w.])[-+]?\d+(?:\.\d+)?(?!\d|\.\d)', re.ASCII)
_CELL_AMOUNT = re.compile(r'(?:人民币|CNY|[¥￥])?\s*([-+]?\d+(?:\.\d+)?)\s*(?:元|CNY)?')
_NON_CNY_UNIT = re.compile(r'\s*(?:[百千万亿角%％]|美元|美金|港元|欧元|USD|HKD|EUR)')


def metric(label):
    if '净' in label or '退款后' in label:
        return 'net'
    if '退款' in label and '退款前' not in label:
        return 'refunds'
    return 'sales'


def scope_of(text, previous=None):
    hits = _SCOPE.findall(text)
    areas = [hit for hit in hits if hit in REGIONS]
    if areas:
        return areas[-1]  # 华东合计 / 本周华东销售总额 both mean 华东.
    if any(hit != '总额' for hit in hits):
        return TOTAL
    return previous or (TOTAL if hits else None)


def report_facts(text, truth):
    """Recognize labeled prose and Markdown/rendered tables. A number alone proves nothing."""
    need(type(text) is str and text.strip(), 'WEEKLY_ANSWER_EMPTY')
    known = {TOTAL: truth['total'], **truth['by_region']}
    claims = {}

    def record(scope, col, value):
        need(scope in known and value == known[scope][col], 'WEEKLY_ANSWER_WRONG_COLUMN_OR_AMOUNT')
        claims.setdefault(scope, {})[col] = int(value)

    text = unicodedata.normalize('NFKC', text).replace('**', '').replace('__', '').replace('`', '')
    # This parenthesis qualifies the preceding gross-sales label; it is
    # not a new refund column. Never strip an arbitrary parenthetical label.
    text = re.sub(r'(销售(?:总额|金额|额))\s*\(\s*(?:扣除?)?退款前\s*\)', r'\1', text)
    text = re.sub(r'(?<=\d),(?=\d{3}(?:\D|$))', '', text)
    table = scope = None
    inherited = 'sales'
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        sep = '|' if '|' in line else ('\t' if '\t' in line else None)
        if sep:
            cells = [v.strip() for v in line.strip('|').split(sep)]
            if all(re.fullmatch(r':?-{2,}:?', cell) for cell in cells):
                continue
            if len(cells) >= 2 and all(_LABEL.search(col) for col in cells[1:]):
                table = [metric(_LABEL.search(col)[0]) for col in cells[1:]]
                need(len(set(table)) == len(table), 'WEEKLY_ANSWER_TABLE_HEADERS')
                continue
            if table is not None:
                area = scope_of(cells[0])
                need(area and len(cells) == len(table) + 1, 'WEEKLY_ANSWER_TABLE_ROW')
                for col, cell in zip(table, cells[1:]):
                    amount = _CELL_AMOUNT.fullmatch(cell)
                    need(amount is not None, 'WEEKLY_ANSWER_TABLE_VALUE')
                    record(area, col, Decimal(amount[1]))
                continue
        table = None
        for phrase in re.split(r'[，,、；;。！？!?]', line):
            start = 0
            for match in _MONEY.finditer(phrase):
                label = phrase[start:match.start()]
                scope = scope_of(label, scope)
                columns = _LABEL.findall(label)
                unit_ok = not _NON_CNY_UNIT.match(phrase[match.end():])
                if columns and scope:
                    need(unit_ok, 'WEEKLY_ANSWER_AMOUNT_UNIT')
                    inherited = metric(columns[-1])
                    record(scope, inherited, Decimal(match[0]))
                elif re.fullmatch(r'\s*[-*>#\s]*(?:华东|华南|合计|总计|全周|本周|总额)\s*(?:地区)?\s*[:为是=：]?\s*(?:人民币|[¥￥])?\s*', label):
                    need(unit_ok, 'WEEKLY_ANSWER_AMOUNT_UNIT')
                    record(scope, inherited, Decimal(match[0]))
                start = match.end()
            tail = phrase[start:]
            scope = scope_of(tail, scope)
            if re.search(r'[:：]\s*$', tail) and (columns := _LABEL.findall(tail)):
                inherited = metric(columns[-1])
    need({r: amounts['sales'] for r, amounts in claims.items() if 'sales' in amounts} == EXPECTED,
         'WEEKLY_ANSWER_REQUIRED_GROSS')
    return claims


def fixture_answer(actual):
    """The offline peer formats only the aggregate obtained in this continuation."""
    result = {metric: sum(row[metric] for row in actual.values()) for metric in METRICS}
    lines = ['演示周报（人民币，退款按退款日扣除）：']
    for scope, row in ((TOTAL, result), *actual.items()):
        lines.append(f"{scope}：销售总额 {row['sales']} 元，退款 {row['refunds']} 元，净额 {row['net']} 元。")
    return '\n'.join(lines)


def validate_wire(packet, step, truth):
    expected = {'model', 'messages', 'stream', 'store', 'max_tokens'} | ({'tools'} if step == 1 else set())
    gate = 'WEEKLY_OUTBOUND_SCOPE'
    model._need(type(packet) is dict and set(packet) == expected and packet['model'] == model._PIN and packet['stream'] is False
                and packet['store'] is False and type(packet['max_tokens']) is int
                and packet['max_tokens'] == model._MAX_TOKENS, gate)
    messages = packet['messages']
    system = free_chat._HEAD + free_chat._POLICY['weekly']
    if step == 2:
        system += '根据给出的演示汇总作答，不再调用工具。列出每个地区的销售总额、退款和净额，并将各列相加给出全周合计（元）。'
    prefix = [{'role': 'system', 'content': system}, {'role': 'user', 'content': QUESTION}]
    model._need(type(messages) is list and messages[:2] == prefix, gate)
    if step == 1:
        model._need(len(messages) == 2 and packet['tools'] == [free_chat._wire_tool()], gate)
        return None
    gate = 'WEEKLY_OUTBOUND_CONTINUATION'
    wire_id = model._WIRE_CALL_ID
    model._need(len(messages) == 4 and messages[2] == {
        'role': 'assistant', 'content': None, 'tool_calls': [model._call(wire_id, 'region')]}, gate)
    tool = messages[3]
    model._need(model._fields(tool, {'role', 'tool_call_id', 'content'}) and tool['role'] == 'tool'
                and tool['tool_call_id'] == wire_id and type(tool['content']) is str, gate)
    actual = model._json(tool['content'], gate)
    model._need(live.canon(actual) == live.canon(truth['by_region']), 'WEEKLY_OUTBOUND_RESULT_MISMATCH')
    return actual


def response_structure(raw, step):
    """Validate actual upstream selection, but return only finite structural facts."""
    gate = 'WEEKLY_PROVIDER_SHAPE'
    obj = model._json(raw, gate)
    choices = obj.get('choices') if type(obj) is dict else None
    model._need(type(choices) is list and len(choices) == 1 and type(choices[0]) is dict, gate)
    choice = choices[0]
    message = choice.get('message')
    model._need(type(message) is dict and message.get('role') == 'assistant', gate)
    if step == 2:
        model._need(choice.get('finish_reason') == 'stop' and message.get('tool_calls') in (None, [])
                    and type(message.get('content')) is str and bool(message['content'].strip()), gate)
        return dict(finish='stop', tool_count=0)
    calls = message.get('tool_calls')
    model._need(choice.get('finish_reason') == 'tool_calls' and type(calls) is list and 1 <= len(calls) <= 2, gate)
    ids, views = set(), set()
    for call in calls:
        fn = call.get('function') if type(call) is dict else None
        args = model._json(fn.get('arguments'), gate) if type(fn) is dict else None
        view = args.get('view') if type(args) is dict else None
        model._need(view in ('total', 'region') and view not in views, gate)
        identifier = model._call_shape(call, view, gate)
        model._need(identifier not in ids, gate)
        ids.add(identifier)
        views.add(view)
    model._need('region' in views, 'WEEKLY_PROVIDER_DID_NOT_SELECT_REGION')
    return dict(finish='tool_calls', tool_count=len(calls), preamble=bool(message.get('content')))


class Transport:
    def __init__(self, mode, deployment, truth, upstream=None):
        self.mode, self.d, self.truth, self.upstream = mode, deployment, truth, upstream
        self.steps, self.origin = [], None
        self.local_call = None
        self._continuation = free_chat._continuation
        self.lock = threading.Lock()

    def record(self):
        put(self.d.out / 'transport.json', {'mode': self.mode, 'requests': self.steps,
            'external_attempts': len(self.steps) if self.mode == 'live' else 0})

    def continuation(self, tail, pending):
        # Read the original SDK input *after* authorization, independently of
        # the re-encoded outbound packet. The private call ID never leaves here.
        view, forwarded = self._continuation(tail, pending)
        code = 'WEEKLY_LOCAL_CONTINUATION'
        actual = model._json(model._local_text(tail[-1]['content'], 2048), code)
        actual_sha = live.sha(live.canon(actual))
        model._need(view == 'region' and actual_sha == self.truth['region_sha256']
                    and self.local_call is None, code)
        self.local_call = (pending[0], actual_sha)
        return view, forwarded

    def post(self, path, key, wire, deadline, cancelled):
        with self.lock:
            step = len(self.steps) + 1
            model._need(step <= 2 and not cancelled.is_set() and deadline > time.monotonic(), 'WEEKLY_BUDGET_OR_TIMEOUT')
            packet = model._json(wire, 'WEEKLY_OUTBOUND_SCOPE')
            actual = validate_wire(packet, step, self.truth)
            p = self.d.provider
            with p._cv:
                turn = p._turn
                model._need(not p._revoked and turn is not None and turn.state == 'running' and
                            turn.text == QUESTION and turn.context == () and
                            self.d.dm_path == '/api/conversations/' + turn.origin[0] + '/messages',
                            'WEEKLY_ORIGIN_NOT_AUTHORIZED')
                origin = turn.origin
            if step == 2:
                model._need(self.origin == origin and self.local_call is not None and
                            self.steps[0].get('response', {}).get('finish') == 'tool_calls',
                            'WEEKLY_ORIGIN_NOT_CONTINUATION')
            else:
                self.origin = origin
            if self.mode == 'live':
                model._need(os.environ.get(AUTH) == '1' and self.upstream is not None, 'WEEKLY_LIVE_NOT_AUTHORIZED')
                # O_EXCL and fsync before touching the real transport. A crash or
                # ambiguous network result consumes the experiment, not a retry.
                latch = HOME / f'external-step-{step}.json'
                try:
                    live.exclusive(latch, {'run': self.d.out.name, 'step': step,
                                           'origin_sha256': live.sha(':'.join(origin).encode('utf-8'))})
                except FileExistsError:
                    raise model.ProviderError('WEEKLY_EXTERNAL_EXPERIMENT_ALREADY_USED') from None
            observation = {'step': step, 'user_count': 1, 'history_pairs': 0, 'offered_tools': int(step == 1)}
            if step == 2:
                observation['tool_result_sha256'] = live.sha(live.canon(actual))
            self.steps.append(observation)
            self.record()
        try:
            if self.mode == 'live':
                raw = self.upstream(path, key, wire, deadline, cancelled)
            else:
                message = ({'role': 'assistant', 'content': '我先核对汇总口径。', 'tool_calls': [
                    model._call('fixture-total-choice', 'total'), model._call('fixture-region-choice', 'region')]} if step == 1
                    else {'role': 'assistant', 'content': fixture_answer(actual)})
                raw = live.canon({'model': model._PIN, 'choices': [{'index': 0, 'message': message,
                    'finish_reason': 'tool_calls' if step == 1 else 'stop'}]})
            structure = response_structure(raw, step)
        except Exception as exc:
            with self.lock:
                observation['failure'] = (exc.code if isinstance(exc, model.ProviderError) and
                    re.fullmatch(r'[A-Z][A-Z0-9_]{0,79}', exc.code) else 'WEEKLY_TRANSPORT_ERROR')
                self.record()
            raise
        with self.lock:
            observation['response'] = structure
            self.record()
        return raw  # never modify/replay an upstream result


class WeeklyDeployment(career.Deployment):
    def __init__(self, out, mode, port):
        # Reuse the original lifecycle but not its two-codeword assertions.
        super().__init__(out, 'start', port)
        if mode == 'fixture':
            self.control.change(mode='rehearsal')
        self.weekly_audit = None
        self.weekly_audit_error = None

    def perform_departure(self, pump, proof):
        try:
            # Worker emits its tool/turn frames after the native reply readback.
            # Snapshot before departure removes installation. The guest audit
            # independently queries native SQL and compares it with member HTTP.
            end = time.monotonic() + 15
            while True:
                a = live.call(self.seat, op='audit')
                if a['worker']['turns'] >= 1:
                    self.weekly_audit = a
                    # Save the bounded worker receipt before prose validation:
                    # a checker failure must not require replaying a paid turn.
                    worker = a['worker']
                    put(self.out / 'weekly-worker.json', {k: worker[k] for k in ('turns', 'failures', 'tool_calls', 'calls')})
                    break
                need(time.monotonic() < end, 'WEEKLY_WORKER_TURN_NOT_REPORTED')
                time.sleep(.15)
        except Exception as exc:
            self.weekly_audit_error = career.onboard.reason(exc)
        finally:
            super().perform_departure(pump, proof)


def load(out, filename):
    return json.loads((out / filename).read_bytes())


def verify(out, mode, d, truth, transport):
    b = load(out, 'browser.json')
    need(b['pass'] is True and b['mode'] == f'weekly-{mode}' and b['config'] == CONFIG
         and b['member'] == MEMBER and b['employee'] == EMPLOYEE and b['history_readonly'] is True
         and all(b[k] == 1 for k in ('save_posts', 'onboard_posts', 'message_posts', 'offboard_posts'))
         and b['weekly_message_http_statuses'] == [202] and len(b['turns']) == 1, 'WEEKLY_BROWSER_COUNTS')
    screenshots = ('weekly-question.png', 'quoted-reply-1.png', 'weekly-departed-history.png')
    for screenshot in screenshots:
        file = out / screenshot
        need(screenshot in b['screenshots'] and file.stat().st_size > 24, 'WEEKLY_SCREENSHOT_MISSING')
        with file.open('rb') as image:
            need(image.read(8) == b'\x89PNG\r\n\x1a\n', 'WEEKLY_SCREENSHOT_FORMAT')
    member_dom = b['weekly_dom']
    need(member_dom['question'] == member_dom['quote'] == QUESTION, 'WEEKLY_DOM_QUESTION_OR_QUOTE')
    pair, = b['turns']
    room, origin, reply = b['room'], pair['origin'], pair['reply']
    need(ID.fullmatch(room) and MID.fullmatch(origin) and MID.fullmatch(reply) and origin != reply,
         'WEEKLY_NATIVE_IDS')
    need(transport.origin == (room, origin), 'WEEKLY_ORIGIN_NOT_SAME_SEND')
    a = d.weekly_audit
    need(a is not None, d.weekly_audit_error or 'WEEKLY_MISSING_NATIVE_AUDIT')
    worker = a['worker']
    ins = load(out, 'installed.json')
    need(a['config'] == ins['config'] == CONFIG and a['display_name'] == CONFIG['name'] and
         a['ssh_verified'] is True and all(a[k] == ins[k] for k in ('base', 'live')) and
         a['profile'] == ins['proof']['profile'] and a['binding'] == {
            'org': 'A', 'employee': EMPLOYEE, 'device': ins['proof']['device'], 'heartbeat': True}
         and worker['device'] == ins['proof']['device'], 'WEEKLY_INSTALL_BINDING')
    rows = a['rows']
    need(len(rows) == 2, 'WEEKLY_NATIVE_STORAGE_ROW_COUNT')
    answer = rows[1]['body']
    expected_rows = [dict(id=origin, room=room, author=MEMBER, body=QUESTION, quote=None),
                     dict(id=reply, room=room, author=EMPLOYEE, body=answer, quote=origin)]
    need(rows == expected_rows and pair['reply_sha256'] == live.sha(answer.encode('utf-8')), 'WEEKLY_SQL_PAIR')
    http_rows = sorted(b['weekly_http'], key=lambda r: r['sequence'])
    need([{k: v for k, v in row.items() if k != 'sequence'} for row in http_rows] == rows and
         b['weekly_receipt'] == {'id': origin, 'sequence': http_rows[0]['sequence'], 'status': 202}, 'WEEKLY_HTTP_SQL_MISMATCH')
    facts = report_facts(answer, truth)
    need(report_facts(member_dom['answer'], truth) == facts, 'WEEKLY_DOM_FACTS_MISMATCH')
    need(worker['online'] is True and not worker.get('error') and worker['mode'] == 'live-model' and
         worker['model'] == model._PIN and worker['turns'] == 1 and worker['failures'] == 0
         and worker['tool_calls'] == 1 and len(worker['calls']) == 1, 'WEEKLY_WORKER_COUNTS')
    call, = worker['calls']
    need(call['event'] == 'tool' and call['view'] == 'region' and
         re.fullmatch(r'call_[0-9a-f]{32}', call['call_id']) and call['result_sha256'] == truth['region_sha256']
         and transport.local_call == (call['call_id'], call['result_sha256'])
         and call['reply_sha256'] == pair['reply_sha256'], 'WEEKLY_WORKER_TOOL_OR_HASH')
    need(not d.pump.error and not d.pump.diagnostic_error and d.pump.events == [
        {'stage': 'accepted', 'reply_digest': live.sha(b'')},
        {'stage': 'accepted', 'reply_digest': pair['reply_sha256']}], 'WEEKLY_MODEL_RELAY')
    digest = live.sha(f'{room}:{origin}'.encode('utf-8'))
    with closing(sqlite3.connect((out / 'requests.sqlite').as_uri() + '?mode=ro', uri=True)) as db:
        need(db.execute('SELECT * FROM free_state').fetchall() == [(1, 1, 'weekly')] and
             db.execute('SELECT digest FROM free_origins').fetchall() == [(digest,)] and
             db.execute('SELECT digest,step FROM free_attempts ORDER BY step').fetchall() == [(digest, 1), (digest, 2)] and
             db.execute('SELECT count(*) FROM free_failures').fetchone() == (0,), 'WEEKLY_REQUEST_LEDGER')
    trace = load(out, 'transport.json')
    need(trace['mode'] == mode and trace['requests'] == transport.steps and len(transport.steps) == 2 and
         trace['external_attempts'] == (2 if mode == 'live' else 0), 'WEEKLY_TRANSPORT_COUNTS')
    first, second = transport.steps
    need(first['response']['finish'] == 'tool_calls' and first['response']['tool_count'] in (1, 2) and
         second['response'] == {'finish': 'stop', 'tool_count': 0} and
         second['tool_result_sha256'] == call['result_sha256'], 'WEEKLY_TRANSPORT_RESULT')
    if mode == 'fixture':
        need(first['response'] == {'finish': 'tool_calls', 'tool_count': 2, 'preamble': True}
             and answer == fixture_answer(truth['by_region']), 'WEEKLY_FIXTURE_NOT_COALESCED')
    else:
        for step in (1, 2):
            need(load(HOME, f'external-step-{step}.json') == {'run': out.name, 'step': step, 'origin_sha256': digest},
                 'WEEKLY_LIVE_LATCH_READBACK')
    departed = load(out, 'departure-audit.json')
    need(proof_matches(ins['proof'], departed) and departed['history_room'] == room and
         departed['history_counts'] == {'own_dm': 2, 'employee_dms': 2, 'tenant_messages': 2} and
         departed['local_model_requests'] == 2 and departed['local_model_canceled'] == 0, 'WEEKLY_DEPARTURE_AUDIT')
    cleanup = load(out, 'cleanup.json')
    need(d.seat.cleaned and cleanup == {'cleaned': True, 'scope': d.seat.unit}, 'WEEKLY_SCOPE_CLEANUP')
    live.exclusive(out / 'weekly-readback.json', {'sql': rows, 'http': http_rows, 'visible': member_dom, 'facts': facts,
        'worker': {'turns': worker['turns'], 'failures': worker['failures'], 'tool_calls': worker['tool_calls'],
                   'view': call['view'], 'result_sha256': call['result_sha256'], 'reply_sha256': call['reply_sha256']},
        'requests': {'member_posts': 1, 'guest_model': 2, 'ledger': 2, 'transport': 2,
                     'external_attempts': trace['external_attempts']}})
    return {'mode': mode, 'question': QUESTION, 'turn': pair, 'gross_cny': EXPECTED,
            'screenshots': screenshots, 'external_attempts': trace['external_attempts'], 'cleanup': cleanup}


def available_ports(ports):
    with ExitStack() as stack:
        for port in ports:
            sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
            if os.name == 'nt':
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                sock.bind(('127.0.0.1', port))
            except OSError:
                raise RuntimeError('WEEKLY_PORT_UNAVAILABLE') from None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('mode', choices=PORTS)
    mode = parser.parse_args().mode
    if mode == 'live':
        need(os.environ.get(AUTH) == '1', 'WEEKLY_LIVE_NOT_AUTHORIZED')
        need(not any(os.path.lexists(HOME / f'external-step-{i}.json') for i in (1, 2)),
             'WEEKLY_EXTERNAL_EXPERIMENT_ALREADY_USED')
    need(os.name == 'nt' and __debug__, 'WEEKLY_WINDOWS_REQUIRED')
    node = shutil.which('node')
    chrome = Path(os.environ['ProgramFiles']) / 'Google/Chrome/Application/chrome.exe'
    need(node is not None and chrome.is_file(), 'WEEKLY_NODE_OR_CHROME_MISSING')
    ports = PORTS[mode]
    available_ports(ports)
    out = HOME / f'{mode}-{secrets.token_hex(8)}'
    out.mkdir(parents=True, exist_ok=False)
    print('CAREER WEEKLY EVIDENCE', out, flush=True)
    truth = source_truth(ROOT / 'qa/fixtures/sales-week')
    live.exclusive(out / 'source.json', truth)
    live.exclusive(out / 'candidate.json', career.candidate() | {Path(__file__).name: live.sha(Path(__file__).read_bytes())})
    d = WeeklyDeployment(out, mode, ports[0])
    need(d.control.available, 'WEEKLY_WSL_NOT_REGISTERED')
    transport = Transport(mode, d, truth, model._post if mode == 'live' else None)
    transport.record()
    try:
        with ExitStack() as stack:
            if mode == 'fixture':
                stack.enter_context(patch.object(model, '_config', return_value=('/offline', 'WEEKLY-FIXTURE-ONLY')))
            stack.enter_context(patch.object(free_chat, '_continuation', new=transport.continuation))
            stack.enter_context(patch.object(model, '_post', new=transport.post))
            stack.enter_context(patch.object(live_web, 'COOKIE', f'weyai_career_weekly_{ports[1]}'))
            stack.callback(d.close)
            stack.enter_context(admin(d))
            run = subprocess.run([node, str(HERE / 'career_browser.mjs'), f'weekly-{mode}', str(out)],
                                 cwd=ROOT, timeout=560, check=False)
            live.exclusive(out / 'browser-exit.json', {'exit_code': run.returncode})
            need(run.returncode == 0, 'WEEKLY_BROWSER_FAILED')
        result = verify(out, mode, d, truth, transport)
        live.exclusive(out / 'pass.json', result)
        print('CAREER WEEKLY VERIFIED', mode, out, flush=True)
    except BaseException as exc:
        put(out / 'failure.json', {'reason': career.onboard.reason(exc), 'cleanup_verified': bool(getattr(d.seat, 'cleaned', False))})
        raise


if __name__ == '__main__':
    try:
        main()
    except (Exception, KeyboardInterrupt) as exc:
        print('CAREER WEEKLY STOPPED', career.onboard.reason(exc), flush=True)
        sys.exit(2)
