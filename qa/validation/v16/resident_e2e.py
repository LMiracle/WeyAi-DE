"""本机 Docker Desktop 三端验收。python -B qa/validation/v16/resident_e2e.py --help"""
import argparse
from contextlib import closing, contextmanager
import importlib
from typing import Any
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[3]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / 'de-server/sales'))
sales_model = importlib.import_module('sales_model')


def check(ok, reason):
    if not ok:
        raise RuntimeError(reason)


@contextmanager
def observer(local, events):
    # 仅转发到本轮私有 Ollama；原始消息只用于内存内的上下文断言。
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_POST(self):
            raw = self.rfile.read(int(self.headers['Content-Length']))
            data = json.loads(raw)
            if self.path=='/v1/embeddings' and data.get('model')=='bge-m3:latest':
                with closing(HTTPConnection('127.0.0.1',local.port,timeout=25)) as conn:
                    conn.request('POST',self.path,raw,{'Content-Type':'application/json'})
                    res=conn.getresponse();self.send_response(res.status);self.end_headers();self.wfile.write(res.read());return
            if self.path not in ('/v1/chat/completions', '/api/chat') or data['model'] != getattr(events,'model',sales_model.MODEL):
                return self.send_error(403)
            event = dict(path=self.path, messages=data['messages'], toolnames=[t['function']['name'] for t in data.get('tools',[])])
            if hasattr(events,'capture_request'):events.capture_request(data)
            events.append(event)
            with closing(HTTPConnection('127.0.0.1', local.port, timeout=125)) as conn:
                conn.request('POST', self.path, raw, {'Content-Type': 'application/json'})
                res = conn.getresponse()
                event['http'] = res.status
                self.send_response(res.status)
                self.send_header('Content-Type', res.getheader('Content-Type') or 'application/json')
                self.end_headers()
                for line in res:
                    if hasattr(events,'observe') and line.startswith(b'data: {'):
                        events.observe(event,json.loads(line[6:]))
                    self.wfile.write(line)

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield 'http://host.docker.internal:' + str(server.server_port)
        finally:
            server.shutdown()
            thread.join()


# 只回传绑定、进程身份和含测试标记的文件路径，不回传令牌或会话内容。
SCAN = r"""
import json,sys,os
from pathlib import Path
root=Path('/data')
m=json.loads((root/'control.json').read_bytes())
b=m.get('boot',{})
pids=[]
for p in Path('/proc').glob('[0-9]*'):
    try:
        if (p/'cmdline').read_bytes().split(b'\0')[0]==b'/opt/dsh/node/bin/node':
            pids.append(p.name+':'+(p/'stat').read_text().split()[21])
    except OSError:pass
files={}
for p in root.rglob('*'):
    if not p.is_symlink() and p.is_file() and p.stat().st_size<16777216:
        raw=p.read_bytes()
        for v in sys.argv[1:]:
            if v.encode() in raw:files.setdefault(v,[]).append(str(p.relative_to(root)))
print(json.dumps(dict(status=m['status'],retired=m['retired'],folder=os.path.lexists(root/'employee'),
    binding={k:b[k] for k in ('tenant','employee','computer','assignment','direct','group','owner') if k in b},pids=pids,files=files)))
"""


