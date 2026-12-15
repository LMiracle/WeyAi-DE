import io,zipfile,hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
PINS={'1.0.0': {'version': '1.0.0', 'sha256': 'ed18924df7727e7ac7a23043ef953e0f51e4b49da18d42d9f5953c87c80083b5', 'worker': 'eec1ec8437152ff88b28da8116e6b0534d195fc75c7e66ee3d713a0393051c00'}, '1.0.1': {'version': '1.0.1', 'sha256': 'e80ff45216d188a3ba48bb05553a1e9b0658a3bdcdc1e1a83f964cf342a0a7df', 'worker': '7cd6ab97e19a053ddb0ef42ac39db2960b597b0a80617f20226f745120f9b67d'}}
DIGEST=PINS['1.0.0']['sha256']
ONLINE_PIN={'version': '1.0.0', 'sha256': '622013b0ae200c7e0cc2e7f8029a200b49e1001572e61e36f8ae0bb3961368c7', 'worker': 'c714f0f8ffa1796458b94e8aabc84426d10f2d963f1f301860d88f4b07ec0038'}
ONLINE_RULE='仅限负责人私聊。使用在线 gpt-6.2-sol，当前正文与本场最近四组已确认问答送至 api.weytoken.com，最多四次，可能计费。可对话、写作、分析和改写；不挂载业务表、不调用工具、不运行命令或代发消息。不要输入密钥或客户资料。'

def read_online():
    files=_load(ONLINE_PIN,'pilot-online-')
    if any(k.endswith(('.csv','.mjs')) for k in files):raise ValueError('UNEXPECTED_DATA')
    return files


def read(version='1.0.0'):
    return _load(PINS[version],'pilot-v1-')

def _load(pin,prefix):
    archive=ROOT/'dist'/(prefix+pin['sha256'][:16]+'.zip')
    raw=archive.read_bytes()
    if archive.is_symlink() or hashlib.sha256(raw).hexdigest()!=pin['sha256']:raise ValueError('PILOT_PACKAGE_MISMATCH')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:files={n:z.read(n) for n in z.namelist()}
    if hashlib.sha256(files['tenant_worker.py']).hexdigest()!=pin['worker']:raise ValueError('PROGRAM_MISMATCH')
    return files


def stage(jail,version,files,write):
    root=jail/'opt/weyai-de/pilot-programs';slot=root/version
    root.mkdir(exist_ok=True);root.chmod(0o755)
    if not slot.exists():
        slot.mkdir();slot.chmod(0o755);write(slot/'tenant_worker.py',files['tenant_worker.py'],0o444)
    path=slot/'tenant_worker.py'
    if path.resolve()!=path or path.read_bytes()!=files['tenant_worker.py']:raise ValueError('PROGRAM_MISMATCH')

def install(jail,seat,files,other,write,*,online=False):
    c=seat.cfg;t=c['target'];svc=jail/'usr-fixture/lib/weyai-de/tenant-service'
    stage(jail,'1.0.0',files,write)
    write(seat.registry/'program',b'1.0.0')
    for name,raw in files.items():
        if name.endswith('.csv'):continue
        leaf=svc/name
        if not leaf.exists():write(leaf,raw,0o444)
        if leaf.read_bytes()!=raw:raise ValueError('SERVICE_MISMATCH')
    deploy=svc/'de-deployment';data=svc/'de-data'
    deploy.mkdir();deploy.chmod(0o755)
    if online:
        stamp=dict(target=t,digest=c['digest'],revision=c['revision'],owner='A-backup',room=c['room'],computer=c['computer'])
        write(deploy/'seat.json',json.dumps(stamp,separators=(',',':')).encode(),0o444)
        return
    data.mkdir();data.chmod(0o755)
    for n in ('sales.csv','refunds.csv'):write(data/n,files[n],0o444)
    def dump(name,v):write(deploy/name,json.dumps(v,separators=(',',':')).encode(),0o444)
    sid='de-'+hashlib.sha256(json.dumps([t['tenant'],t['employee'],c['room']],separators=(',',':')).encode()).hexdigest()[:24]
    role=dict(org_id=t['tenant'],employee_id=t['employee'],instance_id=t['instance'])
    dump('binding.json',dict(role,session_id=sid))
    dump('grants.json',dict(role,revision=c['revision'],enabled=True,datasets=['weekly-sales'],week_start='2026-11-30',utc_offset='+08:00'))
    dump('seat.json',dict(target=t,digest=c['digest'],revision=c['revision'],owner='A-backup',room=c['room'],peer='A-peer',other=other,computer=c['computer']))