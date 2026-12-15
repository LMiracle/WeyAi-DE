"""Build reproducible local pilot artifact, never repackage a customer install."""
from pathlib import Path
import hashlib,io,sys,zipfile,json
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'de-server/rc1'))
import payload as base
SOURCES={'tenant_worker.py':'de-client/pilot/worker.py','pilot_policy.py':'de-client/pilot/pilot_policy.py','discussion.py':'de-client/sales/discussion.py',
         'weekly_engine.py':'de-client/weekly-addon/weekly_engine.py',**{n:'de-client/tools/weekly-sales/'+n for n in ('aggregate.mjs','dsh.mjs','core.mjs')},
         **{n:'qa/fixtures/sales-week/'+n for n in ('sales.csv','refunds.csv')}}

versions=('1.0.0','1.0.1')

def change(raw,before,after):
    if raw.count(before)!=1:raise ValueError('PILOT_LAYOUT')
    return raw.replace(before,after)

def build(version='1.0.0'):
    if version not in versions:raise ValueError('UNKNOWN_VERSION')
    data=base.read();data['base_worker.py']=data['tenant_worker.py']
    data.update({name:(ROOT/p).read_bytes() for name,p in SOURCES.items()})
    manifest=json.loads((ROOT/'qa/fixtures/sales-week/manifest.json').read_bytes())
    for name in ('sales.csv','refunds.csv'):
        if hashlib.sha256(data[name]).hexdigest()!=manifest['files'][name]:raise ValueError('FIXTURE_CHANGED')
    data['pilot_broker.py']=(HERE/'pilot_broker.py').read_bytes()
    data['tenant_activation.py']=change(data['tenant_activation.py'],b'    Broker(directory,binding,',
        b'    import pilot_broker\n    pilot_broker.managed(Broker)(directory,binding,')
    if version=='1.0.1':
        raw=change(data['tenant_worker.py'],b"SERVICE_VERSION='1.0.0'",b"SERVICE_VERSION='1.0.1'\n"+(HERE/'ranking.py').read_bytes())
        data['tenant_worker.py']=change(raw,b"call,=proof['calls'];return discussion.render(call,restricted)",
            """call,=proof['calls']
            if not restricted and call.get('view')=='region' and re.search('排名|排序|从高到低',text):return ranked(call)
            return discussion.render(call,restricted)""".encode())
    old=b'    mounts=[]'
    launcher=data['tenant_launch.py']
    if launcher.count(old)!=1:raise ValueError('SERVICE_LAYOUT')
    # Set the mode on this worker's private tmpfs only, not on the host or state mount.
    temp=b"'--tmpfs','/tmp'"
    if launcher.count(temp)!=1:raise ValueError('TMP_LAYOUT')
    launcher=launcher.replace(temp,b"'--perms','1777',"+temp)
    launcher=change(launcher,b"p=root/n;safe_admin(p)",b"p=program/n if root==svc and n=='tenant_worker.py' else root/n;safe_admin(p)")
    data['tenant_launch.py']=launcher.replace(old,b"""    selector=cfg.parent/'program';safe_admin(selector)
    version=selector.read_text();need(version in ('1.0.0','1.0.1'),'PROGRAM')
    program=Path('/opt/weyai-de/pilot-programs')/version;safe_admin(program)
    mods+=('pilot_policy.py','base_worker.py','weekly_engine.py','discussion.py','aggregate.mjs','dsh.mjs','core.mjs')
    mounts=['--ro-bind',str(svc/'engine.py'),'/opt/weyai-de/running/app/engine.py']
    for leaf in ('de-data','de-deployment'):
        path=svc/leaf;safe_admin(path);need(path.is_dir(),'SALES_MOUNT')
        mounts.extend(['--ro-bind',str(path),'/'+leaf])""")
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w') as z:
        for name,raw in sorted(data.items()):z.writestr(zipfile.ZipInfo(name,date_time=(2026,1,1,0,0,0)),raw)
    raw=buf.getvalue();digest=hashlib.sha256(raw).hexdigest()
    archive=ROOT/'dist'/('pilot-v1-'+digest[:16]+'.zip')
    if not archive.exists():
        with archive.open('xb') as f:f.write(raw)
    if archive.read_bytes()!=raw:raise ValueError('OUTPUT_CHANGED')
    return archive,digest,data
if __name__=='__main__':print(build()[1])