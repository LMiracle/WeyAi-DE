"""Real Cumora and pinned DSH, with a test-only private model peer (no internet).

Run on Windows: py -3 -IB -X utf8 demo/test_live_employee_seat.py
"""
from contextlib import contextmanager
import importlib.util
import json
from pathlib import Path
import secrets
import subprocess as sp
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
GREETING = '你好，销售同事，这是一条合成测试。请用一句话介绍你能做什么。'
TOTAL = '请根据演示数据汇总本周销售，按退款日扣除。'
REFUSAL = '这是合成测试：此轮模拟模型预算拒绝。'
TEXT = '- 测试模型自由文本。\n- 第二行保留字面 \\n。'
TOTAL_TEXT = '按退款日扣除，本周演示净额 200 元；这是模型对端的自由文本。'


@contextmanager
def fake_peer(relay, employee, tool):
    box = relay.Mailbox()
    calls, errors = [], []
    stop = threading.Event()
    expected_totals = {'sales': 230, 'refunds': 30, 'net': 200}
    selected = {'id': 'call_local_acceptance', 'type': 'function',
                'function': {'name': 'read_weekly_sales',
                             'arguments': '{"dataset":"weekly-sales","view":"total"}'}}

    def complete(body):
        assert body['model'] == 'deployment-chat' and body['stream'] is True and body['tools'] == [tool]
        messages = body['messages']
        question = messages[1]['content']
        assert messages[:2] == [{'role':'system', 'content':employee.PERSONA}, {'role':'user', 'content':question}]
        calls.append((question, len(messages)))
        if question == REFUSAL:
            assert len(messages) == 2 and calls.count((REFUSAL, 2)) == 1
            return {'error': 'MODEL_BUDGET'}
        msg = {'role': 'assistant', 'content': None}
        finish = 'stop'
        if question == GREETING:
            assert len(messages) == 2 and calls.count((GREETING, 2)) == 1
            msg['content'] = TEXT
        elif question == TOTAL and len(messages) == 2:
            msg['tool_calls'] = [selected]
            finish = 'tool_calls'
        elif question == TOTAL and len(messages) == 4:
            assert messages[2] == {'role':'assistant','content':None,'tool_calls':[selected]}
            response = messages[3]
            assert {k: response[k] for k in ('role', 'tool_call_id')} == {'role':'tool','tool_call_id':selected['id']}
            assert set(response) == {'role','tool_call_id','content'} and json.loads(response['content']) == expected_totals
            msg['content'] = TOTAL_TEXT
        else:
            raise AssertionError('OUT_OF_SCOPE_FIXTURE')
        return {'choices': [{'message': msg, 'finish_reason': finish}]}

    def loop():
        while not stop.is_set():
            job = box.take()
            if job is None:
                stop.wait(.03)
                continue
            try:
                result = complete(job['body'])
            except Exception as exc:
                errors.append(exc)
                result = {'error': 'MODEL_FIXTURE'}
            if not box.finish(job['id'], result):
                errors.append(AssertionError('LATE_FIXTURE'))

    with relay.listener(box) as url:
        th = threading.Thread(target=loop, daemon=True)
        th.start()
        try:
            yield url, calls, errors
        finally:
            stop.set()
            th.join(3)
            assert not th.is_alive()


