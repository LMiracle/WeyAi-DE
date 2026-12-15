"""Isolated native member turn after the candidate's retained-data read. No external model."""
from contextlib import contextmanager
from pathlib import Path
import hashlib,os,time
import scenario as rt
need=rt.need

def observe_process(active,state):
    matches=[];exe=active/rt.seats.EXE
    for p in Path('/proc').iterdir():
        if not p.name.isdecimal():continue
        try:
            path=p/'exe';st=path.stat()
            if not os.path.samestat(st,exe.stat()):continue
            # Same executable is not enough. Bind this process's mounted /state to this worker.
            if not os.path.samefile(p/'root/state',state):continue
            uid=[int(x) for x in next(l for l in (p/'status').read_text().splitlines() if l.startswith('Uid:')).split()[1:]]
            need(uid==[rt.w.UID]*4,'SDK_UID');matches.append(dict(pid=int(p.name),image=[st.st_dev,st.st_ino],sha256=rt.w.file_sha(path),live_ns=time.monotonic_ns()))
        except (FileNotFoundError,PermissionError,ProcessLookupError):continue
    need(len(matches)==1,'LIVE_IMAGE_NOT_UNIQUE');return matches[0]

def run(root,active,slot,reg,profile,im,device,seat,candidate,reader):
    root=root/'employee';root.mkdir(mode=0o700)
    computer,token=device;before=rt.device_state(im,computer);n=rt.heartbeat_count(im);requests=[];live=[];state=root/'state';prior=rt.check_packet
    def packet(data,profile,credentials=()):
        report=prior(data,profile,credentials);live.append(observe_process(active,state));return report
    rt.check_packet=packet
    try:
        with rt.model(profile,(token,*im._tokens.values()),requests) as port:
            boot=reg|dict(computer=computer,device_token=token,room=im.dm,im_base=f'http://127.0.0.1:{im.port}',model_base=f'http://127.0.0.1:{port}/v1')
            with rt.worker(root,active,slot,boot) as events:
                ready=events.read(35);required=dict(event='ready',tenant=seat['tenant'],workspace=seat['workspace'],employee=seat['employee'],computer=computer,revision=reg['revision'],digest=seat['profile'],room=im.dm,heartbeat=True);need(ready==required,'SEAT_READY');socket=rt.online_status(state,ready);after=rt.device_state(im,computer);delta=rt.heartbeat_count(im)-n
                need(delta>=1 and before['last_seen']<after['last_seen'] and after['status']=='online' and after['daemon_version']=='weyai-tenant/1' and all(before[k]==after[k]==seat[k] for k in ('employee','workspace','computer')),'FRESH_DEVICE');need(not requests and im.sql(im.dm)==im.view(rt.OWNER,im.dm)==[],'UNSOLICITED_TURN');rt.emit('observation',dict(heartbeat=dict(before=before,after=after,count=delta,socket=socket)))
                mid=im.post(rt.OWNER,im.dm,rt.QUESTION);posted=events.read(80);need(posted['event']=='posted' and posted['origin']==mid and posted['sdk_exit']==0 and len(live)==1 and len(requests)==1 and requests[0]['status']=='accepted','TURN');rows=im.sql(im.dm);member=im.view(rt.OWNER,im.dm);rid=posted['reply'];need(rows==member==[dict(id=mid,room=im.dm,author=rt.OWNER,body=rt.QUESTION,quote=None),dict(id=rid,room=im.dm,author=rt.EMPLOYEE,body=rt.ANSWER,quote=mid)],'QUOTE');need(live[0]['sha256']==candidate['sha256'] and live[0]['image']==[reader['device'],reader['ino']],'SAME_EXECUTABLE');rt.emit('observation',dict(live_turn=dict(process=live[0],posted=posted,packets=requests,sql=rows,member=member)))
                return dict(seat=seat,candidate=dict(version=reader['cli'],sha256=live[0]['sha256']),image=live[0]['image'],live_ns=live[0]['live_ns'],heartbeat_200=delta,seen_before=before['last_seen'],seen_after=after['last_seen'],socket_verified=True,origin=mid,reply=rid,member_quote=member[1]['quote'],sql_quote=rows[1]['quote'],model_calls=len(requests))
    finally:rt.check_packet=prior
