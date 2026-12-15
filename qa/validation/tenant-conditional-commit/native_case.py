from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from contextlib import closing,contextmanager
import hashlib,json,os,re,select,sqlite3,subprocess as sp,sys,time,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];import importlib.util
spec=importlib.util.spec_from_file_location('candidate_fixture',QA/'tenant-candidate-recheck/native_case.py');fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
rt=fixture.rt;w=rt.w;need=rt.need

def overlay():
    fixture.overlay();previous=rt.g_im._prepare
    def setup(helper,folder):
        previous(helper,folder);p=folder/'resident.sh';s=p.read_text();anchor='stage=postgres\n';need(s.count(anchor)==1,'COMMIT_PATCH');p.write_text(s.replace(anchor,'(cd "$M/test"; git apply --check "$project/de-im/patches/employee-dual-version-reply.patch"; git apply "$project/de-im/patches/employee-dual-version-reply.patch")\ncat "$project/de-im/migrations/group-reply-roster-guard.sql" >> "$M/test/group-clock.sql"\n'+anchor));p=folder/'host.fixture';s=p.read_text();anchor="?'fixture_input':'other'";need(s.count(anchor)==1,'COMMIT_WIRE');p.write_text(s.replace(anchor,"?'fixture_input':req.method==='POST'&&p==='/runtime/de-group-reply'?'explicit_submit':'other'"))
    rt.g_im._prepare=setup

