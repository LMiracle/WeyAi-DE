"""Dedicated Windows stdio transport for the Career WSL guest."""
import json
import os
import re
import subprocess as sp
import threading

from launch import ROOT, Seat, encoded


class CareerSeat(Seat):
    """Seat's RPC contract and verified per-scope cleanup; no legacy entrypoint."""

    def __init__(self):
        super().__init__()
        self.unit = self.unit.replace('weyai-sales-demo-', 'weyai-career-', 1)

    def boot(self):
        if os.name != 'nt' or not __debug__:
            raise RuntimeError('CAREER_WINDOWS_REQUIRED')
        if self.proc is not None:
            raise RuntimeError('CAREER_ALREADY_BOOTED')
        cmd = self.wsl + [
            '/usr/bin/systemd-run', '--quiet', '--scope', '--unit=' + self.unit,
            '--property=MemorySwapMax=0', '--property=RuntimeMaxSec=2h', '--property=TimeoutStopSec=6s',
            '--', '/usr/bin/unshare', '--mount', '--uts', '--pid', '--fork', '--kill-child',
            '--ipc', '--net', '--mount-proc', '--', '/usr/bin/python3', '-IB', 'demo/career_bootstrap.py',
        ]
        self.proc = sp.Popen(cmd, cwd=ROOT, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL,
                             creationflags=sp.CREATE_NEW_PROCESS_GROUP)

        def pump():
            try:
                while raw := self.proc.stdout.readline((4 << 20) + 1):
                    if len(raw) >= 4 << 20 or not raw.endswith(b'\n'):
                        break
                    if raw.startswith(b'@demo '):
                        frame = json.loads(raw[6:])
                        if type(frame) is not dict:
                            break
                        self.out.put(frame)
            except (OSError, ValueError):
                pass  # EOF fails closed through Seat.read.
            finally:
                self.out.put(None)

        threading.Thread(target=pump, daemon=True).start()
        meta = self.read(60)
        ns = meta.get('namespace')
        if meta.get('event') != 'namespace' or type(ns) is not str or not re.fullmatch(r'mnt:\[\d+\]', ns):
            self.broken = True
            raise RuntimeError('CAREER_NAMESPACE')
        self.ns = ns
        if self.read(140) != {'event': 'ready', 'data': {'phase': 'draft'}}:
            self.broken = True
            raise RuntimeError('CAREER_READY')

    def call(self, obj):
        if obj.get('op') not in ('offboard', 'departure_audit'):
            return super().call(obj)
        with self.lock:
            if self.broken or self.proc.poll() is not None:
                raise RuntimeError('SEAT_STOPPED')
            self.proc.stdin.write(encoded(obj) + b'\n')
            self.proc.stdin.flush()
            return self.read(120)
