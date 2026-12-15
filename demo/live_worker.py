"""Trusted supervisor of the independently approved live employee layer.

Only lifecycle and safe proof counters traverse the worker pipe. The native
employee reads original questions and writes quoted replies itself.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import socket
import subprocess as sp
import sys
import threading
import time

import worker_host as offline

OWNER = 'A-backup'
MODE = 'live-model'
MODEL = 'gpt-6.2-sol'
LAYER = Path('/opt/weyai-de/live-chat')
WORKER_MOUNT = '/de-live'
ENTRY = WORKER_MOUNT + '/live_employee.py'
MODEL_BASE = re.compile(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})/v1')
SHA = re.compile(r'[0-9a-f]{64}')
CALL_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}')
need = offline.need


def matches(pattern, value):
    return type(value) is str and bool(pattern.fullmatch(value))


def command(slot, layer):
    args = offline.command(slot)
    cut = args.index('--')
    need(args[-1] == offline.EMPLOYEE, 'LEGACY_LAUNCH_CONTRACT')
    return [*args[:cut], '--ro-bind', str(layer), WORKER_MOUNT, *args[cut:-1], ENTRY]


class Status(offline.Status):
    def __init__(self, proc, computer):
        super().__init__(proc, computer)
        self.turns = self.failures = 0

    def accept(self, msg):
        name = msg.get('event')
        if name == 'ready':
            need(not self.ready and msg == dict(event='ready', computer=self.computer, mode=MODE), 'EMPLOYEE_READY_FRAME')
            self.ready = True
            self.last = time.monotonic()
            self.started.set()
        elif name == 'turn' and set(msg) == {'event', 'outcome', 'model_requests'}:
            kind, calls = msg['outcome'], msg['model_requests']
            need(self.ready and type(calls) is int and ((kind == 'answered' and calls in (1, 2)) or
                 (kind == 'access_denied' and calls == 2) or (kind == 'unavailable' and calls == 0)), 'EMPLOYEE_TURN_FRAME')
            self.turns += 1
            self.failures += kind != 'answered'
        elif name == 'tool' and set(msg) == {'event', 'call_id', 'result_sha256', 'reply_sha256', 'view'}:
            need(self.ready and matches(CALL_ID, msg['call_id']) and msg['view'] in ('total', 'region') and
                 all(matches(SHA, msg[k]) for k in ('result_sha256', 'reply_sha256')), 'EMPLOYEE_TOOL_FRAME')
            self.tool_calls += 1
            self.recent_calls = (self.recent_calls + [dict(msg)])[-16:]
        elif (name == 'pulse' and set(msg) == {'event'}) or (name == 'stopped' and set(msg) == {'event', 'code'}):
            super().accept(msg)
        else:
            raise RuntimeError('EMPLOYEE_FRAME')

    def snapshot(self):
        with self.lock:
            online = bool(self.ready and self.proc.poll() is None and time.monotonic() - self.last <= 90)
            result = dict(online=online, mode=MODE, model=MODEL, device=self.computer, tool_calls=self.tool_calls,
                          turns=self.turns, failures=self.failures, calls=[dict(m) for m in self.recent_calls])
            if self.error:
                result['error'] = self.error
            return result


@contextmanager
def serve(im, owner, slot, release, model_base):
    """Use the old installed slot plus a separately approved installed live layer.

    `release` is delivery.install's release digest, not the live layer digest.
    The loopback relay serves deployment-chat at `/v1/chat/completions` and is
    responsible for authorizing each outbound request and enforcing its budget.
    """
    need(sys.platform == 'linux' and os.getpid() == 1 and os.geteuid() == 0 and
         socket.gethostname() == 'A-test-linux' and {n for _, n in socket.if_nameindex()} == {'lo'}, 'PRIVATE_SEAT_REQUIRED')
    need(owner == OWNER and matches(SHA, release), 'LIVE_OWNER_SCOPE')
    port = im.port
    relay = MODEL_BASE.fullmatch(model_base) if type(model_base) is str else None
    need(type(port) is int and 0 < port <= 65535 and relay and int(relay[1]) <= 65535 and int(relay[1]) != port,
         'LIVE_LOOPBACK_ENDPOINT')
    from delivery import check
    from live_release import verify_live

    slot = Path(slot)
    info = verify_live(slot, release)
    layer, live_digest, entry_sha = info['layer'], info['release'], info['entry_sha256']
    need(layer == LAYER and Path(__file__).resolve() == layer/'live_worker.py' and info['model'] == MODEL and
         matches(SHA, live_digest) and live_digest != release and matches(SHA, entry_sha), 'LIVE_APPROVED_LAYER')
    receipt = check(slot, release)
    target = receipt['actual_install']['target']
    room, requester = im.rooms[owner], im.rooms['A-requester']
    need(receipt['owner'] == owner and receipt['room'] == room and receipt['requester_room'] == requester and
         matches(offline.ID, room) and matches(offline.ID, requester) and requester != room and
         target['tenant'] == 'A' and target['employee'] == 'A-sales' and target['host'] == socket.gethostname() and
         matches(SHA, receipt['employee_sha256']), 'LIVE_OWNER_SCOPE')
    offline.startup_probe(slot)
    with offline.device(im, target) as (computer, credential):
        with sp.Popen(command(slot, layer), stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE, env=offline.ENV,
                      umask=0o022, bufsize=0, start_new_session=True) as proc:
            status = Status(proc, computer)
            reader = threading.Thread(target=status.pump, daemon=True)
            reader.start()
            try:
                boot = dict(release=release, live_release=live_digest, entry_sha256=entry_sha,
                            legacy_sha256=receipt['employee_sha256'], computer=computer, device_token=credential,
                            im_base=f'http://127.0.0.1:{port}', model_base=model_base, requester_room=requester)
                # A single bounded atomic pipe write; neither the boot frame nor credentials become worker args.
                frame = json.dumps(boot, separators=(',', ':')).encode() + b'\n'
                need(len(frame) <= 4096 and proc.stdin.write(frame) == len(frame), 'LIVE_BOOT_WRITE')
                proc.stdin.close()
                del boot, frame
                need(status.started.wait(35), 'EMPLOYEE_READY_TIMEOUT')
                current = status.snapshot()
                need(current['online'], current.get('error', 'EMPLOYEE_OFFLINE'))
                yield status.snapshot
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(5)
                    except sp.TimeoutExpired:
                        proc.kill()
                        proc.wait(5)
                reader.join(5)
                need(not reader.is_alive(), 'EMPLOYEE_CLEANUP')
