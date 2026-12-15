from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from contextlib import closing
import hashlib,importlib.util,json,os,re,sqlite3,subprocess as sp,sys,time,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];

spec2=importlib.util.spec_from_file_location('resume_fixture',QA/'tenant-group-resume/case.py');base=importlib.util.module_from_spec(spec2);spec2.loader.exec_module(base);rt=base.rt;w=rt.w;need=rt.need
def overlay():
    base.overlay();prev=rt.g_im._prepare
    def prepare(helper,p):
        prev(helper,p);s=p/'resident.sh';t=s.read_text();anchor='stage=postgres\n';need(t.count(anchor)==1,'ORDER');prefix=''
        for name in ('employee-dual-version-reply.patch','employee-group-write-scope.patch','employee-result-delivery-receipt.patch'):
            prefix+=f'(cd "$M/test"; git apply --check "$project/de-im/patches/{name}"; git apply "$project/de-im/patches/{name}")\n'
        for name in ('group-reply-roster-guard.sql','group-delivery-receipt.sql'):prefix+=f'cat "$project/de-im/migrations/{name}" >> "$M/test/group-clock.sql"\n'
        s.write_text(t.replace(anchor,prefix+anchor));p=p/'host.fixture';t=p.read_text();a="?'resume_tail':'resume_next'):'other'";need(t.count(a)==1,'WIRE_EXT');p.write_text(t.replace(a,"?'resume_tail':'resume_next'):req.method==='GET'&&p.startsWith('/runtime/de-result-receipt/')?'lookup':req.method==='POST'&&p==='/runtime/de-group-reply'?'submit':'other'"))
    rt.g_im._prepare=prepare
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
        for f in ['de-client/distribution/tenant_route_receiver.py','de-client/distribution/tenant_profile_receiver.py',*['de-client/group/'+n for n in ['addressing.mjs','frozen-routing.mjs','installed-routing.mjs','observe-installed-events.mjs','history-position.mjs','history-inbox.mjs','receive-installed-history.mjs','history-effect.mjs','execute-history-followup.mjs','followup-work.mjs','result-reply.mjs','deliver-followup-result.mjs','route-candidate.mjs','explicit-group-reply.mjs']]]:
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
        def invoke(label,consumer=None,effect=None,grantdir=None,kill=False,readonly_business=True,notice=None,replydir=None,cut_reply=False):
            boot=frame|dict(device_token=secret,im_base=f'http://127.0.0.1:{im.port}');exe=cmd+['--ro-bind',str(slot),'/profile-slot','--bind',str(position),'/history-position'];extra=[];script='receive-installed-history.mjs'
            if notice is not None:
                script='deliver-followup-result.mjs';boot['notice']=notice
                if replydir:exe+=['--ro-bind',str(replydir),'/reply-approval']
                if cut_reply:exe+=['--bind',str(witness),'/witness','--ro-bind',str(HERE/'cut.mjs'),'/cut.mjs'];extra=['--import','/cut.mjs']
            elif effect is not None:
                script='execute-history-followup.mjs';boot['effect']=effect;exe+=[('--ro-bind' if effect['mode']=='reconcile' and readonly_business else '--bind'),str(work),'/followup-work','--bind',str(witness),'/witness','--ro-bind',str(QA/'tenant-effect-reconcile/fault.mjs'),'/observer.mjs'];extra=['--import','/observer.mjs'];
                if grantdir:exe+=['--ro-bind',str(grantdir),'/effect-approval']
                if kill:exe+=['--ro-bind',str(marker),'/'+kill]
            elif consumer is not None:boot['consumer']=consumer
            im._api('A-backup','/api/auth/me');end=time.monotonic()+2
            while time.monotonic()<end and (not wire.exists() or not wire.read_text().endswith('other:200\n')):time.sleep(.01)
            need(wire.exists() and wire.read_text().endswith('other:200\n'),'WIRE_START');n=len(wire.read_text().splitlines());
            with sp.Popen(exe+['--',*w.DROP,'/node',*extra,'/svc/'+script],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,env=w.ENV) as child:
                raw,_=child.communicate(rt.encode(boot),timeout=16);code=child.returncode
            seen=wire.read_text().splitlines()[n:];result=json.loads(raw) if raw else None;need(set(seen)<={'assignment:200','identity:200','resume_tail:200','resume_next:200','resume_next:404','events:200','submit:200','lookup:200','lookup:404'},'WIRE_SURFACE');actions.append(dict(label=label,exit=code,state=result['state'] if result else None,wire=seen));
            if cut_reply:need(code in (-9,137) and not raw and (witness/'reply-cut').read_text()=='before_local_sent','CUT_REPLY')
            elif kill:
                point='before_business_insert' if kill=='before-insert' else 'after_business_commit';cut=json.loads((witness/kill).read_bytes());need(code in (-9,137) and not raw and cut==dict(point=point),'OBSERVED_CUT');rt.emit('observation',{kill:dict(exit=code,stdout_empty=True,point=point)})
            else:need(result is not None and code==({'completed':0,'effect_unknown':3,'delivery_unknown':3,'unavailable':2,'approval_conflict':2}.get(result['state'],0)),'PROCESS_EXIT')
            return result
        def permit(ticket,mid,txt,dated):
            binding_hash=readonly(path,'SELECT binding FROM group_position WHERE slot=1')[0][0];p=root/('approval-'+ticket);p.mkdir(mode=0o755);p.chmod(0o755);file=p/'approval.json';g=dict(format='de-history-effect/1',approvalId=str(uuid4()),binding=binding_hash,ticket=ticket,messageId=mid,bodySha256=hashlib.sha256(txt.encode()).hexdigest(),action='sales.followup.register',due=dated,expires=frame['approval']['expires']);file.write_bytes(rt.encode(g));file.chmod(0o444);need(os.stat(p).st_uid==0 and (p.stat().st_mode&0o777)==0o755 and (file.stat().st_mode&0o777)==0o444,'APPROVAL_TRAVERSAL');return p
        def accept_one(label,text):
            mid=im.post('A-backup',room,text);o=invoke('offer_'+label);need(o['state']=='offered','OFFER');ticket=o['ticket'];need(invoke('accept_'+label,dict(op='accept',ticket=ticket))==dict(state='accepted',sequence=o['sequence'],ticket=ticket),'ACCEPT');return mid,ticket
        def effect(label,ticket,permitdir=None,mode='execute',kill=False,ro=True):return invoke(label,effect=dict(mode=mode,ticket=ticket),grantdir=permitdir,kill=kill,readonly_business=ro)
        def notice(label,ticket,mode,grant=None,cut=False):return invoke(label,notice=dict(mode=mode,ticket=ticket),replydir=grant,cut_reply=cut)
        def journal():return dbrows(path,'result_reply','ticket,binding,room,root,seq,record,delivery,body_sha,state,im_id')
        def pg_events():return im._query("SELECT count(*) FROM realtime_outbox WHERE payload->>'type'='message.new' AND payload->>'conversationId'=:'r' AND payload->'message'->>'authorId'='A-sales'",r=room)
        def pg_delivery():return im._query("SELECT coalesce(json_agg(json_build_array(delivery::text,company_id,employee_id,conversation_id,root_id,reply_id,reply_sequence,text_sha256)),'[]'::json) FROM de_group_delivery_receipt WHERE company_id='A' AND conversation_id=:'r'",r=room)
        rt.mark('distinct_origins');need(invoke('baseline')==dict(state='initialized',sequence=0),'INIT');txt='@A-sales 请登记销售跟进并告知结果。';m0,t0=accept_one('missing',txt);g=permit(t0,m0,txt,'2027-01-05');effect('pre_insert_fault',t0,g,kill='before-insert');need(notice('unknown_cannot_prepare',t0,'prepare')==dict(state='business_unconfirmed') and not journal() and not pg_delivery() and pg_events()==0,'UNKNOWN_NO_NOTICE');m,t=accept_one('good',txt);g=permit(t,m,txt,'2027-01-06');ok=effect('execute_once',t,g);need(ok['state']=='completed','BUSINESS');work_before=snapshot();need(work_before['entered']==2 and len(work_before['work'])==1,'BUSINESS_ONCE');rt.mark('prepare_only');p=notice('preview',t,'prepare');need(p['state']=='pending','PREPARED');pr=p['proposal'];info=pr['info'];h=hashlib.sha256(pr['text'].encode()).hexdigest();need(pr['ticket']==t and pr['recordId']==ok['recordId'] and pr['group']==room and info['root']==m and h==pr['textSha256'] and pr['text']=='销售跟进已登记，待复核。' and len(journal())==1 and journal()[0][8:]==['pending',None] and not pg_delivery() and pg_events()==0,'PROPOSAL_BINDING');
        def approval(room_id,dirname):
            q=root/dirname;q.mkdir();q.chmod(0o755);a=q/'approval.json';value=dict(format='de-result-notice/1',delivery=p['delivery'],ticket=t,recordId=ok['recordId'],binding=pr['binding'],reply=dict(format='de-explicit-group-reply/1',binding=binding,group=room_id,**info,textSha256=h,expires=frame['approval']['expires']));a.write_bytes(rt.encode(value));a.chmod(0o444);return q
        wrong=approval(im.dm,'not-the-group');right=approval(room,'approved-notice');need(notice('wrong_room',t,'send',wrong)==dict(state='unavailable') and journal()[0][8]=='pending' and not pg_delivery(),'WRONG_ROOM');before=journal();rt.mark('native_commit_then_loss');notice('reply_commit_cut',t,'send',right,True);lost=journal();receipts=pg_delivery();history=im.sql(room);need(lost[0][8:]==['delivery_unknown',None] and len(receipts)==1 and len(history)==3 and history==im.view('A-backup',room) and history[-1]['body']==pr['text'] and history[-1]['author']==emp and history[-1]['quote']==m and pg_events()==1,'COLD_COMMIT');rid=history[-1]['id'];need(receipts==[[p['delivery'],ws,emp,room,m,rid,info['sequence']+1,h]],'NATIVE_RECEIPT');rt.emit('observation',dict(pending=before,unknown=lost,native_receipt=receipts,after_business=work_before));rt.mark('recover_without_post');need(notice('repeat_send_checks_state',t,'send',right)==dict(state='delivery_unknown',delivery=p['delivery']),'NO_REPEAT');need(notice('lookup_only',t,'verify')==dict(state='sent',id=rid),'EXACT_LOOKUP');need(notice('repeat_verify',t,'verify')==dict(state='sent',id=rid) and notice('final_status',t,'status')==dict(state='sent',id=rid),'DONE');final=journal();need(final[0][8:]==['sent',rid] and final[0][:8]==lost[0][:8] and pg_events()==1 and pg_delivery()==receipts and im.sql(room)==history and snapshot()==work_before,'NO_EXTRA_WRITES');base.fixture.fixture_write(im,nonce,'remove_self');need(notice('revoked_verify',t,'verify')==dict(state='unavailable') and journal()==final,'REVOKED');flag.unlink();flat=[x for row in actions for x in row['wire']];need(flat.count('submit:200')==1 and flat.count('lookup:200')==1 and actions[-1]['wire'][-1]=='resume_next:404','WIRE_COUNTS');rt.emit('observation',dict(final=final,final_business=snapshot(),proof=dict(steps=actions,origins=[m0,m],quoted=m,message=rid,seen_by_member=True,outbox=pg_events(),summary_sha=h,room=room,workspace=ws,employee=emp)));
    need(not root.exists(),'TEMP_REMAINS');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',human_posts=2,employee_posts=1,business_rows=1,tool_entries=2,additional_tool_entries_after_prepare=0,send_attempts=1,receipt_queries=1,models=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-4:]]));sys.exit(2)
