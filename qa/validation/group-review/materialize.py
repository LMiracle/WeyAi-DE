"""Populate only the dedicated disposable IM test root before unprivileged execution."""
import json,shutil,sys
from pathlib import Path

def main():
    out=Path(sys.argv[1]).resolve(strict=True);root=Path(__file__).resolve().parents[3]
    assert out.name=='test' and out.parent.parent==Path(__file__).resolve().parent and out.parent.name.startswith('ns-')
    data=out/'tables';data.mkdir()
    for name in ('sales.csv','refunds.csv'):shutil.copyfile(root/'qa/fixtures/sales-week'/name,data/name)
    for name in ('core.mjs','aggregate.mjs'):shutil.copyfile(root/'de-client/tools/weekly-sales'/name,out/name)
    shutil.copyfile(root/'de-client/group/contribution.mjs',out/'contribution.mjs')
    for id in ('A-sales','A-finance'):
        cfg=out/'cfg'/id;cfg.mkdir(parents=True);owner=dict(org_id='A',employee_id=id,instance_id='test-'+id)
        (cfg/'binding.json').write_text(json.dumps(dict(owner,session_id='qa-'+id)))
        (cfg/'grants.json').write_text(json.dumps(dict(owner,revision=1,enabled=True,datasets=['weekly-sales'],week_start='2026-11-30',utc_offset='+08:00')))
if __name__=='__main__':main()
