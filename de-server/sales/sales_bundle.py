import io,zipfile,hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
DIGEST='669f5ccff7709347e4b08320ab0062d5d2edee6440c360d6a8524649a742b656'
ARCHIVE=ROOT/'dist'/('sales-v01-'+DIGEST[:16]+'.zip')

def read():
    raw=ARCHIVE.read_bytes()
    if ARCHIVE.is_symlink() or hashlib.sha256(raw).hexdigest()!=DIGEST:raise ValueError('SALES_PACKAGE_MISMATCH')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:return {n:z.read(n) for n in z.namelist()}

def install(jail,seat,files,other,write):
    c=seat.cfg;t=c['target'];svc=jail/'usr-fixture/lib/weyai-de/tenant-service'
    for name,raw in files.items():
        if name.endswith('.csv'):continue
        leaf=svc/name
        if not leaf.exists():write(leaf,raw,0o444)
        if leaf.read_bytes()!=raw:raise ValueError('SERVICE_MISMATCH')
    deploy=svc/'de-deployment';data=svc/'de-data'
    for d in (deploy,data):d.mkdir();d.chmod(0o755)
    for n in ('sales.csv','refunds.csv'):write(data/n,files[n],0o444)
    def dump(name,v):write(deploy/name,json.dumps(v,separators=(',',':')).encode(),0o444)
    sid='de-'+hashlib.sha256(json.dumps([t['tenant'],t['employee'],c['room']],separators=(',',':')).encode()).hexdigest()[:24]
    role=dict(org_id=t['tenant'],employee_id=t['employee'],instance_id=t['instance'])
    dump('binding.json',dict(role,session_id=sid))
    dump('grants.json',dict(role,revision=c['revision'],enabled=True,datasets=['weekly-sales'],week_start='2026-11-30',utc_offset='+08:00'))
    dump('seat.json',dict(target=t,digest=c['digest'],revision=c['revision'],owner='A-backup',room=c['room'],peer='A-peer',other=other,computer=c['computer']))
