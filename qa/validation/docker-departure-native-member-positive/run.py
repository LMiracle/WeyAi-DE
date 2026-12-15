"""One authorized positive paged native read. Never reopen its claim; no old helper business runs."""
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
from queue import Queue,Empty
from threading import Thread
import json,os,re,secrets,shutil,subprocess as sp,sys,tempfile
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];OUT=HERE/'approved-unix-read-01';AUTH=OUT/'authorization.json';TEN=ROOT/'de-server/tenant';DE=ROOT/'de-im/retirement-fence';KEY='qa.weyai.de.native-member-positive';CLI=['docker','--context','desktop-linux'];clock=lambda:datetime.now(timezone.utc).isoformat();sha=lambda p:sha256(p.read_bytes()).hexdigest();hx=lambda x,n:isinstance(x,str) and re.fullmatch('[0-9a-f]{%d}'%n,x)
FILES=[*(HERE/n for n in ('positive.mts','child.mts','consume.py','boot.sh')),*(DE/'member-entry'/n for n in ('listener.mjs','mount-native.mts')),*(DE/'evidence'/n for n in ('history_reader.sql.in','history_rows.sql')),*(TEN/n for n in ('docker_history_member.py','docker_departure_history_projection.py','docker_runtime_docker.py','store.py'))]
COMMON=['--pull=never','--read-only','--network=none','--cap-drop=ALL','--security-opt=no-new-privileges:true','--ulimit=core=0:0','--log-driver=none','--no-healthcheck','--restart=no','--user=11001:11001','--cgroupns=private','--ipc=private']
def need(ok,code):
    if not ok:raise ValueError(code)
