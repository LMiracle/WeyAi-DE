"""Read back the actual retained result; no network, Docker, PostgreSQL, or writes."""
import hashlib
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
R=json.loads((HERE/'native-retirement-seam.json').read_text(encoding='utf8'))

def need(test,name):
    if not test: raise SystemExit(name)

need(R['pin']=='c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b','pin')
need(R['input_bytes_unchanged'] and R['inputs_before']==R['inputs_after'],'source changed during scene')
need(all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h for p,h in R['inputs_after'].items()),'current source drift')
obs=R['observations']
need(len({item.split()[1] for item in obs if item.startswith('@pass ')})==37,'unexpected distinct assertion count')
need([line for line in obs if line.startswith('@fail ')]==['@fail private_native_agent_delete 500'],'wrong first failure')
need(obs[-1]=='@stage native_depart-failed assertion-or-stage','unexpected progress after failure')
need(all(line in obs for line in ('@pass private_native_device_delete 200','@pass revocation_db_exact_and_only_stage ok',
     '@pass native_device_token_invalidated 401','@pass native_roster_hides_revoked_device 200')),'device stage not proved')
need(not any(line.startswith(('@hash history-after','@pass private_native_agent_delete')) for line in obs),'unexpected post-agent evidence')
need(R['exit']==1 and R['container_exit_readback']=='exited 1 false','exit mismatch')
need(R['cleanup']=={'container_absent':True,'scratch_absent':True},'cleanup')
need(sum('start' in c['argv'] and '-a' in c['argv'] for c in R['commands'])==1,'more than one run in fixture receipt')
for p in (HERE/'development').glob('*.json'):
    d=json.loads(p.read_text(encoding='utf8'))
    need(d['exit']==1 and all(d['cleanup'].values()) and not any(x.startswith('@pass private_native_device_delete') for x in d['observations']),p.name)
print(json.dumps({'scope':'isolated native device revocation only; agent retirement not accepted',
                  'verified_device_http':200,'failed_agent_http':500,'scene_exit':1,'passed_assertions':37,'cleanup_verified':True}))
