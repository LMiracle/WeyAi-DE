"""Synthetic, independently bound per-seat projections. Never copy a colleague's amount column."""
from pathlib import Path
import hashlib,json
ROOT=Path(__file__).resolve().parents[3];FIX=ROOT/'qa/fixtures/sales-week'

def app(original):return {**original,**{s:'de-client/group/'+s for s in ('g01-turn.py','g02-device.mjs','cooperation.mjs')},'turn.py':'de-client/group/g02-turn.py'}
def binding(s):return dict(org=s['org'],group=s['group'],contact='A-sales',audience=['A-sales','A-finance','A-backup','A-peer'])
def grants(s):
    scope=dict(org_id=s['org'],employee_id=s['employee'],instance_id=s['instance']);sid='de-'+hashlib.sha256(json.dumps([s['org'],s['employee'],s['group']],separators=(',',':')).encode()).hexdigest()[:24]
    return {'binding.json':dict(scope,session_id=sid),'grants.json':dict(scope,revision=1,enabled=True,datasets=['weekly-sales'],week_start='2026-11-30',utc_offset='+08:00')}
def tables(s):
    sa=(FIX/'sales.csv').read_bytes();rf=(FIX/'refunds.csv').read_bytes();assert s['employee'] in ('A-sales','A-finance')
    if s['employee']=='A-sales':return {'sales.csv':sa,'refunds.csv':rf.splitlines()[0]+b'\n'}
    rows=sa.splitlines();zero=b'\n'.join([rows[0],*[r.rsplit(b',',1)[0]+b',0' for r in rows[1:]]])+b'\n';return {'sales.csv':zero,'refunds.csv':rf}
