"""Reconcile original exits and native outcomes; never starts a fixture, contacts an API, or issues SQL."""
import hashlib,json,re
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
def need(value,why):
    if not value:raise ValueError(why)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def get(name):
    p=HERE/name;r=json.loads(p.read_bytes());need(r['input_bytes_unchanged'] and r['inputs_before']==r['inputs_after'],'input drift at run');need(r['cleanup']=={'container_absent':True,'scratch_absent':True},'teardown');need(r['container_exit_readback']==f"exited {r['exit']} false",'actual exit');o=r['observations'];passes=[x.split()[1] for x in o if x.startswith('@pass ')];need(len(passes)==len(set(passes)),'duplicate case');
    if 'claim' in r:
        c=json.loads((HERE/'rotation-review/claims'/(r['claim']+'.json')).read_bytes());need(c['report']==name and c['inputs']==r['inputs_before'],'unbound claim')
    return r,o,dict(receipt=p.relative_to(ROOT).as_posix(),sha256=sha(p),original_exit=r['exit'],reached_passes=len(passes))
def main():
    old,oo,first=get('native-retirement-seam.json');a,x,business=get('native-rotation-v2.json');f,y,failed=get('native-fence-loss-only.json');l,z,loss=get('native-fence-loss-node.json')
    need([i['original_exit'] for i in (first,business,failed,loss)]==[1,1,1,0],'exits');need('@fail private_native_agent_delete 500' in oo,'original business failure');need(x.count('@stage device_mutation_armed 0')==x.count('@stage agent_mutation_armed 0')==1,'once');
    required={'private_native_device_delete':'200','native_device_token_invalidated':'401','private_native_agent_delete':'200','tombstone_outbox_and_assignment_readback':'ok','native_trigger_exact_successor_and_final_row':'ok','target_runtime_valid_before_arm':'ok','old_target_jwt_rejected':'403','original_generation_cannot_be_restored':'55000','native_history_author_bound':'ok','employee_quoted_original':'200','original_history_native_and_sql_unchanged':'200','departed_dm_hidden_from_owner_index':'200','sibling_runtime_valid_before_arm':'ok','sibling_runtime_still_works':'ok','writer_cannot_set_assignment':'42501'}
    need(all(x.count('@pass '+k+' '+v)==1 for k,v in required.items()) and x[-1]=='@stage native_depart-failed EPERM','native evidence');hs={s.split()[1]:s.split()[2] for s in x if s.startswith('@hash ')};need(all(re.fullmatch('[0-9a-f]{64}',hs[k]) for k in ('history-before','native-core-before')) and hs['history-before']==hs['history-after'] and hs['native-core-before']==hs['native-core-after'],'history evidence');need(all(not any(s.startswith('@stage '+k+'_mutation_armed') for s in w) for k in ('device','agent') for w in (y,z)),'loss gate mutated');need(z[-1]=='@stage complete 0' and all(s in z for s in ('@pass private_listener_gone ok','@pass lease_survives_loss_of_private_process 55000','@pass no_native_retirement_attempt ok','@pass sibling_still_authorized_after_private_process_loss ok')),'loss evidence');
    for p,h in a['inputs_before'].items():
        if p.endswith(('isolation.sql','native-retirement.ts','compose.py','0008-agent-provider-profile.ts','authorization.ts','guard.sql')):need(sha(ROOT/p)==h,'current retirement source drift: '+p)
    print(json.dumps(dict(action='offline_readback_no_replay',baseline=first,rotation=business,loss_launcher_failure=failed,independent_loss_gate=loss,native_route_scope='isolated real Cumora + PostgreSQL, single seat and direct DM. No DE-Server/DSH stop/helper/volume cleanup in this run.',checks=required,history_and_storage=hs,full_docker_departure_accepted=False),ensure_ascii=False))
if __name__=='__main__':main()
