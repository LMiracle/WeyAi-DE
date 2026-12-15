from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from contextlib import closing
import hashlib,importlib.util,json,os,re,sqlite3,subprocess as sp,sys,time,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];

suite=importlib.util.spec_from_file_location('result_environment',QA/'tenant-result-reply/case.py');env=importlib.util.module_from_spec(suite);suite.loader.exec_module(env);rt=env.rt;w=env.w;need=env.need

def fixture_reply_change(im,nonce,mode,root,reply):
    # No connection string or table name from request data. Only one native receipt-backed synthetic row may change.
    need(mode in ('edit','delete') and im._active and im._directory.parent==Path('/tmp') and im._directory.name.startswith('g01-im-') and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','PRIVATE_SCOPE')
    condition="current_database()='t03_test' AND m.company_id='A' AND m.conversation_id=:'room' AND m.id=:'reply' AND m.quoted_message_id=:'root' AND m.author_id='A-sales' AND m.kind='text' AND EXISTS(SELECT 1 FROM de_group_delivery_receipt rc WHERE rc.reply_id=m.id AND rc.company_id=m.company_id AND rc.employee_id=m.author_id AND rc.conversation_id=m.conversation_id AND rc.root_id=m.quoted_message_id)"
    sql=("UPDATE messages m SET body='amended synthetic notice' WHERE m.body=:'original' AND " if mode=='edit' else "DELETE FROM messages m WHERE m.body='amended synthetic notice' AND ")+condition+' RETURNING m.id;';h=im._helper
    r=sp.run([*h.AS_POSTGRES,f'{h.PG}/psql','-XAtqw','-h',str(im._directory/'s'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1','--set=room='+im._id(im.group),'--set=root='+im._id(root),'--set=reply='+im._id(reply),'--set=original=销售跟进已登记，待复核。'],input=sql.encode(),capture_output=True,env={**h.CLEAN_ENV,'PGOPTIONS':'-c statement_timeout=3000'},timeout=5);need(r.returncode==0 and r.stdout.decode().splitlines()==[reply],'EXACT_FIXTURE_'+mode.upper())
def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce),'ENTRY');rt.seats.preflight();print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);need(Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');env.overlay();rt.mark('private_company')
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
                if cut_reply:
                    need(cut_reply in ('before','after'),'CUT_KIND');exe+=['--bind',str(witness),'/witness','--ro-bind',str(HERE/'cut.mjs'),'/cut.mjs'];extra=['--import','/cut.mjs']
                    if cut_reply=='before':exe+=['--ro-bind',str(marker),'/cut-before-post']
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
            if cut_reply:
                point='after-claim-before-post' if cut_reply=='before' else 'before-local-sent';need(code in (-9,137) and not raw and (witness/point).read_text()==point,'CUT_REPLY');rt.emit('observation',{point:dict(exit=code,empty_stdout=True,wire=seen)})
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
        def prepared(label):
            mid,ticket=accept_one(label,'@A-sales 请登记本组跟进：'+label);grant=permit(ticket,mid,'@A-sales 请登记本组跟进：'+label,'2027-01-08');biz=effect('business_'+label,ticket,grant);need(biz['state']=='completed','COMPLETED_BUSINESS');p=notice('prepare_'+label,ticket,'prepare');pr=p['proposal'];info=pr['info'];need(p['state']=='pending' and pr['group']==room and info['root']==mid and pr['recordId']==biz['recordId'] and pr['ticket']==ticket,'PREPARE_BINDING')
            a=root/('notice-'+label);a.mkdir();a.chmod(0o755);fn=a/'approval.json';value=dict(format='de-result-notice/1',delivery=p['delivery'],ticket=ticket,recordId=biz['recordId'],binding=pr['binding'],reply=dict(format='de-explicit-group-reply/1',binding=binding,group=room,**info,textSha256=pr['textSha256'],expires=frame['approval']['expires']));fn.write_bytes(rt.encode(value));fn.chmod(0o444);return mid,ticket,p['delivery'],a
        def observe(label):
            persisted=im.sql(room);need(im.view('A-backup',room)==persisted,'MEMBER_VS_DB');dbfile=work/'business.sqlite';facts=dict(journal=journal(),receipts=pg_delivery(),outbox=pg_events(),member_matches_sql=True,history=[dict(id=x['id'],quote=x['quote'],author=x['author'],sha256=hashlib.sha256(x['body'].encode()).hexdigest()) for x in persisted],business=snapshot(),business_file_sha256=hashlib.sha256(dbfile.read_bytes()).hexdigest());rt.emit('observation',{label:facts});return facts
        def check_unconfirmed(label,ticket,delivery,grant):
            want=dict(state='delivery_unknown',delivery=delivery);need(notice(label+'_verify',ticket,'verify')==want and notice(label+'_send_again',ticket,'send',grant)==want,'UNRESOLVED_'+label.upper());need(actions[-2]['wire'].count('lookup:404')==1 and not any(x.startswith('submit:') for a in actions[-2:] for x in a['wire']),'OBSERVATION_ONLY')
        rt.mark('never_dispatched');need(invoke('baseline')==dict(state='initialized',sequence=0),'BASELINE');m1,t1,d1,a1=prepared('undispatched');pre=observe('before_first_cut');notice('cut_before_post',t1,'send',a1,'before');never=observe('no_post');need(never['journal'][0][8:]==['delivery_unknown',None] and not never['receipts'] and never['outbox']==0 and [h['id'] for h in never['history']]==[m1] and never['business']==pre['business'] and 'submit:200' not in actions[-1]['wire'],'UNSENT_FACTS');check_unconfirmed('unsent',t1,d1,a1);need(observe('no_post_after_check')==never,'UNSENT_READ_ONLY')
        rt.mark('committed_basis');m2,t2,d2,a2=prepared('amended');pre2=observe('before_second_cut');notice('cut_after_post',t2,'send',a2,'after');committed=observe('before_edit');rc=committed['receipts'];need(len(rc)==1 and rc[0][:5]==[d2,ws,emp,room,m2] and rc[0][6]==3 and len(committed['history'])==3 and committed['outbox']==1 and committed['business']==pre2['business'],'ORIGINAL_COMMIT');rid=rc[0][5];need(committed['history'][-1]==dict(id=rid,quote=m2,author=emp,sha256=rc[0][7]) and all(j[8:]==['delivery_unknown',None] for j in committed['journal']),'UNCONFIRMED_ORIGINAL');
        rt.mark('edited_before_lookup');fixture_reply_change(im,nonce,'edit',m2,rid);edited=observe('edited');need(edited['receipts']==rc and len(edited['history'])==3 and edited['history'][:-1]==committed['history'][:-1] and edited['history'][-1]==dict(id=rid,quote=m2,author=emp,sha256=hashlib.sha256(b'amended synthetic notice').hexdigest()) and edited['history'][-1]['sha256']!=rc[0][7],'EDITED_PROOF');check_unconfirmed('edited',t2,d2,a2);need(observe('edited_after_check')==edited,'EDIT_READ_ONLY');
        rt.mark('deleted_before_lookup');fixture_reply_change(im,nonce,'delete',m2,rid);deleted=observe('deleted');need(deleted['receipts']==[] and deleted['history']==committed['history'][:-1] and deleted['outbox']==1,'CASCADE');check_unconfirmed('deleted',t2,d2,a2);final=observe('deleted_after_check');need(final==deleted and final['business']==pre2['business'] and final['business']['entered']==2 and len(final['business']['work'])==2 and final['business_file_sha256']==pre2['business_file_sha256'] and final['journal']==committed['journal'],'NO_REPLAY');flag.unlink();flat=[x for a in actions for x in a['wire']];need(flat.count('submit:200')==1 and flat.count('lookup:404')==3 and not any(x=='lookup:200' for x in flat),'WIRE_FINAL');rt.emit('observation',dict(proof=dict(steps=actions,roots=[m1,m2],deliveries=[d1,d2],tickets=[t1,t2],reply=rid,scope=dict(workspace=ws,employee=emp,room=room),route=ack['envelope_sha256'])));
    need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',human_posts=2,distinct_deliveries=2,original_employee_posts=1,remaining_employee_messages=0,receipt_404s=3,lookup_200s=0,recovery_post_attempts=0,recovery_tool_entries=0,model_calls=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-4:]]));sys.exit(2)
