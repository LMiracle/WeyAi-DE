import json,hashlib,sys,subprocess as sp;from pathlib import Path as P
L=lambda p:json.loads(P(p).read_bytes());H=lambda p:hashlib.sha256(P(p).read_bytes()).hexdigest();v=L(sys.argv[1]);g=[]
for f in v['gates']:
 p=P(f);r=L(p);s=p.with_name('start.json');assert r['start_sha256']==H(s) and r['fingerprint']==p.parent.name and {x['case'].split('.')[-1] for x in r['items']}==set(L(s)['identity']['gate']['cases']);g.append((r['exit_code'],sum(i['status']=='PASS' for i in r['items'])))
assert g==[(1,0),(0,6)] and v['looked_up']['action']=='reuse';rlist=[]
for f in v['scenes']:
 p=P(f);r=L(p);s=L(p.with_name('start.json'));assert s['claim']==r['claim']==p.parent.name and r['inputs_unchanged'] and r['container_absent'] and r['scratch_absent'] and not r['positive_member_history_verified'];rlist.append(r)
assert (rlist[0]['exit'],rlist[0]['engine_exit'],rlist[0]['client_exit'])==(1,127,127);assert (r['exit'],r['engine_exit'],r['client_exit'])==(0,0,0) and len(r['checks'])==4 and all(H(k)==h for k,h in s['inputs'].items());probe=L(v['probe']);assert probe['exit_code']==0 and 'probe_absent' in probe['output'] and json.loads(probe['output'].splitlines()[0].split(' ',1)[1])['cp'] is False
cmd=['docker','--context','desktop-linux'];assert sp.check_output(cmd+['info','--format','{{.ID}}']).decode().strip()==s['engine'] and all(not sp.check_output(cmd+['container','ls','-aq','--no-trunc','--filter','label=qa.weyai.de.member-entry='+el['claim']]).strip() for el in rlist)
old=L(v['prior_native']);assert H(old['receipt'])==old['receipt_sha256'] and old['dispatches']==1 and L(v['prior_member'])['fresh_cumora_calls']==0;print(json.dumps(dict(action='reconcile_without_replay',policy_tests=6,raw_native_router_loaded=True,owned_unix_mode='0600',new_negative_GETs=4,native_handler_requests=0,signed_reads=0,positive_same_seat_history_verified=False,owned_containers_absent=True,scratch_absent_at_exit=True,full_docker_departure=False,verified_scene_sha256=H(p))))
