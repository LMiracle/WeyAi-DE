"""Disposable WSL data-only release: signed operator CLI, real target and Node decision."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from contextlib import closing
import json,os,re,sqlite3,subprocess as sp,sys,time,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];sys.path.insert(0,str(QA/'tenant-runtime'));import scenario as rt
w=rt.w;need=rt.need

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[a-f0-9]{16}',nonce),'ENTRY');rt.seats.preflight();print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);cg='/system.slice/weyai-tenant-runtime-'+nonce+'.scope';need(Path('/proc/self/cgroup').read_text().strip()=='0::'+cg and Path('/sys/fs/cgroup'+cg,'memory.swap.max').read_text().strip()=='0','SCOPE');rt.mark('signed_base')
    with TemporaryDirectory(prefix='route-attachment-',dir='/tmp') as temp:
        root=Path(temp);files=rt.Profile(nonce).fields|dict(groups=['desk']);slot,reg=rt.install_profile(root,SimpleNamespace(fields=files));org=rt.TENANT;emp=rt.EMPLOYEE;actor='local-operator';b=reg|dict(computer='device-qa',assignment='placement-qa');room='desk';node=rt.seats.NODE
        from employees import Employees
        from tenant_delivery import Delivery
        from runtime_gate import RuntimeGate
        from group_routing import GroupRouting
        dbpath=root/'control.sqlite';s=Employees(dbpath);s.grant(org,actor,'admin');RuntimeGate(Delivery(s)).register(actor,org,emp,reg['digest'],b['computer'],'some-dm','http://127.0.0.1:18181');r=GroupRouting(s);policy=dict(mode='mentions_and_aliases',employees=[dict(id=emp,aliases=['销售'])],contactId=emp);env=w.ENV|{'PATH':str(node.parent)+':'+w.ENV['PATH']}
        # Both CLI operations are current product entrypoints; all signer material remains outside the seat.
        def sign(rev,pol):
            r.save(actor,org,room,dict(revision=rev-1,policy=pol));f=r.freeze(actor,org,room,dict(revision=rev));ref=dict(group=room,route_revision=rev,route_digest=f['digest'],expires=int(time.time())+240);output=root/f'issue-{rev}';req=dict(binding=b,approval=ref);z=sp.run(['/usr/bin/python3','-IB',str(ROOT/'de-server/tenant/manage.py'),'--db',str(dbpath),'seal-group-route',org,emp,str(output)],input=rt.encode(req),env=env,capture_output=True,timeout=12);need(z.returncode==0 and output.is_file(),'SIGN_CLI');return req,json.loads(output.read_bytes())
        # Fixed trusted code comes from read-only /svc; no database keys, IM tokens, user data or model.
        svc=root/'svc';svc.mkdir();mods={'tenant_route_receiver.py':'de-client/distribution/tenant_route_receiver.py','tenant_profile_receiver.py':'de-client/distribution/tenant_profile_receiver.py','installed-routing.mjs':'de-client/group/installed-routing.mjs','frozen-routing.mjs':'de-client/group/frozen-routing.mjs','addressing.mjs':'de-client/group/addressing.mjs'}
        for name,f in mods.items():(svc/name).write_bytes((ROOT/f).read_bytes());(svc/name).chmod(0o444)
        (svc/'decide.mjs').write_bytes((HERE/'decide.mjs').read_bytes());(svc/'decide.mjs').chmod(0o444);svc.chmod(0o555)
        def proc(op,frame,expect=0):
            cmd=w.kernel_root()+['--ro-bind',str(svc),'/svc','--ro-bind',str(node),'/node']
            if op=='install':cmd+=['--perms','0755','--dir','/home','--perms','0755','--dir','/home/seat','--bind',str(slot.parent),'/home/seat/.weyai-de-profiles','--setenv','HOME','/home/seat']
            else:cmd+=['--ro-bind',str(slot),'/profile-slot']
            cmd+=['--',*w.DROP]+(['/node','/svc/decide.mjs'] if op=='decide' else ['/usr/bin/python3','-IB','/svc/tenant_route_receiver.py',op]);z=sp.run(cmd,input=rt.encode(frame),env=w.ENV,capture_output=True,timeout=25);need(z.returncode==expect,'TARGET_'+op.upper());return json.loads(z.stdout)
        rt.mark('route_install');req1,e1=sign(1,policy);ack1=proc('install',req1|{'envelope':e1});original=slot/'route-attachments'/ack1['envelope_sha256'];st=original.stat();need(st.st_uid==w.UID and (st.st_mode&0o777)==0o400 and original.read_bytes()==rt.encode(e1),'ORIGINAL_LEAF');again=proc('install',req1|{'envelope':e1});need(again==ack1 and (original.stat().st_ino,original.stat().st_mtime_ns)==(st.st_ino,st.st_mtime_ns),'DUPLICATE_INSTALL');
        rt.mark('read_only_decision');read=proc('read',req1);out=proc('decide',req1);acts=out['actions'];need(out['uid']==w.UID and acts['role']=={'action':'work','text':'请核对本周数字'} and acts['ambiguous']=={'action':'clarify'} and all(acts[k]=={'action':'yield'} for k in ('agent_echo','wrong_generation','wrong_group','wrong_pin')),'ROUTE_DECISIONS');need(rt.sha(read['route'].encode())==req1['approval']['route_digest'],'INSTALLED_PIN');bad=dict(e1,signature='0'*128);need(proc('install',req1|{'envelope':bad},2)=={'error':'ROUTING_UNCONFIRMED'},'BAD_SIGNATURE');
        rt.mark('new_revision_fences_old');req2,e2=sign(2,policy|dict(mode='mentions_only',contactId=None));ack2=proc('install',req2|{'envelope':e2});need(proc('install',req1|{'envelope':e1},2)=={'error':'ROUTING_UNCONFIRMED'},'ROLLBACK');need(proc('read',req1,2)=={'error':'ROUTING_UNCONFIRMED'},'STALE_READ');after=proc('decide',req2);need(all(v=={'action':'yield'} for v in after['actions'].values()),'NEW_MODE');
        with closing(sqlite3.connect(dbpath.as_uri()+'?mode=ro',uri=True)) as control,closing(sqlite3.connect((slot/'registration.sqlite').as_uri()+'?mode=ro',uri=True)) as target:
            issues=control.execute('SELECT route_rev,envelope_sha,route_sha FROM route_issues ORDER BY route_rev').fetchall();want=[(i,a['envelope_sha256'],r['approval']['route_digest']) for i,(a,r) in enumerate([(ack1,req1),(ack2,req2)],1)];need(issues==want,'ISSUE_SQL');need(target.execute('SELECT rev,leaf,route_pin FROM installed_routes').fetchall()==[want[-1]] and target.execute('SELECT active FROM seat').fetchone()[0]==reg['digest'],'TARGET_SQL');need(control.execute('SELECT count(*) FROM runtime_starts').fetchone()[0]==0,'UNEXPECTED_START');
        rt.emit('observation',dict(routing=dict(target=reg['target'],profile_pin=reg['digest'],computer=b['computer'],assignment=b['assignment'],revisions=[ack1,ack2],first_actions=acts,second_actions=after['actions'],duplicate_leaf_unchanged=True,invalid_signature_rejected=True,old_install_rejected=True,old_read_rejected=True,independent_sql=True,reader_uid=out['uid'])))
    need(not root.exists(),'TEMP_REMAINS');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',sends=0,model_calls=0,tools=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:
        rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-5:]]));sys.exit(2)