class Trial:
    def __init__(self, args):
        self.project = 'resident16' + secrets.token_hex(8)
        self.env = dict(os.environ, DE_INTERNAL_TOKEN=secrets.token_hex(32),
                        DE_BOOTSTRAP_TOKEN=secrets.token_hex(32), DE_LOCAL_MODELS=sales_model.MODEL,
                        DE_MEMBER_PORT='0', DE_SERVER_PORT='0', COMPOSE_DISABLE_ENV_FILE='1')
        self.args = args
        self.events = []
        self.codes = {'dm': 'DM' + secrets.token_hex(3).upper(), 'group': 'GR' + secrets.token_hex(3).upper()}
        self.report: dict[str, Any] = dict(project=self.project, model=sales_model.MODEL, digest=sales_model.PIN,
                           checks={}, snapshots={}, turns=[], errors=[], passed=False)
        self.stage = 'setup'

    def docker(self, *args, stdin=None):
        proc = subprocess.run(['docker', *args], cwd=ROOT, env=self.env, input=stdin, capture_output=True,
                              encoding='utf-8', errors='replace', timeout=200)
        if proc.returncode:
            raise RuntimeError(args[0] + ': ' + proc.stderr[-600:])
        return proc.stdout.strip()

    def compose(self, *args):
        return self.docker('compose', '--env-file', os.devnull, '-p', self.project, '-f',
                           'deploy/enterprise16/compose.yaml', '-f', 'deploy/enterprise16/dsh16.yaml',
                           '-f', '-', *args, stdin=self.overlay)

    def record(self, name, ok):
        self.report['checks'][name] = bool(ok)
        print(name, bool(ok), flush=True)

    def up(self):
        self.compose('up', '-d', '--no-build', '--pull', 'never', '--wait', '--wait-timeout', '140',
                     'im', 'server', 'member', 'worker1')
        self.ports = {}
        for service in ('server','member'):
            for _ in range(10):
                address=self.compose('port',service,'8080')
                if address!='invalid IP:0':break
                time.sleep(0.5)
            if not address.startswith('127.0.0.1:'):
                raise RuntimeError('invalid loopback mapping: '+service)
            port=int(address.split(':')[1]);check(0<port<=65535,'port')
            self.ports[service]=port
        self.ids = {s: self.compose('ps', '-q', s) for s in ('server', 'worker1')}
        self.report.setdefault('boots', []).append(self.ids)

    def api(self, op, *, status=200, **body):
        member = op in ('me', 'history', 'send', 'download')
        token = self.member if member else self.admin
        with closing(HTTPConnection('127.0.0.1', self.ports['member' if member else 'server'], timeout=50)) as conn:
            conn.request('POST', ('/member/' if member else '/api/') + op, json.dumps(body).encode(),
                         {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token})
            res = conn.getresponse()
            raw = res.read()
            check(res.status == status, op + ' HTTP ' + str(res.status))
            if status == 200:
                return json.loads(raw)

    def scan(self, name):
        snap = json.loads(self.docker('exec', '-i', self.ids['worker1'], 'python3', '-B', '-',
                                      *self.codes.values(), stdin=SCAN))
        self.report['snapshots'][name] = snap
        return snap

    def state(self, name):
        s = self.api('inspect', id=self.key)
        keys = ('status', 'used', 'tokens', 'modelName', 'lastModel', 'provider', 'errorCode', 'plugins', 'pluginStatus')
        self.report.setdefault('states', {})[name] = {k: s.get(k) for k in keys}
        check(s['status'] == 'running' and s['provider'] == 'ollama' and s['modelName'] == sales_model.MODEL
              and s['employee'] == self.key and s['plugins'] == ['tool-fs'], 'employee binding')
        return s

    def room(self, channel):
        return {'employee': self.key} if channel == 'dm' else {}

    def histories(self):
        return {k: self.api('history', **self.room(k))['rows'] for k in self.codes}

    def offline(self):
        check(self.docker('inspect', '-f', '{{.State.Status}}', self.ids['server']) == 'exited', 'server running')

    def turn(self, channel, follow):
        self.stage = label = ('resume_' if follow else 'offline_') + channel
        code = self.codes[channel]
        other = self.codes['dm' if channel == 'group' else 'group']
        text = '请只回复上一次给你的代号。' if follow else '请原样重复以下字符串，不要解释或介绍自己：' + code
        if channel == 'group':
            text = '@' + self.key + ' ' + text
        if not follow:
            self.offline()
        start = len(self.events)
        mid = self.api('send', text=text, **self.room(channel))['id']
        entry = dict(stage=label, origin=mid)
        self.report['turns'].append(entry)
        end = time.monotonic() + self.args.wait
        while time.monotonic() < end:
            rows = self.api('history', **self.room(channel))['rows']
            replies = [r for r in rows if r['quote'] == mid]
            if replies:
                break
            time.sleep(1)
        else:
            raise TimeoutError(label + ' no quoted reply')
        check(len(replies) == 1 and replies[0]['author'] == self.key and
              any(r['id'] == mid and r['author'] == self.owner and r['body'] == text for r in rows), 'native quote')
        if not follow:
            self.offline()
        answer = replies[0]['body']
        calls = self.events[start:]
        entry.update(reply=replies[0], routes=[e['path'] for e in calls])
        self.record(label + '_answer', code in answer and other not in answer)
        self.record(label + '_dsh_transport', calls and all(e.get('http') == 200 and e['path'] == '/v1/chat/completions' for e in calls))
        self.record(label + '_isolation', calls and all(other not in json.dumps(e['messages']) for e in calls))
        if follow:
            messages = calls[0]['messages'] if calls else []
            entry['history_shape']=[(m.get('role'),code in str(m.get('content')),len(str(m.get('content')))) for m in messages]
            print(label,entry['history_shape'],flush=True)
            users = [i for i, m in enumerate(messages) if m.get('role') == 'user']
            # SDK may insert a user-role context block between the actual prompt and answer.
            self.record(label + '_native_history', len(users) >= 2 and
                        '请只回复上一次给你的代号' in str(messages[users[-1]]['content']) and
                        code not in str(messages[users[-1]]['content']) and
                        any('请原样重复以下字符串' in str(messages[i]['content']) and
                            code in str(messages[i]['content']) and
                            any(m.get('role')=='assistant' and code in str(m.get('content'))
                                for m in messages[i+1:users[-1]]) for i in users[:-1]))
        return self.scan(label)

    def run(self):
        self.up()
        self.stage = 'onboard'
        self.admin = self.env['DE_BOOTSTRAP_TOKEN']
        self.admin = self.api('createTenant', name='QA', adminName='Admin')['token']
        dep = self.api('createDepartment', name='Sales')['id']
        self.member = self.api('createMember', department=dep, name='Chen')['token']
        self.owner = self.api('me')['member']
        self.key = self.api('onboard', owner=self.owner, name='Lin', role='Sales', limit=32,
                            modelName=sales_model.MODEL, plugins=['tool-fs'])['id']
        self.state('start')
        check(not any(self.histories().values()), 'dirty history')
        self.compose('stop', 'server')
        dm = self.turn('dm', False)
        group = self.turn('group', False)
        self.record('native_files', all(group['files'].get(v) for v in self.codes.values()))
        self.record('resident', set(dm['pids']).intersection(group['pids']))
        self.record('offline', True)
        old = self.histories()
        self.offline()
        self.up()
        self.stage = 'restart'
        before = self.state('before')
        previous = self.ids['worker1']
        self.compose('down')
        self.up()
        after = self.state('after')
        cold = self.scan('cold')
        self.record('cold_binding', previous != self.ids['worker1'] and cold['binding'] == group['binding']
                    and cold['binding']['employee'] == self.key and cold['binding']['owner'] == self.owner)
        self.record('cold_files', all(set(group['files'].get(v, [])).intersection(cold['files'].get(v, [])) for v in self.codes.values()))
        self.record('cold_history', old == self.histories())
        self.record('cold_usage', before['used'] == after['used'] == len(self.events) and before['tokens'] == after['tokens'])
        a = self.turn('dm', True)
        b = self.turn('group', True)
        self.record('resident_after_restart', set(a['pids']).intersection(b['pids']))
        final = self.state('final')
        self.record('usage', final['used'] == len(self.events) and final['lastModel'] == sales_model.MODEL)
        self.stage = 'retire'
        history = self.histories()
        self.record('exactly_once', all(len(rows) == 4 for rows in history.values()))
        check(self.api('retire', id=self.key)['status'] == 'retired', 'retire')
        for phase in ('retired', 'retired_reopen'):
            if phase == 'retired_reopen':
                self.compose('down')
                self.up()
            snap = self.scan(phase)
            self.record(phase + '_workspace', not snap['folder'] and not snap['files'] and not snap['pids']
                        and not snap['binding'] and snap['status'] == 'retired' and self.key in snap['retired'])
            self.api('send', employee=self.key, text='stale', status=409)
            self.record(phase + '_history', self.histories() == history and any(p['id'] == self.key and
                        p['status'] == 'retired' for p in self.api('me')['people']))

    def execute(self):
        images = {s: self.docker('image', 'inspect', '-f', '{{.Id}}', tag) for s, tag in
                  [('worker1', self.args.worker), ('server', self.args.server), ('im', self.args.im)]}
        self.report['images'] = images
        services = {s: dict(image=i) for s, i in images.items()}
        services['member'] = dict(image=images['server'])
        services['server']['environment'] = dict(DE_SLOTS='http://worker1:8080')
        self.overlay = json.dumps(dict(services=services))
        with sales_model.local() as local, observer(local, self.events) as url:
            self.env['DE_MODEL_URL'] = url
            try:
                self.run()
            except Exception:
                try:
                    self.scan('failure')
                except Exception:
                    pass
                raise
            finally:
                self.compose('down', '-v')
                left = [self.docker(*cmd, '--filter', 'label=com.docker.compose.project=' + self.project)
                        for cmd in [('ps', '-aq'), ('network', 'ls', '-q'), ('volume', 'ls', '-q')]]
                self.record('cleanup', not any(left))
        self.report['passed'] = all(self.report['checks'].values())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker', default='weyai-de16-worker:dsh')
    parser.add_argument('--server', default='weyai-de16-server:dsh')
    parser.add_argument('--im', default='weyai-de16-im:dev')
    parser.add_argument('--wait', type=int, default=150)
    parser.add_argument('--replay',type=Path,help='reuse only synthetic DM and group markers from a prior report')
    trial = Trial(parser.parse_args())
    if trial.args.replay:
        import re
        prior=json.loads(trial.args.replay.read_bytes())
        for channel,prefix in [('dm','DM'),('group','GR')]:
            item,=[t for t in prior['turns'] if t['stage']=='offline_'+channel]
            marker=item['reply']['body'].strip()
            check(re.fullmatch(prefix+'[A-F0-9]{6}',marker),'invalid replay marker')
            trial.codes[channel]=marker
    trial.report['markers']=trial.codes
    output = Path(__file__).with_name('resident_e2e_' + trial.project + '.json')
    print(output, flush=True)
    try:
        trial.execute()
    except Exception as exc:
        trial.report['errors'].append(dict(stage=trial.stage, reason=str(exc)))
        print(trial.report['errors'])
    finally:
        output.write_text(json.dumps(trial.report, ensure_ascii=False, indent=2), encoding='utf-8')
    sys.exit(0 if trial.report['passed'] else 1)
