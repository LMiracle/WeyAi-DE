from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from contextlib import closing
import hashlib,importlib.util,json,os,re,sqlite3,subprocess as sp,sys,time,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];

spec2=importlib.util.spec_from_file_location('resume_fixture',QA/'tenant-group-resume/case.py');base=importlib.util.module_from_spec(spec2);spec2.loader.exec_module(base);rt=base.rt;w=rt.w;need=rt.need
def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce),'ENTRY');rt.seats.preflight();print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);need(Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');base.overlay();rt.mark('private_company')
    with TemporaryDirectory(dir='/tmp',prefix='resume-') as tmp,rt.native_company() as im:
        root=Path(tmp);org,emp,ws,room=rt.TENANT,rt.EMPLOYEE,rt.WORKSPACE,im.group;node=rt.seats.NODE;dev,secret=w.enrolled(im,dict(tenant=ws,employee=emp,host=rt.HOST));assignment=im._query("SELECT to_json(runtime_assignment_id) FROM participants WHERE company_id='A' AND id='A-sales' AND computer_id=:'d'",d=dev);rt.mark('signed_base');slot,reg=rt.install_profile(root,SimpleNamespace(fields=rt.Profile(nonce).fields|dict(groups=[room])));binding=reg|dict(computer=dev,assignment=assignment)
        from employees import Employees
        from tenant_delivery import Delivery
        from runtime_gate import RuntimeGate
        from group_routing import GroupRouting
        from route_release import RouteRelease
        db=root/'control.sqlite';s=Employees(db);actor='qa-tenant-admin';d=Delivery(s);RuntimeGate(d).register(actor,org,emp,reg['digest'],dev,im.dm,f'http://127.0.0.1:{im.port}');r=GroupRouting(s);policy=dict(mode='mentions_and_aliases',employees=[dict(id=emp,aliases=['销售'])],contactId=emp);os.environ['PATH']=str(node.parent)+':'+w.ENV['PATH'];svc=root/'svc';svc.mkdir()
        for f in ['de-client/distribution/tenant_route_receiver.py','de-client/distribution/tenant_profile_receiver.py',*['de-client/group/'+n for n in ['addressing.mjs','frozen-routing.mjs','installed-routing.mjs','observe-installed-events.mjs','history-position.mjs','history-inbox.mjs','receive-installed-history.mjs','history-effect.mjs','execute-history-followup.mjs','followup-work.mjs']]]:
            p=svc/Path(f).name;p.write_bytes((ROOT/f).read_bytes());p.chmod(0o444)
        svc.chmod(0o555);cmd=w.kernel_root()+['--ro-bind',str(svc),'/svc','--ro-bind',str(node),'/node']
        def install(rev,pol):
            r.save(actor,org,room,dict(revision=rev-1,policy=pol));v=r.freeze(actor,org,room,dict(revision=rev));ap=dict(group=room,route_revision=rev,route_digest=v['digest'],expires=int(time.time())+240);frame=dict(binding=binding,approval=ap);env=RouteRelease(d).seal(actor,org,emp,binding,ap);ack=rt.execute_json(cmd+['--perms','0755','--dir','/home','--perms','0755','--dir','/home/seat','--bind',str(slot.parent),'/home/seat/.weyai-de-profiles','--setenv','HOME','/home/seat','--',*w.DROP,'/usr/bin/python3','-IB','/svc/tenant_route_receiver.py','install'],rt.encode(frame|dict(envelope=env)));return frame,ack
        frame,ack=install(1,policy);position=root/'position';position.mkdir(mode=0o700);os.chown(position,61124,65534);path=position/'group.sqlite';wire=im._directory/'home/route-wire';flag=im._directory/'home/route-window';flag.touch(mode=0o400);os.chown(flag,65534,65534);im._api('A-backup','/api/auth/me');need(wire.read_text()=='other:200\n','METER');wire.unlink();steps=[];pids=set()
        from uuid import uuid4
        witness=root/'evidence';work=root/'business';
        for p in (witness,work):p.mkdir(mode=0o700);os.chown(p,61124,65534)
        marker=root/'cut';marker.touch(mode=0o444);actions=[]
        def readonly(path,query):
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:return [list(r) for r in db.execute(query)]
        def dbrows(path,table,fields):
            if not path.exists():return []
            if not readonly(path,"SELECT name FROM sqlite_master WHERE type='table' AND name='"+table+"'"):return []
            return readonly(path,'SELECT '+fields+' FROM '+table+' ORDER BY rowid')
        def snapshot():
            calls=(witness/'entries').read_text().splitlines() if (witness/'entries').exists() else [];need(all(x=='entered' for x in calls),'WITNESS');return dict(entered=len(calls),effects=dbrows(path,'history_effect','ticket,binding,approval_id,attempt,state,record_id'),work=dbrows(work/'business.sqlite','followups','ticket,binding,attempt,recordId,messageId,due,status,action'))
        def invoke(label,consumer=None,effect=None,grantdir=None,kill=False):
            boot=frame|dict(device_token=secret,im_base=f'http://127.0.0.1:{im.port}');exe=cmd+['--ro-bind',str(slot),'/profile-slot','--bind',str(position),'/history-position'];extra=[];script='receive-installed-history.mjs'
            if effect is not None:
                script='execute-history-followup.mjs';boot['effect']=effect;exe+=['--bind',str(work),'/followup-work','--bind',str(witness),'/witness','--ro-bind',str(HERE/'cut-after-commit.mjs'),'/observer.mjs'];extra=['--import','/observer.mjs'];
                if grantdir:exe+=['--ro-bind',str(grantdir),'/effect-approval']
                if kill:exe+=['--ro-bind',str(marker),'/cut-after-commit']
            elif consumer is not None:boot['consumer']=consumer
            im._api('A-backup','/api/auth/me');end=time.monotonic()+2
            while time.monotonic()<end and (not wire.exists() or not wire.read_text().endswith('other:200\n')):time.sleep(.01)
            need(wire.exists() and wire.read_text().endswith('other:200\n'),'WIRE_START');n=len(wire.read_text().splitlines());
            with sp.Popen(exe+['--',*w.DROP,'/node',*extra,'/svc/'+script],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,env=w.ENV) as child:
                raw,_=child.communicate(rt.encode(boot),timeout=16);code=child.returncode
            seen=wire.read_text().splitlines()[n:];result=json.loads(raw) if raw else None;need(set(seen)<={'assignment:200','identity:200','resume_tail:200','resume_next:200','resume_next:404'},'WIRE_SURFACE');actions.append(dict(label=label,exit=code,state=result['state'] if result else None,wire=seen));
            if kill:rt.emit('observation',dict(cut_observed=dict(exit=code,stdout_empty=not raw,marker=(witness/'cut').is_file(),entered=(witness/'entries').is_file(),state=result.get('state') if result else None)));need(code in (-9,137) and not raw and json.loads((witness/'cut').read_bytes())==dict(point='after_business_commit',changed=1),'CUT_AT_COMMIT')
            else:need(result is not None and code==({'completed':0,'effect_unknown':3,'unavailable':2,'approval_conflict':2}.get(result['state'],0)),'PROCESS_EXIT')
            return result
        def permit(ticket,mid,txt,dated):
            binding_hash=readonly(path,'SELECT binding FROM group_position WHERE slot=1')[0][0];p=root/('approval-'+ticket);p.mkdir(mode=0o755);p.chmod(0o755);file=p/'approval.json';g=dict(format='de-history-effect/1',approvalId=str(uuid4()),binding=binding_hash,ticket=ticket,messageId=mid,bodySha256=hashlib.sha256(txt.encode()).hexdigest(),action='sales.followup.register',due=dated,expires=frame['approval']['expires']);file.write_bytes(rt.encode(g));file.chmod(0o444);need(os.stat(p).st_uid==0 and (p.stat().st_mode&0o777)==0o755 and (file.stat().st_mode&0o777)==0o444,'APPROVAL_TRAVERSAL');return p
        def accept_one(label,text):
            mid=im.post('A-backup',room,text);o=invoke('offer_'+label);need(o['state']=='offered','OFFER');ticket=o['ticket'];need(invoke('accept_'+label,dict(op='accept',ticket=ticket))==dict(state='accepted',sequence=o['sequence'],ticket=ticket),'ACCEPT');return mid,ticket
        def effect(label,ticket,permitdir=None,mode='execute',kill=False):return invoke(label,effect=dict(mode=mode,ticket=ticket),grantdir=permitdir,kill=kill)
        rt.mark('fresh_scope');need(invoke('baseline')==dict(state='initialized',sequence=0),'BASELINE');txt='销售，请登记一次跟进复核。';mid,ticket=accept_one('one',txt);need(effect('no_approval',ticket)==dict(state='unavailable'),'NO_APPROVAL');need(effect('initial_status',ticket,mode='status')==dict(state='not_started'),'NO_AUTO_EFFECT');initial=snapshot();need(initial==dict(entered=0,effects=[],work=[]),'NO_SIDE_EFFECT');grant=permit(ticket,mid,txt,'2027-01-05');rt.mark('tool_committed_process_lost');effect('abrupt_exit',ticket,grant,kill=True);lost=snapshot();rt.emit('observation',dict(after_crash=lost));need(lost['entered']==1 and len(lost['effects'])==len(lost['work'])==1 and lost['effects'][0][4:]==['effect_unknown',None] and lost['work'][0][0]==ticket and lost['work'][0][4:]==[mid,'2027-01-05','needs_review','sales.followup.register'] and lost['effects'][0][3]==lost['work'][0][2],'ACTUAL_UNKNOWN');
        rt.mark('restart_without_replay');need(effect('restart_status',ticket,mode='status')==dict(state='effect_unknown') and effect('repeat_original',ticket,grant)==dict(state='effect_unknown'),'UNKNOWN_NOT_RETRIED');after=snapshot();need(after==lost,'NO_SECOND_TOOL_ENTRY');rt.emit('observation',dict(after_restart=after));
        rt.mark('independent_positive');mid2,ticket2=accept_one('two',txt);need(mid!=mid2 and ticket!=ticket2,'SEPARATE_RECEIPT');need(effect('wrong_approval',ticket2,grant)==dict(state='unavailable') and snapshot()==lost,'BINDING');grant2=permit(ticket2,mid2,txt,'2027-01-06');ok=effect('normal',ticket2,grant2);need(ok['state']=='completed' and effect('confirmed_repeat',ticket2,grant2)==ok and effect('confirmed_status',ticket2,mode='status')==ok,'POSITIVE');done=snapshot();need(done['entered']==2 and len(done['effects'])==len(done['work'])==2 and done['work'][1][3]==ok['recordId']==done['effects'][1][5] and done['effects'][1][4]=='completed' and done['work'][1][4:]==[mid2,'2027-01-06','needs_review','sales.followup.register'] and done['effects'][0]==lost['effects'][0] and done['work'][0]==lost['work'][0],'COMPLETED_READBACK');rt.mark('revoked_status');base.fixture.fixture_write(im,nonce,'remove_self');need(effect('revoked',ticket2,mode='status')==dict(state='unavailable') and snapshot()==done,'DENIED');flag.unlink();sql=im._query("SELECT json_agg(json_build_array(id,sequence,author_id) ORDER BY sequence) FROM messages WHERE company_id='A' AND conversation_id=:'room'",room=room);need(sql==[[mid,1,'A-backup'],[mid2,2,'A-backup']] and im.sql(room)==im.view('A-backup',room),'HISTORY');rt.emit('observation',dict(final=done,proof=dict(steps=actions,sql=sql,scope=dict(tenant=org,workspace=ws,employee=emp,group=room),route=ack['envelope_sha256'],content_sha256=hashlib.sha256(txt.encode()).hexdigest())));
    need(not root.exists(),'TEMP_REMAINS');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',human_posts=2,accepted=2,tool_entries=2,business_rows=2,unknown=1,completed=1,employee_posts=0,models=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-4:]]));sys.exit(2)
