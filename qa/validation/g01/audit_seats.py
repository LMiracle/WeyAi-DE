"""Post-run check using only the receipt, projection contract and frozen target archives."""
import hashlib,json,re,sys,zipfile
from pathlib import Path
H=Path(__file__).resolve().parent;ROOT=H.parents[2]

def canonical(o):return hashlib.sha256(json.dumps(o,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def audit(r):
    assert __debug__ and r['cleanup_verified'] and r['sources_unchanged'] and r['exit']==0
    v=r['result'];s,f=(v['seats'][k] for k in ('A-sales','A-finance'));inputs=r['sources']; assert s['uid']!=f['uid'] and min(s['uid'],f['uid'])>0 and s['instance']!=f['instance'] and s['computer']!=f['computer']
    assert s['namespaces']['net']==f['namespaces']['net'] and all(s['namespaces'][k]!=f['namespaces'][k] for k in ('pid','mnt'))
    assert s['weekly_grant']=='absent' and f['weekly_grant']=='synthetic-finance-group-only'
    prefix='/opt/weyai-de/running/'
    common={k:h for k,h in s['readback_sha256'].items() if k.startswith(prefix)};assert len(common)==4 and common=={k:h for k,h in f['readback_sha256'].items() if k.startswith(prefix)}
    for emp,seat in v['seats'].items():
        assert seat['employee']==emp and seat['computer']==v['devices'][emp] and seat['origin_sales_release_sha256']==v['base_release']; hashes=seat['readback_sha256']; assert hashes==seat['source_sha256'] and all(re.fullmatch('[0-9a-f]{64}',h) for h in hashes.values()); cfg=v['configs'][emp];assert hashes['/cfg/seat.json']==canonical(cfg) and cfg['group']==v['group'] and cfg['employee']==emp
        for src,dest in [('de-client/group/g01-device.mjs','g01-device.mjs'),('de-client/group/addressing.mjs','addressing.mjs'),('de-client/group/g01-turn.py','turn.py'),('de-client/weekly-addon/weekly_engine.py','weekly_engine.py'),*[(f'de-client/tools/weekly-sales/{n}',n) for n in ('dsh.mjs','core.mjs','aggregate.mjs')]]:assert inputs[src]==hashes['/app/'+dest]
        extra={k for k in hashes if k.startswith(('/de-data/','/de-deployment/'))}
        if emp=='A-sales':assert not extra and cfg['dm']==v['dm']
        else:
            assert cfg['dm'] is None and extra=={'/de-data/sales.csv','/de-data/refunds.csv','/de-deployment/binding.json','/de-deployment/grants.json'}
            for k in ('sales.csv','refunds.csv'):assert hashes['/de-data/'+k]==inputs['qa/fixtures/sales-week/'+k]
            scope=dict(org_id=cfg['org'],employee_id=emp,instance_id=cfg['instance']);assert hashes['/de-deployment/binding.json']==canonical(dict(scope,session_id='de-'+canonical([cfg['org'],emp,cfg['group']])[:24]));assert hashes['/de-deployment/grants.json']==canonical(dict(scope,revision=1,enabled=True,datasets=['weekly-sales'],week_start='2026-11-30',utc_offset='+08:00'))
    packages=[('active/','verify13-bundle-20261208T145408Z-2b6a14/artifact/candidate.zip','runtime_archive'),('app/','verify13-installed-211004c2b9c85815/layer/employee.zip','employee_archive')]
    for sub,rel,key in packages:
        archive=ROOT/'qa/evidence'/rel
        with archive.open('rb') as stream: assert hashlib.file_digest(stream,'sha256').hexdigest()==v[key]
        with zipfile.ZipFile(archive) as z:
            entries={p.removeprefix(prefix+sub):h for p,h in common.items() if p.startswith(prefix+sub)};assert len(entries)==(3 if sub=='active/' else 1)
            for name,h in entries.items():
                assert z.namelist().count(name)==1
                with z.open(name) as stream:assert hashlib.file_digest(stream,'sha256').hexdigest()==h
    return {'seats':len(v['seats']),'shared_installed_leaves':len(common),'distinct_uids':True,'finance_only_grant':True,'formal_finance_release':False}
if __name__=='__main__':print(json.dumps(audit(json.loads(Path(sys.argv[1]).read_bytes()))))
