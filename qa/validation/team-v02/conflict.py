"""Single-use group conflict checks, loaded only by the private D4 smoke path."""
import json
import importlib.util
from pathlib import Path
import subprocess as sp
import time

QA=Path(__file__).resolve().parent.parent
spec=importlib.util.spec_from_file_location('_commit_fixture',QA/'tenant-conditional-commit/native_case.py')
commit=importlib.util.module_from_spec(spec);spec.loader.exec_module(commit)
SALES='A-sales';OWNER='A-backup';PEER='A-peer'


def check(ok,code):
    if not ok:raise ValueError(code)


def snapshot(im):
    return im._query("""SELECT json_build_object('message',g.revision,'roster',r.revision,'next',k.next_sequence,
        'members',(SELECT json_agg(participant_id ORDER BY participant_id) FROM conversation_members
                   WHERE company_id=g.company_id AND conversation_id=g.conversation_id),
        'staff',(SELECT count(*) FROM messages WHERE company_id=g.company_id AND conversation_id=g.conversation_id
                 AND author_id IN ('A-sales','A-finance')),
        'attachments',(SELECT count(*) FROM messages WHERE company_id=g.company_id AND conversation_id=g.conversation_id
                 AND (attachment IS NOT NULL OR COALESCE(attachments,'[]'::jsonb)<>'[]'::jsonb)),
        'outbox',(SELECT count(*) FROM realtime_outbox WHERE payload->>'type'='message.new'
                  AND payload->>'conversationId'=g.conversation_id AND payload->'message'->>'authorId' IN ('A-sales','A-finance')))
        FROM de_group_clock g JOIN de_group_roster_clock r USING(company_id,conversation_id)
        JOIN conversation_counters k ON k.conversation_id=g.conversation_id
        WHERE g.company_id='A' AND g.conversation_id=:'room'""",room=im.group)


def change(im,nonce,case,mid):
    # The input is never taken from the browser or the administrator.
    if case!='delete':
        commit.fixture.fixture_write(im,nonce,case,mid);return
    h=im._helper
    sql="""DELETE FROM messages WHERE current_database()='t03_test' AND company_id='A'
            AND conversation_id=:'room' AND id=:'mid' AND author_id='A-backup' AND kind='text' RETURNING id;"""
    result=sp.run([*h.AS_POSTGRES,f'{h.PG}/psql','-XAtqw','-h',str(im._directory/'s'),'-p','35432','-d','t03_test',
                   '-v','ON_ERROR_STOP=1','--set=room='+im._id(im.group),'--set=mid='+im._id(mid)],input=sql.encode(),
                  env={**h.CLEAN_ENV,'PGOPTIONS':'-c statement_timeout=3000'},capture_output=True,timeout=5)
    check(result.returncode==0 and result.stdout.decode().splitlines()==[mid],'DELETE_NOT_COMMITTED')


