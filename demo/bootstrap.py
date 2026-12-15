"""Load the project's existing sandbox recipe inside the newly created namespace.
Keep stdin available for a human-driven session instead of using it for a shell script.
"""
import os
from pathlib import Path
import re
root=Path(__file__).resolve().parent.parent
assert __debug__ and os.getpid()==1 and os.geteuid()==0
assert re.fullmatch(r'0::/system.slice/weyai-sales-demo-[0-9a-f]{16}\.scope',Path('/proc/self/cgroup').read_text().strip())
recipe=(root/'qa/validation/a02-web/namespace.sh').read_text(encoding='utf-8');old='qa/validation/a02-web/scenario.py "$1"'
assert recipe.count(old)==1
import sys
entries = {(): 'demo/seat.py', ('--native-live',): 'demo/live_seat.py'}
entry = entries[tuple(sys.argv[1:])]
os.execv('/bin/bash',['/bin/bash','-c',recipe.replace(old,entry),'demo-bootstrap','accept'])
