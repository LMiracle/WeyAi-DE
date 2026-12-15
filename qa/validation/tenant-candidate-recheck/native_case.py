"""One synthetic employee, four distinct roots; recheck only, never send or execute."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from contextlib import closing,contextmanager
import json,os,re,sqlite3,subprocess as sp,sys,time,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];sys.path.insert(0,str(QA/'tenant-route-observe'));import native_case as single
rt=single.rt;w=rt.w;need=rt.need

def overlay():
    single.install_overlay();old=rt.g_im._prepare
    def setup(helper,folder):
        old(helper,folder);sh=folder/'resident.sh';s=sh.read_text();a='stage=postgres\n';need(s.count(a)==1,'BASIS_PATCH');sh.write_text(s.replace(a,'(cd "$M/test"; git apply --check "$project/de-im/patches/employee-group-candidate-basis.patch"; git apply "$project/de-im/patches/employee-group-candidate-basis.patch")\ncat "$project/de-im/migrations/group-roster-clock.sql" >> "$M/test/group-clock.sql"\n'+a));p=folder/'host.fixture';s=p.read_text();a='de-group-events';need(s.count(a)==1,'METER_ANCHOR');p.write_text(s.replace(a,'de-group-events-v2'))
    rt.g_im._prepare=setup

def fixture_write(im,nonce,kind,root=None):
    need(im._active and im._directory.parent==Path('/tmp') and im._directory.name.startswith('g01-im-') and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SQL_FIXTURE_SCOPE')
    base="current_database()='t03_test' AND company_id='A' AND conversation_id=:'room'";extra=[]
    if kind=='edit':sql="UPDATE messages SET body='withdrawn' WHERE "+base+" AND id=:'root' AND author_id='A-backup' RETURNING id";extra=['--set=root='+im._id(root)];expected=root
    elif kind=='remove_peer' or kind=='remove_self':
        who='A-peer' if kind=='remove_peer' else 'A-sales';sql='DELETE FROM conversation_members WHERE '+base+" AND participant_id=:'who' RETURNING participant_id";extra=['--set=who='+who];expected=who
    else:raise ValueError('UNKNOWN_FIXTURE_MUTATION')
    h=im._helper;p=sp.run([*h.AS_POSTGRES,f'{h.PG}/psql','-XAtqw','-h',str(im._directory/'s'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1','--set=room='+im._id(im.group),*extra],input=(sql+';').encode(),env={**h.CLEAN_ENV,'PGOPTIONS':'-c statement_timeout=3000'},capture_output=True,timeout=5);need(p.returncode==0 and p.stdout.decode().splitlines()==[expected],'EXACT_MUTATION')

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce),'ENTRY');rt.seats.preflight();print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);need(Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');overlay();rt.mark('private_company')
    with TemporaryDirectory(dir='/tmp',prefix='candidate-') as tmp,rt.native_company() as im:
        root=Path(tmp);org,emp,ws,room=rt.TENANT,rt.EMPLOYEE,rt.WORKSPACE,im.group;node=rt.seats.NODE;dev,secret=w.enrolled(im,dict(tenant=ws,employee=emp,host=rt.HOST));assignment=im._query("SELECT to_json(runtime_assignment_id) FROM participants WHERE company_id='A' AND id='A-sales' AND computer_id=:'d'",d=dev);rt.mark('signed_base');slot,reg=rt.install_profile(root,SimpleNamespace(fields=rt.Profile(nonce).fields|dict(groups=[room])));binding=reg|dict(computer=dev,assignment=assignment)
        from employees import Employees
        from tenant_delivery import Delivery
        from runtime_gate import RuntimeGate
        from group_routing import GroupRouting
        from route_release import RouteRelease
        db=root/'control.sqlite';s=Employees(db);actor='qa-tenant-admin';d=Delivery(s);RuntimeGate(d).register(actor,org,emp,reg['digest'],dev,im.dm,f'http://127.0.0.1:{im.port}');r=GroupRouting(s);policy=dict(mode='mentions_and_aliases',employees=[dict(id=emp,aliases=['销售'])],contactId=emp);os.environ['PATH']=str(node.parent)+':'+w.ENV['PATH'];svc=root/'svc';svc.mkdir()
        for f in ['de-client/distribution/tenant_route_receiver.py','de-client/distribution/tenant_profile_receiver.py',*['de-client/group/'+n for n in ['addressing.mjs','frozen-routing.mjs','installed-routing.mjs','route-candidate.mjs','observe-installed-events.mjs','observe-route-candidates.mjs']]]:
            p=svc/Path(f).name;p.write_bytes((ROOT/f).read_bytes());p.chmod(0o444)
        svc.chmod(0o555);cmd=w.kernel_root()+['--ro-bind',str(svc),'/svc','--ro-bind',str(node),'/node']
        def install(rev,pol):
            r.save(actor,org,room,dict(revision=rev-1,policy=pol));v=r.freeze(actor,org,room,dict(revision=rev));ap=dict(group=room,route_revision=rev,route_digest=v['digest'],expires=int(time.time())+240);frame=dict(binding=binding,approval=ap);env=RouteRelease(d).seal(actor,org,emp,binding,ap);ack=rt.execute_json(cmd+['--perms','0755','--dir','/home','--perms','0755','--dir','/home/seat','--bind',str(slot.parent),'/home/seat/.weyai-de-profiles','--setenv','HOME','/home/seat','--',*w.DROP,'/usr/bin/python3','-IB','/svc/tenant_route_receiver.py','install'],rt.encode(frame|dict(envelope=env)));return frame,ack
        def clocks():return im._query("SELECT json_build_object('clock',g.revision,'roster',r.revision,'tail',(SELECT max(sequence) FROM messages WHERE company_id=g.company_id AND conversation_id=g.conversation_id),'self',EXISTS(SELECT 1 FROM conversation_members m WHERE m.company_id=g.company_id AND m.conversation_id=g.conversation_id AND m.participant_id='A-sales')) FROM de_group_clock g JOIN de_group_roster_clock r USING(company_id,conversation_id) WHERE g.company_id='A' AND g.conversation_id=:'r'",r=room)
        frame,ack=install(1,policy);wire=im._directory/'home/route-wire';flag=im._directory/'home/route-window';flag.touch(mode=0o400);os.chown(flag,65534,65534);im._api('A-backup','/api/auth/me');need(wire.read_text()=='other:200\n','METER');wire.unlink();roots=[];results=[];facts=[];pending=[]
        @contextmanager
        def session(frame,tail):
            with sp.Popen(cmd+['--ro-bind',str(slot),'/profile-slot','--',*w.DROP,'/node','/svc/observe-route-candidates.mjs'],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,bufsize=0,env=w.ENV) as child:
                try:
                    def send(v):child.stdin.write(rt.encode(v)+b'\n');child.stdin.flush()
                    send(frame|dict(device_token=secret,im_base=f'http://127.0.0.1:{im.port}'));ev=rt.Events(child);need(ev.read(12)==dict(event='ready',after=tail),'READY');yield ev,send
                    send(dict(op='stop'));child.stdin.close();need(child.wait(7)==0,'SESSION_EXIT')
                finally:
                    if child.poll() is None:child.terminate();child.wait(4)
        def acquire(ev,frame,ack,txt):
            mid=im.post('A-backup',room,txt);roots.append(mid);v=ev.read(12);dbfacts=clocks();need(v==dict(event='candidate',root=mid,sequence=len(roots),clauses=[0],messageVersion=dbfacts['clock'],memberVersion=dbfacts['roster'],routeRevision=frame['approval']['route_revision'],routeDigest=frame['approval']['route_digest'],envelope=ack['envelope_sha256']),'CANDIDATE_BASE');facts.append(dbfacts);pending.append(v);return mid
        def recheck(ev,send,mid,state):
            send(dict(op='check'));v=ev.read(8);need(v==dict(event='recheck',root=mid,state=state),'RECHECK');results.append(v)
        def advance(ev,send,mid):
            send(dict(op='next'));z=ev.read(8);need(z==dict(event='candidate_closed',group=room,message=mid,sequence=len(roots)),'OBSERVED')
        rt.mark('message_correction');
        with session(frame,0) as (ev,send):
            m=acquire(ev,frame,ack,'销售，请统计一号');recheck(ev,send,m,'unchanged_readonly');fixture_write(im,nonce,'edit',m);post=clocks();need(post['clock']!=facts[-1]['clock'] and post['roster']==facts[-1]['roster'] and post['tail']==facts[-1]['tail'],'EDIT_VERSION');recheck(ev,send,m,'invalidated');advance(ev,send,m)
            rt.mark('membership_revision');m=acquire(ev,frame,ack,'销售，请统计二号');fixture_write(im,nonce,'remove_peer');post=clocks();need(post['clock']==facts[-1]['clock'] and post['roster']!=facts[-1]['roster'] and post['self'],'ROSTER_VERSION');recheck(ev,send,m,'invalidated');advance(ev,send,m)
            rt.mark('installed_route_change');m=acquire(ev,frame,ack,'销售，请统计三号');frame2,ack2=install(2,policy|dict(contactId=None));need(ack2['route_digest']!=ack['route_digest'] and clocks()==facts[-1],'INSTALL_ISOLATION');prior=wire.read_bytes();recheck(ev,send,m,'invalidated');need(wire.read_bytes()==prior,'OLD_ROUTE_PROBED')
        rt.mark('employee_removed');
        with session(frame2,3) as (ev,send):
            m=acquire(ev,frame2,ack2,'销售，请统计四号');recheck(ev,send,m,'unchanged_readonly');fixture_write(im,nonce,'remove_self');post=clocks();need(not post['self'] and post['roster']!=facts[-1]['roster'] and post['clock']==facts[-1]['clock'],'SELF_REMOVED');recheck(ev,send,m,'invalidated')
        flag.unlink();trace=wire.read_text().splitlines();need(set(trace)<={'assignment:200','identity:200','fixture_input:202','events:200','events:404'} and trace.count('events:404')==1 and trace.count('fixture_input:202')==4 and trace.count('assignment:200')==trace.count('identity:200')==2,'WIRE');sql=im.sql(room);need(sql==im.view('A-backup',room) and [x['id'] for x in sql]==roots and all(x['author']=='A-backup' for x in sql) and sql[0]['body']=='withdrawn','SQL_CONTENT');
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as st:need(st.execute('SELECT count(*) FROM runtime_starts').fetchone()[0]==0,'NO_RUNTIME_START')
        rt.emit('observation',dict(rechecks=dict(candidates=pending,results=results,origin_ids=roots,wire=trace,edit_version_only=True,roster_version_only=True,rotation_zero_im=True,removed_self_404=True,member_history_matches_sql=True)));rt.mark('readback')
    need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',candidate_roots=4,human_inputs=4,employee_sends=0,model_calls=0,tools=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-5:]]));sys.exit(2)
