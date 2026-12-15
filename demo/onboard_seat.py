"""Windows stdio transport for one dedicated WSL onboarding seat."""
import os
import re
import subprocess as sp
import threading
import json

from launch import ROOT, Seat


class OnboardSeat(Seat):
    """Use Seat's RPC, deadlines and verified per-scope cleanup unchanged."""

    def __init__(self):
        super().__init__()
        self.unit = self.unit.replace('weyai-sales-demo-', 'weyai-onboard-', 1)

    def boot(self):
        if os.name != 'nt' or not __debug__:
            raise RuntimeError('ONBOARD_WINDOWS_REQUIRED')
        if self.proc is not None:
            raise RuntimeError('ONBOARD_ALREADY_BOOTED')
        # Seat pins the existing Ubuntu-22.04 WSL registration; no fallback.
        cmd = self.wsl + [
            '/usr/bin/systemd-run', '--quiet', '--scope', '--unit=' + self.unit,
            '--property=MemorySwapMax=0', '--property=RuntimeMaxSec=2h', '--property=TimeoutStopSec=6s',
            '--', '/usr/bin/unshare', '--mount', '--uts', '--pid', '--fork', '--kill-child',
            '--ipc', '--net', '--mount-proc', '--', '/usr/bin/python3', '-IB', 'demo/onboard_bootstrap.py',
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
                pass  # Seat.read sees EOF and fails closed.
            finally:
                self.out.put(None)

        threading.Thread(target=pump, daemon=True).start()
        meta = self.read(60)
        namespace = meta.get('namespace')
        if meta.get('event') != 'namespace' or type(namespace) is not str or not re.fullmatch(r'mnt:\[\d+\]', namespace):
            self.broken = True
            raise RuntimeError('ONBOARD_NAMESPACE')
        self.ns = namespace
        if self.read(140) != {'event': 'ready', 'data': {'phase': 'draft'}}:
            self.broken = True
            raise RuntimeError('ONBOARD_READY')