def run(im,nonce,rt,trace,boxes,frame,reply,native):
    check(im._active and im._directory.parent==Path('/tmp') and im._directory.name.startswith('g01-im-') and
          Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','PRIVATE_DB_REQUIRED')
    check(im.sql(im.group)==im.sql(im.dm)==[] and sorted(boxes)==['A-finance','A-sales'],'FRESH_PAIR')
    box=boxes[SALES];cases=[]
    peer_row=im._query("SELECT row_to_json(cm) FROM conversation_members cm WHERE company_id='A' AND conversation_id=:'room' AND participant_id='A-peer'",room=im.group)
    check(peer_row['conversation_id']==im.group and peer_row['participant_id']==PEER and peer_row['company_id']=='A','PEER_SNAPSHOT')
    def wait(read,code,limit=10):
        end=time.monotonic()+limit
        while time.monotonic()<end:
            value=read()
            if value:return value
            time.sleep(.04)
        raise ValueError(code)
    def event(mid,*stages):
        return next((e for e in trace() if e.get('mid')==mid and e['stage'] in stages),None)
    def send(room,text):
        mid=im.post(OWNER,room,text);box.admit(mid,text)
        row=im.sql(room)[-1]
        check(row==dict(id=mid,room=room,body=text,author=OWNER,quote=None),'MEMBER_WRITE')
        return mid
    def inference(mid,tool=False):
        work=wait(lambda:box.take()['work'],'NO_MODEL_WORK',16)
        check(box.calls[-1]==mid and (work['messages'][-1]['role']=='tool')==tool,'MODEL_PHASE')
        reply(ok=dict(work=dict(work,employee=SALES)))
        q=frame();check(set(q)=={'op','employee','id','answer'} and q['op']=='model_finish' and q['employee']==SALES and q['id']==work['id'],'COMPLETION')
        return q
    def history(peer=True):
        db=im.sql(im.group)
        check(im.view(OWNER,im.group)==db and (not peer or im.view(PEER,im.group)==db),'GROUP_HISTORY')
        return db
    def peer_status():return im._api(PEER,'/api/conversations/'+im.group+'/messages',expected=None)[0]
    def compact(rows):return [dict(id=m['id'],author=m['author'],quote=m['quote'],sha=rt.sha(m['body'].encode())) for m in rows]
    rt.mark('private_greeting')
    dm=send(im.dm,'你好！');box.finish(inference(dm))
    greeting=wait(lambda:event(dm,'direct','refused'),'DIRECT_TIMEOUT')
    direct=im.sql(im.dm)
    check(greeting['stage']=='direct' and direct==im.view(OWNER,im.dm) and len(direct)==2 and direct[1]['author']==SALES and
          direct[1]['quote']==dm and direct[1]['id']==greeting['rid'] and im.sql(im.group)==[],'PRIVATE_GREETING')
    rt.emit('observation',{'greeting':dict(root=dm,history=compact(direct))})
    # Test the actual ordinary-member boundary, not just the HTML upload control.
    route='/api/conversations/'+im.group+'/messages'
    denied=native[OWNER].handle(dict(action='rest',method='POST',target=route,body=dict(body='附件不应进入群',attachments=[{}])))
    check(denied['status']==404 and not im.sql(im.group),'ATTACHMENT_DENIAL')
    rt.emit('observation',{'attachment_status':denied['status']})
    for case,verb in [('fresh','查看'),('correction','统计'),('edit','确认'),('delete','核算'),('remove_peer','复核'),('remove_self','汇总')]:
        rt.mark(case);mid=send(im.group,'销售，请'+verb+'本周销售额。'+nonce[-5:])
        before=snapshot(im);box.finish(inference(mid))
        # The second SDK packet can only exist after the read-only tool returned.
        q=inference(mid,True);correction=None;blocked=False
        if case=='correction':
            correction=im.post(OWNER,im.group,'更正：本周报表作废，请停止汇总。',cases[0]['root'])
            row=history()[-1]
            check(row['id']==correction and row['quote']==cases[0]['root']!=mid and row['author']==OWNER,'OTHER_ROOT')
            changed=snapshot(im);box.finish(q)
        elif case=='fresh':
            changed=before;box.finish(q)
        else:
            # The lock starts only after inference. No sleep is used as proof of order.
            with commit.counter_barrier(im,im.group,nonce) as pid:
                box.finish(q);blocked=commit.waits_on_counter(im,pid)
                check(event(mid,'submit') is not None,'NOT_IN_COMMIT')
                change(im,nonce,case,mid);changed=snapshot(im)
        outcome=wait(lambda:event(mid,'posted','refused','rejected'),'NO_OUTCOME')
        after=snapshot(im);submitted=event(mid,'submit')
        item=dict(case=case,root=mid,correction=correction,wait_observed=blocked,before=before,changed=changed,after=after,submit=submitted,outcome=outcome)
        cases.append(item);rt.emit('observation',{'guards':cases})
        check(submitted and (submitted['clock'],submitted['roster'])==(before['message'],before['roster']),'ORIGINAL_BASIS')
        check((before['message']!=changed['message'])==(case in ('edit','delete','correction')) and
              (before['roster']!=changed['roster'])==case.startswith('remove_'),'CHANGED_DOMAIN')
        check(after['staff']==after['outbox']==1 and after['attachments']==0,'DURABLE_COUNTS')
        rows=history(PEER in after['members']);answers=[r for r in rows if r['author'] in boxes]
        check(len(answers)==1 and answers[0]['quote']==cases[0]['root'] and answers[0]['body']=='本周销售额230元。' and answers[0]['author']==SALES,'STALE_REPLY')
        if case=='fresh':
            check(outcome['stage']=='posted' and outcome['rid']==answers[0]['id'] and before['staff']==before['outbox']==0 and
                  after['next']==before['next']+1 and before['roster']==after['roster'] and before['message']!=after['message'],'POSITIVE_CONTROL')
        else:
            check(changed==after and changed['next']==before['next']+int(case=='correction'),'NO_ADVANCE')
            code='DE_GROUP_ROSTER_CHANGED' if case.startswith('remove_') else 'DE_GROUP_CHANGED'
            check(outcome['stage']=='rejected' and outcome['code']==code,'WRONG_CONFLICT')
        if case=='edit':check(rows[-1]['body']=='withdrawn','VISIBLE_EDIT')
        if case=='delete':check(not any(r['id']==mid for r in rows),'VISIBLE_DELETE')
        if case=='remove_peer':
            status=peer_status();check(status in (403,404) and PEER not in after['members'] and SALES in after['members'],'RETIRED_HISTORY')
            # Only restore the same synthetic peer, never a real account. New roster, new original.
            h=im._helper
            res=sp.run([*h.AS_POSTGRES,f'{h.PG}/psql','-XAtqw','-h',str(im._directory/'s'),'-p','35432','-d','t03_test',
                        '-v','ON_ERROR_STOP=1','--set=room='+im._id(im.group),'--set=original='+json.dumps(peer_row)],capture_output=True,timeout=5,
                       env={**h.CLEAN_ENV,'PGOPTIONS':'-c statement_timeout=3000'},
                       input=b"INSERT INTO conversation_members SELECT x.* FROM json_populate_record(NULL::conversation_members, :'original'::json) x WHERE current_database()='t03_test' AND x.conversation_id=:'room' AND x.company_id='A' AND x.participant_id='A-peer' RETURNING participant_id;")
            restored=snapshot(im)
            check(res.returncode==0 and res.stdout.strip()==b'A-peer' and restored['members']==before['members'] and
                  restored['roster']!=after['roster'] and restored['message']==after['message'],'RESTORE_PEER')
            rt.emit('observation',{'peer_removed':dict(status=status,restored=restored)})
    check(SALES not in after['members'],'SALES_STILL_MEMBER')
    error=wait(lambda:next((x for x in trace() if x['stage']=='unavailable' and x.get('code')=='IM_HTTP_404'),None),'STAFF_READ_NOT_REVOKED')
    check(im.sql(im.dm)==direct and not set(r['id'] for r in direct).intersection(r['id'] for r in rows),'CROSS_ROOM')
    rt.emit('observation',{'final_guard':dict(owner_sql_equal=True,peer_status=status,staff_denied=error['code']=='IM_HTTP_404',history=compact(rows))})
