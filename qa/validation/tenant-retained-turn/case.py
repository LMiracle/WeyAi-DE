"""One private WSL company. First normal worker writes; second normal worker cold-reads and departs."""
from contextlib import closing,ExitStack
from hashlib import sha256
import json,os,re,sqlite3,sys,time,traceback
from pathlib import Path
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];D=QA/'tenant-departure';sys.path.insert(0,str(D));import fixture as f
dep=f.load('retained_departure',D/'scenario.py');rt=f.rt;need=f.need;obs=lambda k,v:rt.emit('observation',{k:v});H=lambda b:sha256(b).hexdigest()

def facts(seat,origin,reply,credential_markers):
    dbp=seat.state/'progress.sqlite';keys=sorted(x.name for x in seat.state.iterdir());need(set(keys)=={'progress.sqlite','online.sock','worker.lock'},'STATE_EXTRA');
    with closing(sqlite3.connect(dbp.as_uri()+'?mode=ro',uri=True)) as db:
        rows=db.execute('SELECT origin,reply,seq,binding,profile,digest,body FROM kept_turns').fetchall();status=db.execute('SELECT origin,reply,state FROM retention_status').fetchall();anchor=db.execute('SELECT id,seq FROM anchor').fetchall();claims=db.execute('SELECT id FROM claims').fetchall();need(len(rows)==1 and status==[(origin,reply,'retained')] and claims==[(origin,)],'NO_ARCHIVE');mid,rid,seq,scope,profile,digest,raw=rows[0];need((mid,rid)==(origin,reply) and anchor==[(reply,seq)] and scope==rt.encode([seat.cfg['target'],seat.computer,seat.room,f.OWNER]).decode() and profile==seat.digest and digest==H(raw),'ARCHIVE_SCOPE');lines=[json.loads(x) for x in raw.splitlines()];head=lines[0];typed=[e['type'] for e in lines[1:]];need(head['type']=='session' and head['version']==4 and head['id']=='de-'+H(rt.encode([f.ORG,seat.employee,seat.room]))[:24] and head['cwd'].startswith('/state/tmp'),'ACTUAL_DSH_LOG');need(typed.count('turn/start')==typed.count('turn/end')==typed.count('assistant/message')==1,'TURN_COUNT');usr,=[e['data'] for e in lines if e['type']=='user/message' and e['data']['source']['kind']=='user'];ans,=[e['data']['message'] for e in lines if e['type']=='assistant/message'];need(usr['content']==[dict(type='text',text=rt.QUESTION)] and ''.join(x['text'] for x in ans['content'])==rt.ANSWER,'ARCHIVE_TEXT');need(all(x.encode() not in raw for x in credential_markers if x),'PRIVATE_MARKER');return dict(origin=mid,reply=rid,sequence=seq,scope_sha256=H(scope.encode()),sha256=digest,bytes=len(raw),session=head['id'],sdk_message=usr['id'],state_files=keys,uid=dbp.stat().st_uid,mode=dbp.stat().st_mode&0o777,profile_sha256=profile,questions=1,replies=1)