def guest():
    sys.path[:0] = [str(HERE), str(ROOT/'qa/validation/a02-web'), str(ROOT/'qa/validation/a04-owner'),
                    str(ROOT/'de-client/weekly-addon')]
    import delivery
    import live_employee
    import live_release
    import live_relay
    import people
    import publish
    import weekly_engine
    import worker
    worker.preinstall()
    worker.verify_sandbox()
    publish.isolated()

    step = 'install'
    try:
        with people.company() as im, fake_peer(live_relay, live_employee, weekly_engine.TOOL) as (url, calls, errors):
            owner = live_employee.OWNER
            room = im.rooms[owner]
            base = delivery.review(owner, im)['release']
            delivery.approve(owner, im, base)
            digest = delivery._sha(delivery._canon(live_release.inputs(base)))
            live_release.approve(base, digest)
            slot, release, old = delivery.install(owner, im)
            assert release == base == old['installed_digest'] and digest != base
            info = live_release.install(slot, base)
            assert info['release'] == digest
            spec = importlib.util.spec_from_file_location('installed_live_worker', info['layer']/'live_worker.py')
            api = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(api)

            step = 'worker_ready'
            with api.serve(im, owner, slot, release, url) as snapshot:
                assert snapshot()['online'] and snapshot()['mode'] == live_employee.MODE
                peer = im.rooms['A-peer']
                im.post('A-peer', peer, GREETING)

                def chat(prompt, expected_reply):
                    original = im.post(owner, room, prompt)
                    limit = time.monotonic() + 45
                    while time.monotonic() < limit:
                        rows = im.sql(room)
                        quoted = [m for m in rows if m['author'] == 'A-sales' and m['quote'] == original]
                        assert snapshot()['online'], snapshot().get('error', 'WORKER_OFFLINE')
                        if quoted:
                            assert len(quoted) == 1 and quoted[0]['body'] == expected_reply, quoted
                            assert rows == im.view(owner, room)
                            return
                        time.sleep(.1)
                    raise AssertionError(('REPLY_TIMEOUT', calls, snapshot()))

                step = 'normal_text'
                chat(GREETING, TEXT)
                step = 'native_tool'
                chat(TOTAL, TOTAL_TEXT)
                step = 'budget'
                chat(REFUSAL, live_employee.UNAVAILABLE)
                step = 'readback'
                limit = time.monotonic() + 5
                while snapshot()['turns'] != 3 and time.monotonic() < limit:
                    time.sleep(.03)
                state = snapshot()
                assert (state['turns'], state['tool_calls'], state['failures']) == (3, 1, 1), state
                assert state['calls'][0]['call_id'] == 'call_local_acceptance'
                assert len(im.sql(peer)) == 1 and im.sql(peer)[0]['author'] == 'A-peer'
                assert im.sql(im.rooms['A-requester']) == []
                assert not errors and calls == [(GREETING, 2), (TOTAL, 2), (TOTAL, 4), (REFUSAL, 2)], (errors, calls)
            assert delivery.check(slot, base) == old and live_release.verify_live(slot, base) == info
    except Exception:
        print('FAIL live employee isolated test:', step, file=sys.stderr, flush=True)
        raise
    print('PASS installed live employee: native quote, free text, DSH aggregate, budget refusal; no external model', flush=True)


def windows():
    scope = 'weyai-demo-live-employee-' + secrets.token_hex(8) + '.scope'
    wsl = ['wsl.exe', '-d', 'Ubuntu-22.04', '-u', 'root', '--cd', str(ROOT), '--exec']
    recipe = (ROOT/'qa/validation/a02-web/namespace.sh').read_text(encoding='utf-8')
    old = 'qa/validation/a02-web/scenario.py "$1"'
    assert recipe.count(old) == 1
    recipe = recipe.replace(old, 'demo/test_live_employee_seat.py --guest')
    cmd = [*wsl, '/usr/bin/env', '-i', 'PATH=/usr/sbin:/usr/bin:/bin', 'LANG=C.UTF-8', 'HOME=/tmp', 'TMPDIR=/tmp',
           '/usr/bin/systemd-run', '--quiet', '--scope', '--unit='+scope, '--property=MemorySwapMax=0',
           '--property=RuntimeMaxSec=230s', '--property=TimeoutStopSec=6s', '/usr/bin/unshare', '--mount', '--uts',
           '--pid', '--fork', '--kill-child', '--ipc', '--net', '--mount-proc', '--', '/bin/bash', '-s', '--', 'accept']
    result = sp.run(cmd, input=recipe.encode(), timeout=250)
    status = sp.check_output([*wsl, '/usr/bin/systemctl', 'show', '-p', 'ActiveState', '--value', scope], timeout=10)
    assert status.strip() in (b'inactive', b'failed'), status
    return result.returncode


if __name__ == '__main__':
    if sys.argv[1:] == ['--guest']:
        guest()
    elif not sys.argv[1:]:
        sys.exit(windows())
    else:
        sys.exit('unexpected invocation')
