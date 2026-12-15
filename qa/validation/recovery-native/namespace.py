"""Run the pinned recovery namespace fixture; change only the mounted test driver and observer."""
import hashlib
import os
from pathlib import Path
import re
import sys

assert os.getpid()==1 and re.fullmatch('[0-9a-f]{16}',sys.argv[1])
base=Path('qa/validation/recovery/isolated.sh').read_bytes()
assert hashlib.sha256(base).hexdigest()=='072465afe0b70e123098eb650e9dcb1829835435b4167ebd07b465ecedd71b2f'
s=base.decode()
def between(a,b,new):
    global s
    assert s.count(a)==s.count(b)==1
    start=s.index(a); end=s.index(b,start);s=s[:start]+new+s[end:]
s=s.replace('lane=$project/qa/validation/recovery;', 'lane=$project/qa/validation/recovery-native;')
# AF_UNIX sun_path includes '.s.PGSQL.<port>'; the longer lane name would exceed 107 bytes.
s=s.replace('pg,socket,admin','pg,s,admin').replace('$M/socket','$M/s')
assert len((Path.cwd()/'qa/validation/recovery-native'/('ns-'+sys.argv[1])/'s/.s.PGSQL.35432').as_posix().encode())<=107
# No sales data, policy, tool code or answer key in employee's app directory.
between('cp "$src"/{host.ts,http.mjs}', 'export LD_LIBRARY_PATH=',
        'cp "$src"/{host.ts,http.mjs} "$lane"/{human.mjs,device.mjs} "$project/de-client/transport/"{recovery,window}.mjs "$M/test/"\n')
between('rc=0;', 'stage=teardown;',
        'python3 -I -B "$lane/observer.py" "$M" "${asapp[@]}" "$M/node" --import tsx host.ts "$1" >&3\n'
        'unset DATABASE_URL AGENT_RUNTIME_SECRET OPENAI_API_KEY PW\ncd "$project"\n')
os.execv('/bin/bash',['/bin/bash','--noprofile','--norc','-c',s,'recovery-native',sys.argv[1]])