def exercise(root,first,second,store,profile,im,requests,mode,launcher):
    from tenant_activation import CHECKS
    need(mode=='api' and launcher=='strict' and im.sql(im.dm)==[],'PRIVATE_TARGET');_,room=im._api(f.PEER_OWNER,'/api/conversations/direct',method='POST',body={'otherId':f.PEER},expected=201);peer_room=im._id(room['id']);im._verify_room(peer_room,'direct',(f.PEER,f.PEER_OWNER));need(peer_room!=im.dm,'ROOM');devices=[rt.w.enrolled(im,dict(tenant=f.WORKSPACE,employee=s.employee,host=rt.HOST if s is first else rt.HOST+'-neighbor')) for s in (first,second)];tokens=[d[1] for d in devices]+list(im._tokens.values());markers=[*tokens,profile.fields['memory']]
    with rt.model(profile,tuple(tokens),requests) as port:
        for seat,(computer,token),room in zip((first,second),devices,(im.dm,peer_room)):
            seat.checks=CHECKS;seat.register(computer,token,room,im.port,port)
        f.private_file(first.registry/(first.key+'.im-manage'),im.owner.encode());f.private_file(first.registry/(first.key+'.im-member'),im._tokens[f.OWNER].encode());f.private_file(first.registry/f'workspace-{f.WORKSPACE}.im-retire.lock',b'');need(not first.state.exists() and not second.state.exists(),'FRESH_STATE');first.state.parent.mkdir(mode=0o700);os.chown(first.state.parent,first.uid,rt.GID);seed=root/'initial-launch';seed.mkdir();registration=first.approval;boot={k:v for k,v in first.cfg.items() if k!='user'}|dict(public=registration['public'],device_token=devices[0][1]);active=first.jail/'opt/weyai-de/tenant-runtime/active';rt.mark('normal_turn')
        with rt.worker(seed,active,first.slot,boot,fresh_state=first.state) as events:
            ready=events.read(35);need(ready['event']=='ready' and ready['room']==im.dm and not requests,'FIRST_READY');origin=im.post(f.OWNER,im.dm,rt.QUESTION);posted=events.read(80);obs('posted',posted);need(posted.get('event')=='posted' and posted['origin']==origin,'POST');reply=posted['reply'];transcript=dep.history(im,im.dm);need(transcript[1]['id']==reply and transcript[1]['quote']==origin,'NATIVE_LINK');saved=facts(first,origin,reply,markers);obs('archived',saved);p0=events.proc;need(len(requests)==1,'ONE_MODEL')
        need(p0.poll() is not None,'FIRST_NOT_EXITED');rt.mark('restart_same_state');
        with ExitStack() as stack:
            for s in (first,second):
                stack.enter_context(s.broker(True))
                need(s.runtime.activate(f.ADMIN,f.ORG,s.employee,seen=s.digest)==dict(state='start_requested',digest=s.digest),'START_ACK')
                if s is first:
                    # A stopped listener's socket inode may remain. Observe the replacement
                    # worker's *committed* cold read before asking its real presence endpoint.
                    deadline=time.monotonic()+30
                    while time.monotonic()<deadline:
                        with closing(sqlite3.connect((s.state/'progress.sqlite').as_uri()+'?mode=ro',uri=True)) as db:
                            if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='retention_boot'").fetchone() and db.execute('SELECT state,digest FROM retention_boot').fetchall()==[('readable',saved['sha256'])]:break
                        time.sleep(.1)
                    else:raise ValueError('COLD_COMMIT_TIMEOUT')
                    while time.monotonic()<deadline:
                        if s.call('presence',s.cfg['target'],1,s.digest).get('im_online') is True:break
                        time.sleep(.1)
                    else:raise ValueError('RESTART_PRESENCE_TIMEOUT')
                s.ready()
            proc,peer=[f.worker_identity(s) for s in (first,second)];need(first.state.stat().st_uid==saved['uid'] and facts(first,origin,reply,markers)==saved and len(requests)==1 and dep.history(im,im.dm)==transcript,'COLD_READBACK');
            with closing(sqlite3.connect((first.state/'progress.sqlite').as_uri()+'?mode=ro',uri=True)) as db:boot_fact=db.execute('SELECT state,digest FROM retention_boot WHERE k=1').fetchall()
            need(boot_fact==[('readable',saved['sha256'])],'NO_COLD_CHECK');obs('cold',dict(boot=boot_fact,claims=1,requests=len(requests),history_ids=[x['id'] for x in transcript],first_exit=p0.returncode,worker=proc,peer=peer));peerfiles=f.snapshot(second.home);peerreg=f.identity(second.registry/(second.key+'.json'));peerdev=f.identity(second.registry/(second.key+'.device'));parents={x:f.identity(x) for x in (first.home,first.base,first.state.parent,first.registry)};peer_before=dep.lifecycle(im,second);rt.mark('retire_retained_seat');dep.trigger(root,first,'api');dep.observe_after(im,first,second,store,devices,proc,peer,peerfiles,peerreg,peerdev,parents,peer_before,transcript);need(not (first.state/'progress.sqlite').exists() and len(requests)==1,'ARCHIVE_REMAINS');obs('archive_gone',dict(sha256=saved['sha256'],db_absent=True,sibling_intact=True,retained_im_rows=len(transcript)))
    return dict(status='PASS',retained=1,cold_model_calls=0,departure_writes=1,scripted_model_calls=len(requests),formal_release=False)
if __name__=='__main__':
    try:dep.exercise=exercise;dep.run_in_seat_network(*sys.argv[1:],'api','strict')
    except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e),sites=[f'{Path(i.filename).name}:{i.lineno}' for i in traceback.extract_tb(e.__traceback__)[-6:]]));sys.exit(2)
