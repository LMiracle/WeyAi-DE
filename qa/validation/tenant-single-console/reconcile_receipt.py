"""Read and reconcile a preserved scene (never opens a service or resends)."""
import json
from pathlib import Path
import re
import sys

from run import reconcile

if __name__=='__main__':
    if len(sys.argv)!=2 or not re.fullmatch('[a-f0-9]{16}',sys.argv[1]):
        raise SystemExit('usage: python -B qa/validation/tenant-single-console/reconcile_receipt.py RUN_ID')
    file=Path(__file__).with_name('evidence')/sys.argv[1]/'receipt.json'
    data=json.loads(file.read_bytes())
    original=data['verified'].copy()
    data['verified']={}
    reconcile(data)
    if original != data['verified'] or not data['verified']:
        raise SystemExit('retained receipt cannot be reconciled')
    print(json.dumps(dict(receipt=file.as_posix(), original_exit=data['exit'], full_pass=data['full_pass'],
                          first_unpassed=data['first_unpassed'], verified=data['verified'],cleanup=data['cleanup'])))
