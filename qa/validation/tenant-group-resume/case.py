from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from contextlib import closing
import hashlib,importlib.util,json,os,re,sqlite3,subprocess as sp,sys,time,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];spec=importlib.util.spec_from_file_location('candidate_fixture',QA/'tenant-candidate-recheck/native_case.py');fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture);rt=fixture.rt;w=rt.w;need=rt.need

def overlay():
    fixture.overlay();previous=rt.g_im._prepare
    def prepare(helper,p):
        previous(helper,p);s=p/'resident.sh';t=s.read_text();a='stage=postgres\n';need(t.count(a)==1,'PATCH_ANCHOR');s.write_text(t.replace(a,'(cd "$M/test"; git apply --check "$project/de-im/patches/employee-group-resume-read.patch"; git apply "$project/de-im/patches/employee-group-resume-read.patch")\n'+a));s=p/'host.fixture';t=s.read_text();a="?'fixture_input':'other'";need(t.count(a)==1,'WIRE_ANCHOR');s.write_text(t.replace(a,"?'fixture_input':req.method==='GET'&&p.startsWith('/runtime/de-group-resume/')?(p.endsWith('/tail')?'resume_tail':'resume_next'):'other'"))
    rt.g_im._prepare=prepare

def rejoin(im,nonce):
    need(im._active and im._directory.parent==Path('/tmp') and im._directory.name.startswith('g01-im-') and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','FIXTURE_DB');h=im._helper
    sql="INSERT INTO conversation_members(company_id,conversation_id,participant_id,ordinal) SELECT 'A',:'room','A-sales',max(ordinal)+1 FROM conversation_members WHERE company_id='A' AND conversation_id=:'room' AND current_database()='t03_test' HAVING count(*)=2 RETURNING participant_id";r=sp.run([*h.AS_POSTGRES,f'{h.PG}/psql','-XAtqw','-h',str(im._directory/'s'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1','--set=room='+im._id(im.group)],input=sql.encode(),env=h.CLEAN_ENV,capture_output=True,timeout=4);need(r.returncode==0 and r.stdout.strip()==b'A-sales','REJOIN_EXACT')
def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce),'ENTRY');rt.seats.preflight();print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);need(Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');overlay();rt.mark('private_company')
    with TemporaryDirectory(dir='/tmp',prefix='resume-') as tmp,rt.native_company() as im:
        root=Path(tmp);org,emp,ws,room=rt.TENANT,rt.EMPLOYEE,rt.WORKSPACE,im.group;node=rt.seats.NODE;dev,secret=w.enrolled(im,dict(tenant=ws,employee=emp,host=rt.HOST));assignment=im._query("SELECT to_json(runtime_assignment_id) FROM participants WHERE company_id='A' AND id='A-sales' AND computer_id=:'d'",d=dev);rt.mark('signed_base');slot,reg=rt.install_profile(root,SimpleNamespace(fields=rt.Profile(nonce).fields|dict(groups=[room])));binding=reg|dict(computer=dev,assignment=assignment)
        from employees import Employees
        from tenant_delivery import Delivery
        from runtime_gate import RuntimeGate
        from group_routing import GroupRouting
        from route_release import RouteRelease
        db=root/'control.sqlite';s=Employees(db);actor='qa-tenant-admin';d=Delivery(s);RuntimeGate(d).register(actor,org,emp,reg['digest'],dev,im.dm,f'http://127.0.0.1:{im.port}');r=GroupRouting(s);policy=dict(mode='mentions_and_aliases',employees=[dict(id=emp,aliases=['销售'])],contactId=emp);os.environ['PATH']=str(node.parent)+':'+w.ENV['PATH'];svc=root/'svc';svc.mkdir()
        for f in ['de-client/distribution/tenant_route_receiver.py','de-client/distribution/tenant_profile_receiver.py',*['de-client/group/'+n for n in ['addressing.mjs','frozen-routing.mjs','installed-routing.mjs','observe-installed-events.mjs','history-position.mjs','resume-installed-history.mjs']]]:
            p=svc/Path(f).name;p.write_bytes((ROOT/f).read_bytes());p.chmod(0o444)
        svc.chmod(0o555);cmd=w.kernel_root()+['--ro-bind',str(svc),'/svc','--ro-bind',str(node),'/node']
        def install(rev,pol):
            r.save(actor,org,room,dict(revision=rev-1,policy=pol));v=r.freeze(actor,org,room,dict(revision=rev));ap=dict(group=room,route_revision=rev,route_digest=v['digest'],expires=int(time.time())+240);frame=dict(binding=binding,approval=ap);env=RouteRelease(d).seal(actor,org,emp,binding,ap);ack=rt.execute_json(cmd+['--perms','0755','--dir','/home','--perms','0755','--dir','/home/seat','--bind',str(slot.parent),'/home/seat/.weyai-de-profiles','--setenv','HOME','/home/seat','--',*w.DROP,'/usr/bin/python3','-IB','/svc/tenant_route_receiver.py','install'],rt.encode(frame|dict(envelope=env)));return frame,ack
        frame,ack=install(1,policy);position=root/'position';position.mkdir(mode=0o700);os.chown(position,61124,65534);path=position/'group.sqlite';wire=im._directory/'home/route-wire';flag=im._directory/'home/route-window';flag.touch(mode=0o400);os.chown(flag,65534,65534);im._api('A-backup','/api/auth/me');need(wire.read_text()=='other:200\n','METER');wire.unlink();steps=[];pids=set()
        def rost():return im._query("SELECT to_json(revision::text) FROM de_group_roster_clock WHERE company_id='A' AND conversation_id=:'room'",room=room)
        def position_row():
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as q:
                names=[v[1] for v in q.execute('PRAGMA table_info(group_position)')];need(names==['slot','binding','roster','sequence'] and path.stat().st_uid==61124 and (path.stat().st_mode&0o777)==0o600,'MINIMAL_DB');return list(q.execute('SELECT binding,roster,sequence FROM group_position WHERE slot=1').fetchone())
        def step(name,approved,expected,expected_wire):
            # The ordinary POST may acknowledge before Express's finish listener appends its line. Establish a marker before the independent device reader starts.
            im._api('A-backup','/api/auth/me');end=time.monotonic()+2
            while time.monotonic()<end and (not wire.exists() or not wire.read_text().endswith('other:200\n')):time.sleep(.01)
            need(wire.exists() and wire.read_text().endswith('other:200\n'),'WIRE_MARKER');begin=len(wire.read_text().splitlines())
            with sp.Popen(cmd+['--ro-bind',str(slot),'/profile-slot','--bind',str(position),'/history-position','--',*w.DROP,'/node','/svc/resume-installed-history.mjs'],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,env=w.ENV) as proc:
                need(proc.pid not in pids,'NEW_PROCESS');pids.add(proc.pid);raw,_=proc.communicate(rt.encode(approved|dict(device_token=secret,im_base=f'http://127.0.0.1:{im.port}')),timeout=15);status=proc.returncode
            need(len(raw)<=8192 and json.loads(raw)==expected and status==(2 if expected.get('state')=='unavailable' else 0),'STATE_'+name.upper());seen=wire.read_text().splitlines()[begin:];rt.emit('observation',{name+'_wire':seen});need([x for x in seen if x!='fixture_input:202']==expected_wire and all(x in expected_wire+['fixture_input:202'] for x in seen),'WIRE_'+name.upper());saved=position_row();steps.append(dict(case=name,state=expected['state'],child_exit=status,position=saved,wire=seen,message_id=expected.get('message',{}).get('id'),body_sha256=hashlib.sha256(expected['message']['text'].encode()).hexdigest() if 'message' in expected else None));return saved
        prefix=['assignment:200','identity:200'];oldrost=rost();rt.mark('bind_at_tail');first=im.post('A-backup',room,'初始化前的合成记录');orig=step('first',frame,dict(state='initialized',sequence=1),prefix+['resume_tail:200']);need(orig[1:]==[oldrost,1],'ORIGINAL_POSITION');
        rt.mark('authorized_after_restart');text='离线期间的合成记录 '+nonce;second=im.post('A-backup',room,text);nextrow=step('allowed',frame,dict(state='history',sequence=2,message=dict(id=second,sequence=2,author='A-backup',text=text)),prefix+['resume_next:200']);need(nextrow==[orig[0],oldrost,2],'ADVANCE');need(step('no_duplicate',frame,dict(state='caught_up',sequence=2),prefix+['resume_next:200'])==nextrow,'NO_REPLAY');
        rt.mark('changed_scope');target=frame['binding']['target'];other=frame|dict(binding=frame['binding']|dict(target=target|dict(tenant='unassigned-business')));need(step('foreign_binding',other,dict(state='unavailable'),[])==nextrow,'NO_OTHER_TENANT');
        rt.mark('removed_while_disconnected');fixture.fixture_write(im,nonce,'remove_self');removedrost=rost();private=im.post('A-backup',room,'撤权期间的合成记录');need(removedrost!=oldrost and step('removed',frame,dict(state='unavailable'),prefix+['resume_next:404'])==nextrow,'NO_REMOVED_READ');
        rt.mark('restored_membership');rejoin(im,nonce);newrost=rost();need(len({oldrost,removedrost,newrost})==3 and step('rejoined_old_position',frame,dict(state='unavailable'),prefix+['resume_next:404'])==nextrow,'OLD_GRANT_REJECTED');flag.unlink();sql=im._query("SELECT json_agg(json_build_array(id,sequence,author_id) ORDER BY sequence) FROM messages WHERE company_id='A' AND conversation_id=:'room'",room=room);need(sql==[[m,i,'A-backup'] for i,m in enumerate((first,second,private),1)] and im.sql(room)==im.view('A-backup',room),'NATIVE_ROWS');need(im._query("SELECT to_json(EXISTS(SELECT 1 FROM conversation_members WHERE company_id='A' AND conversation_id=:'room' AND participant_id='A-sales'))",room=room),'REJOINED');rt.emit('observation',dict(resume=dict(scope=dict(tenant=org,workspace=ws,group=room,employee=emp,assignment=assignment),envelope=ack['envelope_sha256'],rosters=[oldrost,removedrost,newrost],steps=steps,sql=sql,worker_processes=len(pids),catchup_sha256=hashlib.sha256(text.encode()).hexdigest(),same_file=True,rejoined=True)));rt.mark('sql_readback')
    need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',human_posts=3,history_delivered=1,employee_posts=0,model_calls=0,tools=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-4:]]));sys.exit(2)
