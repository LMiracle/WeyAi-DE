"""Build reproducible local pilot artifact, never repackage a customer install."""
from pathlib import Path
import hashlib,io,sys,zipfile,json
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'de-server/rc1'))
import payload as base
SOURCES={'tenant_worker.py':'de-client/sales/worker.py','discussion.py':'de-client/sales/discussion.py',
         'weekly_engine.py':'de-client/weekly-addon/weekly_engine.py',**{n:'de-client/tools/weekly-sales/'+n for n in ('aggregate.mjs','dsh.mjs','core.mjs')},
         **{n:'qa/fixtures/sales-week/'+n for n in ('sales.csv','refunds.csv')}}

def build():
    data=base.read();data['base_worker.py']=data['tenant_worker.py']
    data.update({name:(ROOT/p).read_bytes() for name,p in SOURCES.items()})
    manifest=json.loads((ROOT/'qa/fixtures/sales-week/manifest.json').read_bytes())
    for name in ('sales.csv','refunds.csv'):
        if hashlib.sha256(data[name]).hexdigest()!=manifest['files'][name]:raise ValueError('FIXTURE_CHANGED')
    old=b'    mounts=[]'
    launcher=data['tenant_launch.py']
    if launcher.count(old)!=1:raise ValueError('SERVICE_LAYOUT')
    data['tenant_launch.py']=launcher.replace(old,b"""    mods+=('base_worker.py','weekly_engine.py','discussion.py','aggregate.mjs','dsh.mjs','core.mjs')
    mounts=['--ro-bind',str(svc/'engine.py'),'/opt/weyai-de/running/app/engine.py']
    for leaf in ('de-data','de-deployment'):
        path=svc/leaf;safe_admin(path);need(path.is_dir(),'SALES_MOUNT')
        mounts.extend(['--ro-bind',str(path),'/'+leaf])""")
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w') as z:
        for name,raw in sorted(data.items()):z.writestr(zipfile.ZipInfo(name,date_time=(2026,1,1,0,0,0)),raw)
    raw=buf.getvalue();digest=hashlib.sha256(raw).hexdigest()
    archive=ROOT/'dist'/('sales-v01-'+digest[:16]+'.zip')
    if not archive.exists():
        with archive.open('xb') as f:f.write(raw)
    if archive.read_bytes()!=raw:raise ValueError('OUTPUT_CHANGED')
    print(digest,len(data),len(raw))
if __name__=='__main__':build()