def seal(p,x):
    with p.open('x',encoding='utf8') as f:json.dump(x,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
def dock(*args):
    r=sp.run(CLI+list(args),capture_output=True,timeout=35);need(r.returncode==0,'DOCKER_'+args[0].upper());return r.stdout.decode().strip()
def main():
    need(sha(AUTH)=='bfd109facb2ae75a6b71bffe1664cf642fcc467a61bfc631c462fc635ee93f43','APPROVAL_PIN');auth=json.loads(AUTH.read_bytes());IM=auth['native_image'];PY=auth['python_substrate'];need(auth['decision']=='批准' and auth['max_scenes']==auth['max_member_reads']==1,'APPROVAL');
    if (OUT/'claim.json').exists() or (OUT/'result.json').exists():print('NO_REPLAY');return 3
    files=FILES+[AUTH,Path(__file__),ROOT/'de-im/upstream.lock.json'];pins=lambda:{f.relative_to(ROOT).as_posix():sha(f) for f in files};inputs=pins();need(all(sha(ROOT/k)==v for k,v in auth['historical'].items()),'PRIOR_DRIFT');tag=secrets.token_hex(8);prefix='weyde-page-'+tag;selector=KEY+'='+tag;vol=prefix+'-bridge';owned={};tmp=None;p=None;stage='preflight';err=None;errors=[];events=[];results={};attempt=0;bridge=False
    seal(OUT/'claim.json',dict(time=clock(),tag=tag,engine=auth['engine'],inputs=inputs,scope=auth['scope'],command='python3 -IB -X utf8 qa/validation/docker-departure-native-member-positive/run.py',max_attempts=1));
    def step(s):
        nonlocal stage;stage=s;events.append(s);seal(OUT/('step-%02d.json'%len(events)),dict(stage=s,at=clock()))
    def peers():return set(dock('container','ls','-aq','--no-trunc','--filter','label='+selector).split())
    def volumes():return set(dock('volume','ls','-q','--filter','label='+selector).split())
    def ci(cid):return json.loads(dock('container','inspect',cid))[0]  # only an exact fresh fixture ID, never retained
    def verify(cid,role,image,entry,cmd,mounts):
        o=ci(cid);h=o['HostConfig'];c=o['Config'];need((o['Id'],o['Name'],o['Image'],c['Labels'].get(KEY),c['User'],c['Entrypoint'],c['Cmd'])==(cid,'/'+prefix+'-'+role,image,tag,'11001:11001',[entry],cmd),'IDENTITY');need(h['ReadonlyRootfs'] and not h['Privileged'] and h['NetworkMode']=='none' and not h['PortBindings'] and not h['PublishAllPorts'] and not h.get('CapAdd') and h['CapDrop']==['ALL'] and h['SecurityOpt']==['no-new-privileges:true'] and h['LogConfig']['Type']=='none' and h['RestartPolicy']['Name']=='no','SANDBOX'); actual={(x['Type'],(x.get('Name') if x['Type']=='volume' else x['Source'].replace('\\','/').casefold()),x['Destination'],x['RW']) for x in o['Mounts']}; need(actual==mounts,'MOUNTS');return o
    def mk(role,image,entry,cmd,mounts,args):
        cid=dock('container','create','-i','--name',prefix+'-'+role,'--label',selector,*COMMON,*args,'--entrypoint='+entry,image,*cmd);need(hx(cid,64) and cid in peers(),'OWNED_ID');owned[role]=(cid,image);verify(cid,role,image,entry,cmd,mounts);return cid
    try:
        step('check_pins_and_empty_scope');need(dock('context','inspect','desktop-linux','--format','{{.Endpoints.docker.Host}}')=='npipe:////./pipe/dockerDesktopLinuxEngine' and dock('info','--format','{{.ID}}')==auth['engine'],'LOCAL_ENGINE');need(not peers() and not volumes(),'COLLISION');need(all(json.loads(dock('image','inspect','--format','[{{json .Id}},{{json .Os}},{{json .Architecture}},{{json (index .Config "Volumes")}}]',i))==[i,'linux','amd64',None] for i in (IM,PY)),'IMAGE');need(vol not in dock('volume','ls','-q').split(),'VOLUME_COLLISION')
        tmp=tempfile.TemporaryDirectory(prefix=prefix+'-',dir=Path.home()/'AppData/Local/hermes/cache/scratch');td=Path(tmp.name)
        for f in FILES:shutil.copyfile(f,td/f.name)
        need(all(sha(td/f.name)==inputs[f.relative_to(ROOT).as_posix()] for f in FILES),'STAGE_DRIFT')
        step('create_private_tmpfs_and_two_unstarted_containers');opts=dict(type='tmpfs',device='tmpfs',o='size=2m,mode=0700,uid=11001,gid=11001,noexec,nosuid,nodev');need(dock('volume','create','--driver=local','--label',selector,*['--opt='+k+'='+v for k,v in opts.items()],vol)==vol,'BRIDGE');bridge=True;vf=json.loads(dock('volume','inspect',vol))[0];need(vf['Name']==vol and vf['Options']==opts and vf['Labels']=={KEY:tag} and vf['Driver']==vf['Scope']=='local','BRIDGE_IDENTITY');src=td.as_posix();mount=['--mount','type=bind,source='+src+',target=/input,readonly,bind-recursive=disabled'];vbind='type=volume,source='+vol+',target=/bridge,volume-nocopy';ms={('bind',src.casefold(),'/input',False)};cid=mk('native',IM,'/bin/bash',['/input/boot.sh',tag],ms|{('volume',vol,'/bridge',True)},[*mount,'--mount',vbind,'--pids-limit=128','--tmpfs','/work:exec,mode=0700,size=768m,uid=11001,gid=11001','--tmpfs','/tmp:mode=1777,size=32m']);rid=mk('reader',PY,'/usr/bin/python3.12',['-IB','/input/consume.py'],ms|{('volume',vol,'/bridge',False)},[*mount,'--mount',vbind+',readonly','--pids-limit=32']);need(peers()=={cid,rid},'SCOPE_DRIFT')
        step('start_synthetic_workspace_and_native_unix_entry');p=sp.Popen(CLI+['container','start','-ai',cid],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL);q=Queue()
        def collect():
            try:
                for line in p.stdout:
                    if line.startswith(b'{'):q.put(json.loads(line))
            finally:q.put(None)
        Thread(target=collect,daemon=True).start()
        def frame():
            for _ in range(20):
                try:x=q.get(timeout=55)
                except Empty:raise ValueError('NATIVE_TIMEOUT') from None
                need(type(x) is dict,'NATIVE_PIPE_CLOSED');
                if 'failed' in x:
                    results['native_error']={k:x[k] for k in ('failed','reason') if type(x.get(k)) is str and re.fullmatch('[A-Za-z0-9_]{1,80}',x[k])};raise ValueError('NATIVE_FAILURE')
                if 'stage' in x:
                    need(x['stage'] in ('seed_new_workspace','restricted_native_and_independent_sql_roles','ready_for_one_member_dispatch','read_independent_sql_and_post_state'),'STAGE');results.setdefault('native_stages',[]).append(x['stage']);continue
                return x
            raise ValueError('TOO_MANY_FRAMES')
        ready=frame();need(ready.get('ready') is True and ready['scope']['workspace']=='ws-'+tag and ci(cid)['State']['Running'] and ci(rid)['State']['Status']=='created' and inputs==pins(),'READINESS');step('single_member_read');attempt=1
        c=sp.run(CLI+['container','start','-ai',rid],input=json.dumps(ready).encode(),capture_output=True,timeout=45);ready.clear();reader_state=ci(rid)['State'];results['reader_exit']=[c.returncode,reader_state['ExitCode'],reader_state['Status']];out=json.loads(c.stdout or b'{}');
        # Always independently observe the reached wire and DB state after the one dispatch.
        p.stdin.write(b'readback\n');p.stdin.flush();r=frame();need(r.get('report') is True,'NO_READBACK');report_keys=('scope','rows_hash','first','last','full_hash','preview_hash','before','after','models','sql_rows','sql_quotes','audit','counts','socket_absent');results['native']={k:r[k] for k in report_keys};need(results['reader_exit']==[0,0,'exited'] and not c.stderr and 'result' in out,'READER_REFUSED');results['member']=out
        step('compare_scoped_sql_member_wire_and_storage');need(r['before']==r['after'] and hx(r['before'],64) and r['models']==0 and r['socket_absent'],'DB_CHANGED');need(r['counts']=={'denied':0,'native':4} and r['audit']==[{'route':k,'status':200} for k in ('principal','history','history_before_2','principal')],'NATIVE_WIRE');need(out['result']=={'messages':101,'quoted_messages':1,'history_sha256':r['rows_hash']} and out['request_id']==r['scope']['request_id'] and out['room']==r['scope']['room'] and all(out[k]==r[k] for k in ('first','last','preview_hash','full_hash')) and out['preview_hash']!=out['full_hash'],'HISTORY');
        p.stdin.close();client_exit=p.wait(timeout=18);state=ci(cid)['State'];results['native_exit']=[client_exit,state['ExitCode'],state['Status']];need(results['native_exit']==[0,0,'exited'] and not state['OOMKilled'] and not reader_state['OOMKilled'],'NATIVE_EXIT')
    except (Exception,KeyboardInterrupt) as e:err=str(e) if type(e) is ValueError and re.fullmatch('[A-Z0-9_]+',str(e)) else type(e).__name__
    finally:
        if p is not None and p.poll() is None:
            try:p.stdin.close();p.wait(timeout=6)
            except Exception:p.kill();p.wait(timeout=5)
        for role,(cid,image) in reversed(list(owned.items())):
            try:
                o=ci(cid);need(cid in peers() and (o['Id'],o['Name'],o['Image'],o['Config']['Labels'].get(KEY))==(cid,'/'+prefix+'-'+role,image,tag),'NOT_OWNED');results.setdefault('teardown_states',{})[role]=[o['State']['Status'],o['State']['ExitCode']];need(dock('container','rm',*(['--force'] if o['State']['Running'] else []),'--',cid)==cid,'DISPOSE')
            except Exception:errors.append('container_'+role)
        try:
            need(not peers(),'RESIDUAL');
            if bridge:
                v=json.loads(dock('volume','inspect',vol))[0];need(volumes()=={vol} and v['Name']==vol and v['Labels']=={KEY:tag} and v['Options']==opts,'NOT_OWNED_VOLUME');need(dock('volume','rm','--',vol)==vol,'DISPOSE_VOLUME')
            absent=not peers() and not volumes()
        except Exception:errors.append('resource_readback')
        if tmp is not None:tmp.cleanup()
        clean=absent and (tmp is None or not Path(tmp.name).exists());stable=inputs==pins();ok=not err and not errors and clean and stable and attempt==1;r=dict(at=clock(),scope=auth['scope'],inputs_unchanged=stable,stages=events,first_blocker=stage if err else None,error=err,dispatches=attempt,resources_absent=clean,cleanup_errors=errors,evidence=results,exit=0 if ok else 1,full_departure=False);seal(OUT/'result.json',r);print(json.dumps(dict(exit=r['exit'],error=err,stage=r['first_blocker'],dispatches=attempt,cleanup=clean,native_error=results.get('native_error'),receipt=(OUT/'result.json').relative_to(ROOT).as_posix())))
    return r['exit']
if __name__=='__main__':raise SystemExit(main())
