"""Per-role trusted bytes. An installed signed profile names exactly one artifact."""
import io,zipfile,hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
PINS={'A-finance': '6305c35dcbabccc448e58eeef24d69e6d392ec6d362ef9c0402f7a33ce93223e', 'A-sales': 'a68a1d69c2bbcfe3fd153a497f7a26f8ee55bcad94d263124b916491613f5466'}
HOSTS={'A-sales':'A-sales-linux','A-finance':'A-finance-linux'}
TITLE='销售与财务协作'
OWNER='A-backup'


def draft(emp,group):
    role,metric={'A-sales':('销售','销售额'),'A-finance':('财务','退款额')}[emp]
    return dict(name=role+'数字员工',owner=OWNER,host=HOSTS[emp],groups=[group],skills=[],plugins=[],
                soul='你是企业的'+role+'员工。',agent='只处理明确交给本岗位的本周汇总。',memory='',
                rules=f'仅在本场授权工作群只读本周{metric}总计；不提供明细、跨岗数据、附件或私聊内容。\n岗位包 SHA-256：{PINS[emp]}')


def allowed(emp,p,group):
    if emp not in PINS or not group:return False
    expected=draft(emp,group)
    return all(p.get(k)==expected[k] for k in ('rules','owner','host','groups','skills','plugins'))


def read(emp):
    digest=PINS[emp];archive=ROOT/'dist'/('team-v02-'+emp+'-'+digest[:16]+'.zip')
    raw=archive.read_bytes()
    if archive.is_symlink() or hashlib.sha256(raw).hexdigest()!=digest:raise ValueError('PACKAGE_CHANGED')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if len(z.namelist())!=len(set(z.namelist())) or any('/' in n or '\\' in n or n.startswith('.') for n in z.namelist()):raise ValueError('PACKAGE_NAMES')
        files={n:z.read(n) for n in z.namelist()}
    if json.loads(files['role.json'])['employee']!=emp:raise ValueError('WRONG_ROLE')
    return files


def install(jail,seat,files,group,write):
    c=seat.cfg;t=c['target'];emp=t['employee'];svc=jail/'usr-fixture/lib/weyai-de/tenant-service'
    leaf=seat.slot/c['digest']/'onboarding-config.json'
    cfg=json.loads(leaf.read_bytes())
    if (hashlib.sha256(leaf.read_bytes()).hexdigest()!=c['digest'] or cfg['employee']!=emp or
        not allowed(emp,cfg['profile'],group) or files!=read(emp)):raise ValueError('SIGNED_PACKAGE_MISMATCH')
    for name,raw in files.items():
        if name.endswith('.csv'):continue
        leaf=svc/name
        if not leaf.exists():write(leaf,raw,0o444)
        if leaf.read_bytes()!=raw:raise ValueError('SERVICE_MISMATCH')
    deploy=svc/'de-deployment';data=svc/'de-data'
    for d in (deploy,data):d.mkdir();d.chmod(0o755)
    for n in ('sales.csv','refunds.csv'):write(data/n,files[n],0o444)
    def dump(name,v):write(deploy/name,json.dumps(v,separators=(',',':')).encode(),0o444)
    sid='de-'+hashlib.sha256(json.dumps([t['tenant'],t['employee'],group],separators=(',',':')).encode()).hexdigest()[:24]
    role=dict(org_id=t['tenant'],employee_id=t['employee'],instance_id=t['instance'])
    dump('binding.json',dict(role,session_id=sid))
    dump('grants.json',dict(role,revision=c['revision'],enabled=True,datasets=['weekly-sales'],week_start='2026-11-30',utc_offset='+08:00'))
    dump('seat.json',dict(target=t,digest=c['digest'],revision=c['revision'],owner='A-backup',room=c['room'],group=group,computer=c['computer']))