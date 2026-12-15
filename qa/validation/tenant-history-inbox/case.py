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
        for f in ['de-client/distribution/tenant_route_receiver.py','de-client/distribution/tenant_profile_receiver.py',*['de-client/group/'+n for n in ['addressing.mjs','frozen-routing.mjs','installed-routing.mjs','observe-installed-events.mjs','history-position.mjs','history-inbox.mjs','receive-installed-history.mjs']]]:
            p=svc/Path(f).name;p.write_bytes((ROOT/f).read_bytes());p.chmod(0o444)
        svc.chmod(0o555);cmd=w.kernel_root()+['--ro-bind',str(svc),'/svc','--ro-bind',str(node),'/node']
        def install(rev,pol):
            r.save(actor,org,room,dict(revision=rev-1,policy=pol));v=r.freeze(actor,org,room,dict(revision=rev));ap=dict(group=room,route_revision=rev,route_digest=v['digest'],expires=int(time.time())+240);frame=dict(binding=binding,approval=ap);env=RouteRelease(d).seal(actor,org,emp,binding,ap);ack=rt.execute_json(cmd+['--perms','0755','--dir','/home','--perms','0755','--dir','/home/seat','--bind',str(slot.parent),'/home/seat/.weyai-de-profiles','--setenv','HOME','/home/seat','--',*w.DROP,'/usr/bin/python3','-IB','/svc/tenant_route_receiver.py','install'],rt.encode(frame|dict(envelope=env)));return frame,ack
        frame,ack=install(1,policy);position=root/'position';position.mkdir(mode=0o700);os.chown(position,61124,65534);path=position/'group.sqlite';wire=im._directory/'home/route-wire';flag=im._directory/'home/route-window';flag.touch(mode=0o400);os.chown(flag,65534,65534);im._api('A-backup','/api/auth/me');need(wire.read_text()=='other:200\n','METER');wire.unlink();steps=[];pids=set()
        witness=root/'fault';witness.mkdir(mode=0o700);os.chown(witness,61124,65534);rows=[];states=[]
        def cold(stage):
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as q:
                pos=q.execute('SELECT binding,roster,sequence FROM group_position').fetchone();pending=q.execute('SELECT ticket,binding,roster,sequence,id,digest FROM history_pending').fetchall();items=q.execute('SELECT ticket,binding,roster,sequence,id,digest,kind FROM history_inbox ORDER BY sequence').fetchall();need(pos and (path.stat().st_mode&0o777)==0o600 and path.stat().st_uid==61124,'PRIVATE_FILE');obs=dict(stage=stage,cursor=pos[2],pending=[list(v) for v in pending],inbox=[list(v) for v in items]);states.append(obs);rt.emit('observation',{stage:obs});return obs
        def call(command=None,crash=None):
            exe=cmd+['--ro-bind',str(slot),'/profile-slot','--bind',str(position),'/history-position'];extra=[]
            if crash:exe+=['--bind',str(witness),'/fault','--ro-bind',str(HERE/'crash-before-output.mjs'),'/fault-test.mjs'];extra=['--import','/fault-test.mjs']
            boot=frame|dict(device_token=secret,im_base=f'http://127.0.0.1:{im.port}');
            if command is not None:boot['consumer']=command
            # Exclude this fixture member marker; it is not an extra employee request.
            im._api('A-backup','/api/auth/me');end=time.monotonic()+2
            while time.monotonic()<end and (not wire.exists() or not wire.read_text().endswith('other:200\n')):time.sleep(.01)
            need(wire.exists() and wire.read_text().endswith('other:200\n'),'METER_MARK');n=len(wire.read_text().splitlines());
            with sp.Popen(exe+['--',*w.DROP,'/node',*extra,'/svc/receive-installed-history.mjs'],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,env=w.ENV) as child:
                need(child.pid not in pids,'NEW_CHILD');pids.add(child.pid);raw,_=child.communicate(rt.encode(boot),timeout=15);exitcode=child.returncode
            events=wire.read_text().splitlines()[n:];need(events[:2]==['assignment:200','identity:200'] and len(events)==3 and events[2] in ('resume_tail:200','resume_next:200','resume_next:404'),'REAUTH_WIRE');result=json.loads(raw) if raw else None
            if crash:
                proof=json.loads((witness/crash).read_bytes());need(exitcode in (-9,137) and raw==b'' and proof['at']=='before_stdout' and proof['state']==crash,'CRASH_BOUNDARY')
            else:need(result is not None and exitcode==(2 if result['state']=='unavailable' else 0),'EXIT')
            rows.append(dict(op=(command or {'op':'offer'})['op'],crash=crash,exit=exitcode,stdout_empty=not raw,state=result['state'] if result else None,wire=events));return result
        rt.mark('baseline');need(call()==dict(state='initialized',sequence=0),'INITIAL');cold('initial');
        text='同一份离线材料 '+nonce;mid=im.post('A-backup',room,text);rt.mark('offer_interrupted');call(crash='offered');o=cold('offer_crash');need(o['cursor']==0 and len(o['pending'])==1 and o['pending'][0][4]==mid and not o['inbox'],'OFFER_FENCE');ticket=o['pending'][0][0];need(call()==dict(state='offered',sequence=1,ticket=ticket),'SAME_OFFER');
        rt.mark('accept_interrupted');accept=dict(op='accept',ticket=ticket);call(accept,crash='accepted');o=cold('accept_crash');need(o['cursor']==1 and not o['pending'] and len(o['inbox'])==1 and o['inbox'][0][:6]==states[1]['pending'][0] and o['inbox'][0][6]=='text','ACCEPT_ATOMIC');rt.mark('recover_by_receipt');
        discovered=call(dict(op='next',after=0));need(discovered==dict(state='receipt',ticket=ticket,sequence=1),'REDISCOVER');need(call(accept)==dict(state='already_accepted',ticket=ticket,sequence=1),'NO_DUPLICATE');item=call(dict(op='read',ticket=ticket));need(item==dict(state='history',ticket=ticket,message=dict(sequence=1,id=mid,text=text,author='A-backup')),'REHYDRATE');need(call()==dict(state='caught_up',sequence=1),'CAUGHT_UP');o=cold('after_recovery');need(o['inbox']==states[2]['inbox'] and o['cursor']==1,'ONE_INBOX_ROW');
        rt.mark('denied_pending');mid2=im.post('A-backup',room,text);offer2=call();need(offer2['state']=='offered' and offer2['ticket']!=ticket,'NEW_ORIGIN');base.fixture.fixture_write(im,nonce,'remove_self');need(call(dict(op='accept',ticket=offer2['ticket']))==dict(state='unavailable') and call(dict(op='read',ticket=ticket))==dict(state='unavailable'),'STALE_RECEIPT');o=cold('denied');need(o['cursor']==1 and o['inbox']==states[2]['inbox'] and len(o['pending'])==1 and o['pending'][0][4]==mid2,'DENIED_NO_ADVANCE');flag.unlink();sql=im._query("SELECT json_agg(json_build_array(id,sequence,author_id) ORDER BY sequence) FROM messages WHERE company_id='A' AND conversation_id=:'room'",room=room);need(sql==[[mid,1,'A-backup'],[mid2,2,'A-backup']] and im.sql(room)==im.view('A-backup',room),'NATIVE_ROWS');rt.emit('observation',dict(proof=dict(steps=rows,sql=sql,content_sha256=hashlib.sha256(text.encode()).hexdigest(),processes=len(pids),consumer_rows=len(o['inbox']),scope={'org':org,'workspace':ws,'room':room,'employee':emp},route=ack['envelope_sha256'])));
    need(not root.exists(),'TEMP_REMAINS');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',human_posts=2,consumer_receipts=1,pending_unconfirmed=1,employee_posts=0,models=0,tools=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-5:]]));sys.exit(2)
