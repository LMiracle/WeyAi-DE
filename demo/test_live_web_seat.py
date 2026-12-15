"""Disposable real Cumora + Windows Chrome smoke; no employee runtime or model.

From this workspace (with playwright-core available to Node):
  py -3 -B -X utf8 demo/test_live_web_seat.py
To test the parent-composed seat instead, run test_live_web_browser.mjs on its
/start URL (omit --send if the parent seat is not disposable).
"""
from pathlib import Path
from contextlib import redirect_stdout
import json
import os
import re
import subprocess as sp
import sys
import threading

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import launch
from live_web import web
from live_web_inner import NativeWeb


def _bootstrap():
    scope = Path('/proc/self/cgroup').read_text().strip()
    assert os.getpid() == 1 and os.geteuid() == 0 and __debug__
    assert re.fullmatch(r'0::/system.slice/weyai-native-web-[a-f0-9]{16}\.scope', scope)
    assert (Path('/sys/fs/cgroup') / scope.split(':')[-1].lstrip('/') / 'memory.swap.max').read_text().strip() == '0'
    recipe = (ROOT / 'qa/validation/a02-web/namespace.sh').read_text(encoding='utf-8')
    old = 'qa/validation/a02-web/scenario.py "$1"'
    assert recipe.count(old) == 1
    os.execv('/bin/bash', ['/bin/bash', '-c', recipe.replace(old, 'demo/test_live_web_seat.py --guest'), 'web-smoke', 'accept'])


def _guest():
    assert os.getpid() == 1 and os.geteuid() == 0 and __debug__
    assert re.fullmatch(r'0::/system.slice/weyai-native-web-[a-f0-9]{16}\.scope', Path('/proc/self/cgroup').read_text().strip())
    sys.path.insert(0, str(ROOT / 'qa/validation/a04-owner'))
    from people import company
    output = sys.stdout

    def emit(value):
        print('@demo ' + json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(',', ':')), file=output, flush=True)

    with redirect_stdout(sys.stderr):
        emit({'event': 'namespace', 'namespace': os.readlink('/proc/self/ns/mnt')})
        with company() as im:
            native = NativeWeb(im)
            try:
                emit({'event': 'ready'})
                while raw := sys.stdin.buffer.readline((4 << 20) + 1):
                    if len(raw) > 4 << 20 or not raw.endswith(b'\n'):
                        break
                    msg = json.loads(raw)
                    if msg == {'op': 'smoke_audit'}:
                        rows = im.sql(im.rooms['A-backup'])
                        emit({'ok': not native.sockets and len(rows) == 1 and rows[0]['author'] == 'A-backup'
                              and rows[0]['body'].startswith('Local native UI smoke ')})
                    else:
                        emit({'ok': True, 'data': native.handle(msg)})
            finally:
                native.close()


class _SmokeSeat(launch.Seat):
    def boot(self):
        self.unit = self.unit.replace('weyai-sales-demo-', 'weyai-native-web-', 1)
        cmd = self.wsl + ['/usr/bin/systemd-run', '--quiet', '--scope', '--unit=' + self.unit,
                          '--property=MemorySwapMax=0', '--property=RuntimeMaxSec=4min',
                          '--property=TimeoutStopSec=6s', '--', '/usr/bin/unshare', '--mount', '--uts',
                          '--pid', '--fork', '--kill-child', '--ipc', '--net', '--mount-proc', '--',
                          '/usr/bin/python3', '-IB', 'demo/test_live_web_seat.py', '--bootstrap']
        self.proc = sp.Popen(cmd, cwd=ROOT, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL,
                             creationflags=sp.CREATE_NEW_PROCESS_GROUP)

        def pump():
            try:
                for raw in self.proc.stdout:
                    if raw.startswith(b'@demo ') and len(raw) < 4 << 20:
                        self.out.put(json.loads(raw[6:]))
            finally:
                self.out.put(None)

        threading.Thread(target=pump, daemon=True).start()
        meta = self.read(50)
        assert meta.get('event') == 'namespace' and re.fullmatch(r'mnt:\[\d+\]', meta['namespace'])
        self.ns = meta['namespace']
        assert self.read(125) == {'event': 'ready'}


def _run():
    assert os.name == 'nt' and __debug__
    seat = _SmokeSeat()
    stage = 'seat_boot'
    try:
        seat.boot()
        stage = 'browser'
        with web(seat, port=0) as url:
            child = sp.run(['node', str(HERE / 'test_live_web_browser.mjs'), url, '--send'], cwd=ROOT, timeout=100)
            if child.returncode:
                raise RuntimeError('browser acceptance failed')
        stage = 'independent_sql'
        assert seat.call({'op': 'smoke_audit'}) == {'ok': True}
    except Exception as exc:
        print('FAIL native web smoke', stage, type(exc).__name__, flush=True)
        return 2
    finally:
        seat.close()
    assert seat.cleaned
    print('PASS independent PostgreSQL readback and disposable seat cleanup; no model or employee runtime', flush=True)
    return 0


if __name__ == '__main__':
    if sys.argv[1:] == ['--bootstrap']:
        _bootstrap()
    elif sys.argv[1:] == ['--guest']:
        _guest()
    elif not sys.argv[1:]:
        sys.exit(_run())
    else:
        sys.exit('unexpected invocation')
