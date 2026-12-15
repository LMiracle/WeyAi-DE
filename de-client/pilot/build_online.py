"""Build the no-data variant from a verified frozen employee, not the user's trial tree."""
from pathlib import Path
import hashlib,io,sys,zipfile,json
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'de-server/pilot'))
import pilot_bundle as bundle

def replace(text,old,new):
    if text.count(old)!=1:raise ValueError('SOURCE_DRIFT: '+old[:60])
    return text.replace(old,new)

def build():
    files=bundle.read()
    for leaf in ('sales.csv','refunds.csv','dsh.mjs','core.mjs','aggregate.mjs'):del files[leaf]
    launch=files['tenant_launch.py'].decode()
    launch=replace(launch,",'aggregate.mjs','dsh.mjs','core.mjs'",'')
    launch=replace(launch,"('de-data','de-deployment')","('de-deployment',)")
    files['tenant_launch.py']=launch.encode()
    original=files['tenant_worker.py'].decode()
    # Reuse exact identity, original-row verification, quoted reply and lifecycle paths.
    worker=(HERE/'online_worker.py').read_text(encoding='utf8')
    worker+=original[original.index('    def trace('):original.index('    def run_tool(')]
    worker+=original[original.index('    def scan('):]
    files['tenant_worker.py']=worker.encode()
    engine=files['weekly_engine.py'].decode()
    for before,after in [
        ("body.get('tools') == [TOOL]","body.get('tools') in (None, [])"),
        ("for root in (_DEPLOYMENT, _DATA):","for root in (_DEPLOYMENT,):"),
        ("exe, native, system, plugin, addon/'core.mjs', addon/'aggregate.mjs'","exe, native, system"),
        ("},\n                       {'id':'de-sales','name':str(plugin)}]","}]"),
        ("'Local weekly sales'","'Online private text'"),
        ("min(15, deadline-","min(32, deadline-"),
        ("room: str, text: str, history: list)","room: str, text: str, history: list, *, origin: str)"),
        ("room, text, confirmed)","room, text, confirmed, origin)"),
        ("room, text, history):","room, text, history, origin):"),
        ("with _guard(port, x, deadline)","_need(_ident(origin), 'ORIGIN')\n    x.origin=origin\n    with _guard(port, x, deadline)"),
        ("return dict(body, messages=output)","return dict(body, messages=output, origin=self.origin)"),
        ("self.requests == 1 and not _GREETING.fullmatch(self.text.strip())", "False")]:
        engine=replace(engine,before,after)
    files['weekly_engine.py']=engine.encode()
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w') as z:
        for name,raw in sorted(files.items()):
            if name.endswith('.py'):compile(raw,name,'exec')
            item=zipfile.ZipInfo(name,date_time=(2026,1,1,0,0,0));item.create_system=3
            z.writestr(item,raw)
    raw=buf.getvalue();digest=hashlib.sha256(raw).hexdigest()
    archive=ROOT/'dist'/('pilot-online-'+digest[:16]+'.zip')
    if not archive.exists():
        with archive.open('xb') as f:f.write(raw)
    if archive.read_bytes()!=raw:raise ValueError('OUTPUT_CHANGED')
    return dict(version='1.0.0',sha256=digest,worker=hashlib.sha256(files['tenant_worker.py']).hexdigest())
if __name__=='__main__':print(json.dumps(build()))
