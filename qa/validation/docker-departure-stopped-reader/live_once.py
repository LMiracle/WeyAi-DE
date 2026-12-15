"""Fresh QA employee, one limited lab stop, genuine post-stop reader. No native retirement or product cleanup."""
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime,timezone
import hashlib,json,os,secrets,sys,time
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];PRE=HERE.parent/'docker-departure-scene';sys.path[:0]=[str(PRE),str(ROOT/'de-server/tenant')]
import run as scene
from observe import control,need,im_equal,EMPTY_MODEL
from docker_runtime_docker import Desktop,gate as seat_lock
from docker_departure_stop import ExactProcess,provision_journal,stop_once,status
from docker_departure_attestation import _stamp,_observation
from store import canon,digest
UNIT='qa/verification/runs/docker-departure.stopped-reader.v1/1ae30ff83ff158b5812429939ba1cd1c8f6f13b6cb9be3e1cb1107f61603a9c1'
GATE='docker-departure.stopped-reader-real-employee.v1';SCOPE='One disposable paired DSH worker; local fixture consent to stop that worker only. No live native writer lease or signing, no helper execution, no IM revoke/offboarding or employee volume removal.'

def main():
    load=lambda p:json.loads(p.read_bytes());sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest();u=ROOT/UNIT;u0=load(u/'start.json');u1=load(u/'result.json');need(u1['status']=='PASS' and u1['exit_code']==0 and u1['start_sha256']==sha(u/'start.json') and all(sha(ROOT/p)==h for p,h in u0['identity']['inputs'].items()),'UNREVIEWED_READER');(adapter,employees,runtime,departure,delivery,problem,ctx,base,im,pin,prefix,relay_image,scenecls,wait)=scene.load_runtime();engine,private=scene.engine_class(base,prefix,relay_image,wait)
    class Scene(private,scenecls):pass
    d=engine();scene.admit(d,ctx,im,relay_image);pins=scene.input_pins()|{scene.rel(Path(__file__)):sha(Path(__file__))};claim=digest(canon([GATE,scene.IMAGE,u1['fingerprint'],d.id]).encode());folder=HERE/'runs'/claim;folder.parent.mkdir(exist_ok=True)
    try:folder.mkdir()
    except FileExistsError:print('NO_REPLAY '+claim);return 3
    proof=dict(dir=folder,claim=claim,scope=SCOPE,image=scene.IMAGE,engine=d.id);inn=[];error=None;cleanup=False;tmp=None;phase='start';report=lambda n,o:scene.write_new(folder/n,o)
    def event(n,o):
        nonlocal phase
        phase=n;data=dict(stage=n,at=scene.now(),**o);report('checkpoint-%02d.json'%len(inn),data);inn.append(n)
    report('start.json',dict(gate=GATE,scope=SCOPE,at=scene.now(),claim=claim,reviewed=UNIT,command='py -3 -IB -X utf8 qa/validation/docker-departure-stopped-reader/live_once.py',inputs=pins,docker_run=d.run_id));count=0
    try:
        scratch=Path(os.environ['LOCALAPPDATA'])/'hermes/cache/scratch';need(scratch.is_dir(),'SCRATCH')
        with TemporaryDirectory(dir=scratch,prefix=d.run_id+'-') as tm:
            tmp=Path(tm)
            try:
                s=Scene(d,tmp,proof.setdefault('fixture',{}));store=employees(tmp/'tenant.sqlite');dl=delivery(store);rt=runtime(dl)
                org,before,snap,_=scene.prepare_employee(s,d,store,dl,rt,ctx,prefix,relay_image,wait,event,proof);bind=proof['setup']['binding'];t=adapter(dict(bind));cid=snap['container_id'];dep=snap['deployment'];expected_public=before['volumes']['content']['boot']['public'];dt=Desktop(d.id);journal=tmp/'host-stop.sqlite';provision_journal(journal);rid=secrets.token_hex(16);gid=secrets.token_hex(16)
                need(cid in d.containers and cid not in d.old and before['worker']['id']==cid and dep['tenant']==org==d.name('org') and dep['host']==d.name('host') and dep['employee']=='A-sales' and snap['image_id']==scene.IMAGE and d.check_container(cid)['running'],'NOT_NEW_PRIVATE_EMPLOYEE');event('PERMIT_TEST_STOP',dict(request_id=rid,grant_id=gid,container_id=cid,resources_sha256=snap['resources_sha256']))
                def consent(x,request,grant):
                    return request==rid and grant==gid and canon(x)==canon(snap) and d.check_container(cid) is not None
                def running_snapshot():
                    return dict(deployment=dep,**t.departure_snapshot({k:dep[k] for k in ('tenant','workspace','employee','host','instance')},dep['revision'],dep['digest'],computer=dep['computer'],room=dep['room'],expected_public=expected_public))
                process=ExactProcess(dt,running_snapshot);actual_stop=process.stop
                def send(exact):
                    nonlocal count
                    need(exact==cid and count==0 and status(journal,snap,rid,gid)=={'state':'unknown'},'STOP_NOT_CLAIMED');count+=1;event('STOP_DISPATCH',dict(container_id=exact));actual_stop(exact)
                process.stop=send
                with seat_lock(t._seat):
                    saved=stop_once(journal,snap,rid,gid,consent,process);proof['stop']=saved;report('stop.json',saved);need(saved['state']=='stopped' and count==1,'STOP_UNCONFIRMED')
                    opened=time.time_ns();v=t.stopped_reader(snap,expected_public=expected_public)(cid);closed=time.time_ns();proof['stopped_observation']=v;report('observed.json',v);g={'engine_id':d.id,'relay_id':bind['relay_id'],'relay_started_at':before['relay']['started_at']};_observation(v,snap,g,saved,opened,closed,_stamp(saved['finished_at'],'BAD_FINISH'));event('ATTESTOR_PHYSICAL_CHECK',dict(container_id=cid,resources_sha256=v['resources_sha256']))
                # Independently inspect only the owned exact worker and named volume metadata; preserve the native roster.
                fact=d.check_container(cid);need(fact and not fact['running'] and fact['started_at']==saved['started_at'] and fact['image']==snap['image_id'],'INDEPENDENT_EXIT');roles={};
                for role,old in before['volumes']['roles'].items():
                    vol=old['volume'];name=vol['Name'];d.check_volume(name);out=json.loads(d.raw('volume','inspect','--format','[{{json .Name}},{{json .CreatedAt}},{{json .Mountpoint}}]',name));need(out==[name,vol['CreatedAt'],vol['Mountpoint']],'VOLUME_DRIFT');roles[role]=out[:2]
                im_after=s.snapshot();im_equal(before['im'],im_after);wire=s.wire_events();prior=before['wire'];need(wire[:len(prior)]==prior and all(x==['/api/computers/heartbeat',200] for x in wire[len(prior):]),'UNEXPECTED_NATIVE_WRITE');need(s.model()==EMPTY_MODEL and im_after['messages']==0 and before['server']==control(store.path),'UNEXPECTED_BUSINESS_EFFECT');need(pins==scene.input_pins()|{scene.rel(Path(__file__)):sha(Path(__file__))},'INPUT_DRIFT');proof['independent']=dict(volume_facts=roles,sibling_unchanged=before['im']['employees']['A-finance']==im_after['employees']['A-finance'],no_native_retirement=True,worker_exited=True,container_preserved=True,model_calls=0,messages=0);event('INDEPENDENT_READBACK',proof['independent'])
            finally:
                raw=d.cleanup();proof['cleanup']={k:raw[k] for k in ('remaining_labeled','cleanup_failures','shared_unchanged','shared_volume_ids_unchanged')};cleanup=raw['shared_unchanged'] and raw['shared_volume_ids_unchanged'] and not (raw['remaining_labeled'] or raw['cleanup_failures']);need(cleanup,'TEARDOWN_UNVERIFIED')
    except (Exception,KeyboardInterrupt) as exc:
        error=scene.error(exc);import traceback;proof['sites']=[f'{Path(fr.filename).name}:{fr.lineno}' for fr in traceback.extract_tb(exc.__traceback__)[-7:]]
    ok=error is None and cleanup and tmp and not tmp.exists();proof.pop('dir');proof.pop('before',None);proof.update(status='PASS_STOPPED_OBSERVATION' if ok else 'FAIL',exit=0 if ok else 2,stop_dispatches=count,error=error,phase=phase,scratch_removed=bool(tmp and not tmp.exists()),stages=inn,at=scene.now());report('result.json',proof);print(json.dumps(dict(status=proof['status'],exit=proof['exit'],error=error,stop_dispatches=count,phase=phase,receipt=scene.rel(folder/'result.json'))));return proof['exit']
if __name__=='__main__':raise SystemExit(main())
