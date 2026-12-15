import hashlib,json,sys;from pathlib import Path as P
load=lambda p:json.loads(P(p).read_bytes());sha=lambda p:hashlib.sha256(P(p).read_bytes()).hexdigest();x=load(sys.argv[1]);out=[]
for fn in x['historical_gates']+x['final_gates']:
 p=P(fn);r=load(p);s=p.with_name('start.json');assert r['start_sha256']==sha(s) and r['fingerprint']==p.parent.name and len(r['items'])==len(load(s)['identity']['gate']['cases']);out.append((r['exit_code'],r['status'],len(r['items'])))
assert out[0][0]==1 and all(k[0]==0 and k[1]=='PASS' for k in out[1:]); pg=[]
for fn in x['pg_cases']:
 p=P(fn);r=load(p);s=load(p.with_name('start.json'));events=[load(k)['check'] for k in sorted(p.parent.glob('step-*.json'))];assert r['claim']==s['claim']==p.parent.name and r['checks']==r['guest']['checks']==events and r['inputs_unchanged'] and r['guest']['owned_pg_stopped'] and r['guest']['owned_tmpfs_absent'];pg.append([r['exit'],r['guest_exit'],len(events)] )
assert pg==[[1,1,2],[1,1,2],[0,0,8]] and all(sha(k)==v for k,v in s['inputs'].items());assert x['reuse']['action']=='reuse';print(json.dumps(dict(readback='no_test_replay',final_local_cases=sum(q[2] for q in out[2:]),local_gate_counts=[q[2] for q in out[2:]],isolated_pg_outcomes=pg,unchanged_final_inputs=True,full_departure=False,real_native_calls=0,real_docker_calls=0,owned_database_stopped=True,owned_tmpfs_absent=True)))
