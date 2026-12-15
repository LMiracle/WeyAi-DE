"""Reuse the existing private PID 1 recipe, without altering its source."""
import json
import os
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parent.parent
SCOPE = re.compile(r'0::(/system.slice/weyai-onboard-[0-9a-f]{16}\.scope)')


def require_scope():
    if sys.platform != 'linux' or not __debug__ or os.getpid() != 1 or os.geteuid() != 0:
        raise RuntimeError('ONBOARD_PID1')
    scope = SCOPE.fullmatch(Path('/proc/self/cgroup').read_text().strip())
    if not scope:
        raise RuntimeError('ONBOARD_SCOPE')
    if (Path('/sys/fs/cgroup' + scope[1]) / 'memory.swap.max').read_text().strip() != '0':
        raise RuntimeError('ONBOARD_SWAP')


def main():
    require_scope()
    print('@demo ' + json.dumps({'event': 'namespace', 'namespace': os.readlink('/proc/self/ns/mnt')}), flush=True)
    recipe = (ROOT / 'qa/validation/a02-web/namespace.sh').read_text(encoding='utf-8')
    entry = 'qa/validation/a02-web/scenario.py "$1"'
    if recipe.count(entry) != 1:
        raise RuntimeError('ONBOARD_RECIPE')
    os.execv('/bin/bash', ['/bin/bash', '-c', recipe.replace(entry, 'demo/onboard_guest.py'),
                           'onboard-bootstrap', 'accept'])


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError) as exc:
        code = str(exc) if isinstance(exc, RuntimeError) else 'ONBOARD_BOOTSTRAP_IO'
        print('@demo ' + json.dumps({'event': 'failed', 'error': code}), flush=True)
        sys.exit(2)
