# QA-only reader barrier, reached after the real collector pins its read transaction.
from pathlib import Path
import json,sys
sys.path.insert(0,'/svc');import followup_snapshot as cap
original=cap._project

def hold(db,binding):
    assert db.in_transaction and db.execute('PRAGMA query_only').fetchone()==(1,);print(json.dumps({'barrier':'snapshot_pinned','visible':db.execute('SELECT count(*) FROM followups').fetchone()[0]}),flush=True);assert sys.stdin.buffer.readline(32)==b'release\n';return original(db,binding)
cap._project=hold
req=json.loads(sys.stdin.buffer.readline(4097));assert cap.os.getuid()==61124 and cap.os.statvfs('/followup-work').f_flag&cap.os.ST_RDONLY and not Path('/registry').exists();cap.os.umask(0o077);print(json.dumps(cap.collect(Path('/followup-work'),Path('/snapshot-output'),req)),flush=True)
