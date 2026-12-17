"""Start and stop the loopback admin process independently of the employee host."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import Thread


class Admin:
    def __init__(self, dispatch, *, team=False, member=False):
        self.member=member
        self.team=team
        self.dispatch = dispatch
        self.proc = self.thread = None
        self.url = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.stop()

    def start(self):
        if self.proc is not None:
            if self.proc.poll() is None:
                return self.url
            self.stop()
        env = {k:os.environ[k] for k in ('SystemRoot','WINDIR','TEMP','TMP','LANG') if k in os.environ}
        p = self.proc = subprocess.Popen([sys.executable,'-IB',str(Path(__file__).with_name('admin.py'))]+(['--member'] if self.member else ['--team'] if self.team else []),
                                        stdin=subprocess.PIPE,stdout=subprocess.PIPE,env=env)
        try:
            assert p.stdout is not None
            ready = json.loads(p.stdout.readline(1024))
            self.url = f"http://127.0.0.1:{ready['port']}/#{ready['grant']}"
            self.thread = Thread(target=self._pipe,args=(p,),daemon=True)
            self.thread.start()
            return self.url
        except BaseException:
            self.stop()
            raise

    def _pipe(self, p):
        try:
            for raw in p.stdout:
                try:
                    op,body = json.loads(raw)
                    response = self.dispatch(op,body)
                except Exception as exc:
                    code = str(exc)
                    response = {'error':code if re.fullmatch('[A-Z0-9_]{2,64}',code) else 'CONTROL_UNKNOWN'}
                p.stdin.write(json.dumps(response).encode()+b'\n')
                p.stdin.flush()
        except (BrokenPipeError,OSError):
            return

    def stop(self):
        p = self.proc
        if p is None:
            return
        if p.poll() is None:
            p.terminate()
        p.wait(timeout=5)
        if self.thread is not None:
            self.thread.join(5)
            if self.thread.is_alive():
                raise RuntimeError('OPERATION_PENDING')
        if p.stdin: p.stdin.close()
        if p.stdout: p.stdout.close()
        self.thread = self.proc = self.url = None
