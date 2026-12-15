"""Reproducible private trial bundles, partition data BEFORE archiving each role."""
from pathlib import Path
import hashlib,io,sys,zipfile,json
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'de-server/rc1'))
import payload as base
sys.path.insert(0,str(HERE))
from team_policy import ROLES


def build(emp):
    data=base.read()
    data['base_worker.py']=data['tenant_worker.py']
    data['tenant_worker.py']=(HERE/'worker.py').read_bytes()
    data['team_policy.py']=(HERE/'team_policy.py').read_bytes()
    data['weekly_engine.py']=(ROOT/'de-client/weekly-addon/weekly_engine.py').read_bytes()
    for name in ('core.mjs','aggregate.mjs','dsh.mjs'):
        data[name]=(ROOT/'de-client/tools/weekly-sales'/name).read_bytes()
    before=b"!['total','region'].includes(args.view)"
    if data['core.mjs'].count(before)!=1:raise ValueError('TOOL_TEMPLATE')
    data['core.mjs']=data['core.mjs'].replace(before,b"args.view!=='total'")
    data['role.json']=json.dumps(dict(employee=emp,metric=ROLES[emp][1],view='total'),sort_keys=True).encode()
    fixture=ROOT/'qa/fixtures/sales-week'
    manifest=json.loads((fixture/'manifest.json').read_bytes())
    for name in ('sales.csv','refunds.csv'):
        raw=(fixture/name).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=manifest['files'][name]:raise ValueError('FIXTURE_CHANGED')
        data[name]=raw
    if emp=='A-sales':data['refunds.csv']=data['refunds.csv'].splitlines()[0]+b'\n'
    else:
        # No sales history for finance. Only synthetic order references required for refund validation.
        orders=sorted({r.split(b',')[1] for r in data['refunds.csv'].splitlines()[1:]})
        data['sales.csv']=b'order,sold_at,region,cny\n'+b''.join(o+',2026-11-29T00:00:00+08:00,华东,0\n'.encode() for o in orders)
    old=b'    mounts=[]'
    launcher=data['tenant_launch.py']
    if launcher.count(old)!=1:raise ValueError('SERVICE_LAYOUT')
    data['tenant_launch.py']=launcher.replace(old,b"""    mods+=('base_worker.py','weekly_engine.py','team_policy.py','role.json','aggregate.mjs','dsh.mjs','core.mjs')
    mounts=['--ro-bind',str(svc/'engine.py'),'/opt/weyai-de/running/app/engine.py']
    for leaf in ('de-data','de-deployment'):
        path=svc/leaf;safe_admin(path);need(path.is_dir(),'TEAM_MOUNT')
        mounts.extend(['--ro-bind',str(path),'/'+leaf])""")
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w') as z:
        for name,raw in sorted(data.items()):z.writestr(zipfile.ZipInfo(name,date_time=(2026,1,1,0,0,0)),raw)
    raw=buf.getvalue();digest=hashlib.sha256(raw).hexdigest()
    archive=ROOT/'dist'/('team-v02-'+emp+'-'+digest[:16]+'.zip')
    if not archive.exists():
        with archive.open('xb') as f:f.write(raw)
    if archive.read_bytes()!=raw:raise ValueError('OUTPUT_CHANGED')
    return digest

if __name__=='__main__':
    print(json.dumps({e:build(e) for e in ROLES},sort_keys=True))
