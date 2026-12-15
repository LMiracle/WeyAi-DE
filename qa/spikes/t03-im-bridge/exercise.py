"""Drive the real CLI with a local answer. Never a model/DSH E2E test."""
from pathlib import Path
import datetime, hashlib, json, queue, secrets, subprocess, sys, threading, time

base = Path('qa/spikes/t03-im-bridge')
assert __debug__ and len(sys.argv) in (1, 2)
case = sys.argv[1] if len(sys.argv) == 2 else 'duplicate-line'
assert case in ('duplicate-line', 'bad-binding', 'bad-marker', 'eof', 'timeout')
nonce = secrets.token_hex(8)
answer = 'DE-' + nonce
cmd = [sys.executable, '-I', '-B', str(base/'bridge.py'), nonce]
start = time.monotonic()
p = subprocess.Popen(cmd, env={}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
q = queue.Queue()
threading.Thread(target=lambda: q.put(p.stdout.readline(4097)), daemon=True).start()
try:
    first = json.loads(q.get(timeout=155))
    assert set(first) == {'event','org_id','employee','conversation','message_id','text'}
    assert (first['event'], first['org_id'], first['employee'], first['text']) == ('input','A','A-sales','Reply with only '+answer+'.')
    response = dict(conversation=first['conversation'], message_id=first['message_id'], answer=answer)
    if case == 'bad-binding': response['message_id'] += '-other'
    if case == 'bad-marker': response['answer'] += '.'
    wire = (json.dumps(response)+'\n').encode()
    # Keep stdin OPEN after sending; a line-delimited protocol must not wait for EOF.
    worker_start = time.monotonic()
    if case == 'eof': p.stdin.close()
    elif case != 'timeout':
        p.stdin.write(wire * (2 if case == 'duplicate-line' else 1)); p.stdin.flush()
    p.wait(timeout=190 if case == 'timeout' else 55)
    worker_duration = round(time.monotonic()-worker_start, 2)
    rows = [json.loads(x) for x in p.stdout.readlines()]
    diag = p.stderr.read().decode('ascii').splitlines()
    assert all(x.startswith('T03 ') and len(x)<130 for x in diag)
    if case == 'duplicate-line':
        assert p.returncode == 0 and len(rows) == 1
        final, = rows
        assert final == dict(event='verified', result=True, conversation=first['conversation'], answer_id=final['answer_id'], employee='A-sales', sql_matched=True)
        assert isinstance(final['answer_id'], str) and final['answer_id'] != first['message_id']
        assert 'T03 requester_history=2 outsider_http=404' in diag
        assert 'T03 sql_request=1 sql_reply=1 sql_dm_rows=2 llm_calls=0 agent_runs=0' in diag
    else:
        assert p.returncode != 0 and rows == []
        assert 'T03 rejected_sql_sales_posts=0' in diag
        assert 'T03 error=' + ('worker_timeout' if case=='timeout' else 'worker_input') in diag
        if case == 'timeout': assert 158 <= worker_duration <= 185
    proof = {'scope':'synthetic standalone Cumora bridge; locally supplied answer, not LLM E2E', 'case':case,
             'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(), 'nonce':nonce,
             'command':['python','-I','-B','qa/spikes/t03-im-bridge/bridge.py',nonce],
             'elapsed_seconds':round(time.monotonic()-start,2),'after_input_seconds':worker_duration,
             'parent_env':'empty', 'artifact_sha256':{name: hashlib.sha256((base/name).read_bytes()).hexdigest() for name in ('bridge.py','device.mjs','exercise.py','host.ts','http.mjs','human.mjs','isolated.sh','materialize.py','readback.py','readback.sql')},
             'stdout':[first,*rows],'stderr':diag,'bridge_exit':p.returncode,'test_passed':True}
    out = Path('qa/evidence/t03-im-bridge'); out.mkdir(parents=True, exist_ok=True)
    with (out/(case+'-'+nonce+'.json')).open('x',encoding='utf-8') as f: json.dump(proof,f,indent=2); f.write('\n')
    print(case, 'PASS', out/(case+'-'+nonce+'.json'))
except Exception:
    if p.poll() is None:
        try: p.wait(timeout=1)
        except subprocess.TimeoutExpired: pass
    if p.poll() is not None:
        print('bridge exit:',p.returncode, file=sys.stderr)
        # Report ONLY the bridge's controlled diagnostic stream.
        for row in p.stderr.readlines():
            if row.startswith(b'T03 '): print(row.decode('ascii').strip(),file=sys.stderr)
    raise
finally:
    if not p.stdin.closed: p.stdin.close()
    if p.poll() is None:
        try: p.wait(timeout=6)
        except subprocess.TimeoutExpired: p.kill(); p.wait(timeout=5)