@contextmanager
def counter_barrier(im,room,nonce):
    need(im._active and im._directory.parent==Path('/tmp') and im._directory.name.startswith('g01-im-') and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','PRIVATE_DB_REQUIRED');h=im._helper
    with sp.Popen([*h.AS_POSTGRES,f'{h.PG}/psql','-XAtqw','-h',str(im._directory/'s'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1','--set=room='+im._id(room)],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,bufsize=0,env=h.CLEAN_ENV) as lock:
        try:
            lock.stdin.write(b"BEGIN; SET LOCAL idle_in_transaction_session_timeout='14s'; SELECT pg_backend_pid() FROM conversation_counters WHERE current_database()='t03_test' AND conversation_id=:'room' FOR UPDATE;\n");need(select.select([lock.stdout],[],[],4)[0],'NO_LOCK_PID');pid=int(lock.stdout.readline(32));need(pid>0,'LOCK_PID');yield pid
            lock.stdin.write(b'COMMIT;\n');lock.stdin.close();need(lock.wait(4)==0,'RELEASE_LOCK')
        finally:
            if lock.poll() is None:lock.terminate();lock.wait(4)

def waits_on_counter(im,pid):
    end=time.monotonic()+4
    while time.monotonic()<end:
        ok=im._query("SELECT to_json(EXISTS(SELECT 1 FROM pg_stat_activity WHERE datname=current_database() AND state='active' AND query LIKE 'INSERT INTO conversation_counters%%' AND "+str(int(pid))+"=ANY(pg_blocking_pids(pg_stat_activity.pid))));")
        if ok:return True
        time.sleep(.03)
    raise ValueError('TX_BARRIER_NOT_OBSERVED')

def main(mode,nonce):
    rt.seats.preflight();need(mode=='accept' and re.fullmatch('[a-f0-9]{16}',nonce) and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);overlay();rt.mark('private_candidate')
    with TemporaryDirectory(dir='/tmp',prefix='two-clock-') as tmp,rt.native_company() as im:
        root=Path(tmp);org,emp,ws,room=rt.TENANT,rt.EMPLOYEE,rt.WORKSPACE,im.group;dev,secret=w.enrolled(im,dict(tenant=ws,employee=emp,host=rt.HOST));assignment=im._query("SELECT to_json(runtime_assignment_id) FROM participants WHERE company_id='A' AND id='A-sales' AND computer_id=:'d'",d=dev);slot,reg=rt.install_profile(root,SimpleNamespace(fields=rt.Profile(nonce).fields|dict(groups=[room])));binding=reg|dict(computer=dev,assignment=assignment)
        from employees import Employees
        from tenant_delivery import Delivery
        from runtime_gate import RuntimeGate
        from group_routing import GroupRouting
        from route_release import RouteRelease
        s=Employees(root/'control.sqlite');actor='qa-tenant-admin';d=Delivery(s);RuntimeGate(d).register(actor,org,emp,reg['digest'],dev,im.dm,f'http://127.0.0.1:{im.port}');r=GroupRouting(s);r.save(actor,org,room,dict(revision=0,policy=dict(mode='mentions_and_aliases',employees=[dict(id=emp,aliases=['销售'])],contactId=emp)));pin=r.freeze(actor,org,room,dict(revision=1));ap=dict(group=room,route_revision=1,route_digest=pin['digest'],expires=int(time.time())+220);scope=dict(binding=binding,approval=ap);node=rt.seats.NODE;os.environ['PATH']=str(node.parent)+':'+w.ENV['PATH'];envelope=RouteRelease(d).seal(actor,org,emp,binding,ap);svc=root/'svc';svc.mkdir()
        for f in ['de-client/distribution/tenant_route_receiver.py','de-client/distribution/tenant_profile_receiver.py',*['de-client/group/'+n for n in ['addressing.mjs','frozen-routing.mjs','installed-routing.mjs','route-candidate.mjs','observe-installed-events.mjs','explicit-group-reply.mjs','submit-route-candidate.mjs']]]:
            p=svc/Path(f).name;p.write_bytes((ROOT/f).read_bytes());p.chmod(0o444)
        svc.chmod(0o555);cmd=w.kernel_root()+['--ro-bind',str(svc),'/svc','--ro-bind',str(node),'/node'];ack=rt.execute_json(cmd+['--perms','0755','--dir','/home','--perms','0755','--dir','/home/seat','--bind',str(slot.parent),'/home/seat/.weyai-de-profiles','--setenv','HOME','/home/seat','--',*w.DROP,'/usr/bin/python3','-IB','/svc/tenant_route_receiver.py','install'],rt.encode(scope|dict(envelope=envelope)));need(ack['route_digest']==pin['digest'],'PIN');boot=scope|dict(device_token=secret,im_base=f'http://127.0.0.1:{im.port}');wire=im._directory/'home/route-wire';flag=im._directory/'home/route-window';flag.touch(mode=0o400);os.chown(flag,65534,65534);im._api('A-backup','/api/auth/me');need(wire.read_text()=='other:200\n','METER');wire.unlink();rows=[];roots=[];goodtext='仅试点确认：第三项口径已收到。'
        def dbview():return im._query("""SELECT json_build_object('message',g.revision,'roster',r.revision,'next',k.next_sequence,'employee_rows',(SELECT count(*) FROM messages WHERE company_id=g.company_id AND conversation_id=g.conversation_id AND author_id='A-sales'),'outbox',(SELECT count(*) FROM realtime_outbox WHERE payload->>'type'='message.new' AND payload->>'conversationId'=g.conversation_id AND payload->'message'->>'authorId'='A-sales')) FROM de_group_clock g JOIN de_group_roster_clock r USING(company_id,conversation_id) JOIN conversation_counters k ON k.conversation_id=g.conversation_id WHERE g.company_id='A' AND g.conversation_id=:'r'""",r=room)
        for seq,(case,text) in enumerate([('edit','试点核对一号'),('remove_peer','试点核对二号'),('fresh',goodtext)],1):
            rt.mark(case);entry=cmd+['--ro-bind',str(slot),'/profile-slot','--',*w.DROP,'/node','/svc/submit-route-candidate.mjs'];
            with sp.Popen(entry,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,bufsize=0,env=w.ENV) as proc:
                try:
                    def send(x):proc.stdin.write(rt.encode(x)+b'\n');proc.stdin.flush()
                    send(boot);ev=rt.Events(proc);need(ev.read(10)==dict(event='ready',after=seq-1),'BASELINE');mid=im.post('A-backup',room,'销售，请核对测试项'+str(seq));roots.append(mid);c=ev.read(12);need(c.pop('event')=='candidate' and c['root']==mid and c['sequence']==seq and c['clauses']==[0] and c['envelope']==ack['envelope_sha256'],'CANDIDATE');before=dbview();need(before['message']==c['messageVersion'] and before['roster']==c['memberVersion'] and before['next']==seq+1,'BEFORE');g=dict(format='de-explicit-group-reply/1',binding=binding,group=room,**c,textSha256=hashlib.sha256(text.encode()).hexdigest(),expires=ap['expires']);request=dict(op='submit',grant=g,text=text)
                    if case!='fresh':
                        with counter_barrier(im,room,nonce) as lockpid:
                            send(request);waits_on_counter(im,lockpid);fixture.fixture_write(im,nonce,case,mid);mutated=dbview();need((before['message']!=mutated['message'])==(case=='edit') and (before['roster']!=mutated['roster'])==(case=='remove_peer'),'CHANGED_DOMAIN')
                    else:mutated=before;send(request)
                    reply=ev.read(12);need(reply['event']=='commit_result' and reply['root']==mid,'COMMIT_RESULT');expect='DE_GROUP_CHANGED' if case=='edit' else 'DE_GROUP_ROSTER_CHANGED';
                    if case!='fresh':need(reply==dict(event='commit_result',root=mid,state='rejected',reason=expect),'EXPECTED_'+expect)
                    else:need(reply['state']=='sent' and re.fullmatch(r'm-[a-f0-9-]{36}',reply['id']),'EXPECTED_SENT')
                    need(ev.read(6)==dict(event='candidate_closed',group=room,message=mid,sequence=seq),'CLOSED');proc.stdin.close();need(proc.wait(6)==0,'SEAT_EXIT');after=dbview();
                    if case!='fresh':need(mutated==after and after['employee_rows']==after['outbox']==0,'ROLLBACK')
                    else:need(after['employee_rows']==after['outbox']==1 and after['next']==before['next']+1 and after['message']!=before['message'] and after['roster']==before['roster'],'POSITIVE_SQL')
                    item=dict(case=case,root=mid,reply=reply,before=before,changed_before_commit=mutated,after=after,wait_observed=(case!='fresh'));rows.append(item);rt.emit('observation',{case:item})
                finally:
                    if proc.poll() is None:proc.terminate();proc.wait(5)
        flag.unlink();trace=wire.read_text().splitlines();need(set(trace)<={'events:200','identity:200','assignment:200','fixture_input:202','explicit_submit:200'} and trace.count('explicit_submit:200')==3 and trace.count('fixture_input:202')==3,'WIRE');history=im.sql(room);need(history==im.view('A-backup',room) and [i['id'] for i in history]==roots+[rows[-1]['reply']['id']] and history[-1]['quote']==roots[-1] and history[-1]['author']==emp and history[-1]['body']==goodtext,'NATIVE_HISTORY');rt.emit('observation',dict(native_commit=dict(wire=trace,roots=roots,employee_message=history[-1]['id'],quote=history[-1]['quote'],actor=emp,room=room,workspace=ws,member_history_matches=True,route_pin=ack['route_digest'],envelope=ack['envelope_sha256'])))
    need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',human_posts=3,attempts=3,employee_posts=1,stale_posts=0,model_calls=0,tools=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-5:]]));sys.exit(2)
