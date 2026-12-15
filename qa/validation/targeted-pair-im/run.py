"""Run the pinned A02/G01 temporary Cumora; emit only sanitized test receipts."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess as sp
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / 'release-web'))
from seat_fixture import WSL_ENV, _check_cleanup


def run(mode):
    if os.name != 'nt' or mode not in ('baseline', 'disabled', 'enabled'):
        raise SystemExit('usage on Windows: python -B run.py {baseline|disabled|enabled}')
    unit = f'weyai-targeted-pair-{secrets.token_hex(8)}.scope'
    wsl = [str(Path(os.environ['SystemRoot']) / 'System32/wsl.exe'), '-d', 'Ubuntu-22.04',
           '-u', 'root', '--cd', str(ROOT), '--exec', *WSL_ENV]
    script = (HERE.parent / 'a02-web/namespace.sh').read_text(encoding='utf-8')
    anchor = 'qa/validation/a02-web/scenario.py "$1"'
    if script.count(anchor) != 1:
        raise SystemExit('A02 namespace drift')
    # No private account stores or browser are used. A02 mounts only the pinned
    # Node binary (not its profile) and hides host home/WSL drive mounts.
    script = script.replace(anchor, f'qa/validation/targeted-pair-im/scenario.py {mode}')
    script = script.replace('umask 077\nexec', 'umask 077\nprintf "@namespace %s\\n" "$(readlink /proc/self/ns/mnt)"\nexec')
    cmd = [*wsl, '/usr/bin/systemd-run', '--quiet', '--scope', '--unit=' + unit,
           '--property=MemorySwapMax=0', '--property=RuntimeMaxSec=165s', '--property=TimeoutStopSec=5s',
           '--', '/usr/bin/unshare', '--mount', '--uts', '--pid', '--fork', '--kill-child',
           '--ipc', '--net', '--mount-proc', '--', '/bin/bash', '-s', '--', 'accept']
    namespace = ''
    receipt = {'mode': mode, 'pin': 'c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b'}
    try:
        proc = sp.run(cmd, input=script.encode(), cwd=ROOT, capture_output=True, timeout=185)
        receipt['exit'] = proc.returncode
        for line in proc.stdout.decode('ascii', errors='replace').splitlines():
            if re.fullmatch(r'@namespace mnt:\[\d+\]', line):
                namespace = line.split()[1]
            elif re.fullmatch(r'@(check|fail) [a-z0-9_]{1,65}( (?:[0-9]{3}|true|false)(?:,[0-9]{3})?)?', line):
                receipt.setdefault('checks', []).append(line)
        if not receipt.get('checks'):
            receipt['shell_stages'] = [s for s in proc.stderr.decode(errors='replace').splitlines()
                                       if re.fullmatch(r'a02-namespace line=\d+ exit=\d+', s)]
    finally:
        _check_cleanup(wsl, unit, namespace)
        receipt['cleanup_verified'] = bool(namespace)
    if mode != 'baseline':
        for path in ('de-im/patches/employee-targeted-pair.patch', 'de-im/migrations/employee-targeted-pair.sql'):
            receipt[Path(path).suffix[1:] + '_sha256'] = hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
    receipt['runner_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    receipt['scenario_sha256'] = hashlib.sha256((HERE / 'scenario.py').read_bytes()).hexdigest()
    print(json.dumps(receipt, sort_keys=True))
    return 0 if receipt.get('exit') == 0 and namespace and '@check complete' in receipt.get('checks', []) else 1


if __name__ == '__main__':
    sys.exit(run(sys.argv[1] if len(sys.argv) == 2 else ''))
