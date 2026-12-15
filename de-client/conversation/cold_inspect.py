"""Private offline inspection only. No SDK launch, profile apply, restore, or arbitrary input paths.
The supervisor mounts a frozen /work snapshot, signed /profile-slot and trusted code at /svc.
Host registration is supplied on a private pipe, never by IM or the exported session.
"""
import json,os,re,stat,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import cold_session as proof,tenant_worker

def main():
    proof.need(sys.platform=='linux' and os.getuid()==os.geteuid()!=0 and len(sys.argv)==1,'PRIVATE_SEAT');base=Path('/work');proof.need(base.resolve(strict=True)==base and os.statvfs(base).f_flag&os.ST_RDONLY,'READ_ONLY_REQUIRED')
    raw=sys.stdin.buffer.read(8193);proof.need(0<len(raw)<=8192,'REGISTRATION');v=json.loads(raw,object_pairs_hook=proof.unique);proof.need(type(v) is dict and set(v)=={'pins','registration','room'},'REGISTRATION');p=v['pins'];reg=v['registration'];profile=tenant_worker.active_profile(reg);scope={k:reg['target'][k] for k in ('tenant','workspace','employee','instance')};scope['room']=v['room'];sid=p['session'];proof.need(type(sid) is str and re.fullmatch('de-[a-f0-9]{24}',sid),'SESSION');folder=base/'dsh/sessions/--work--'/sid;log=folder/'session.v4.jsonl';proof.need(folder.resolve(strict=True)==folder and {x.name for x in folder.iterdir()}=={log.name},'GENERATION_SET');
    with os.fdopen(os.open(log,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f:
        st=os.fstat(f.fileno());proof.need(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and 0<st.st_size<=1048576,'LOG_FILE');data=f.read(1048577);proof.need(len(data)==st.st_size,'LOG_FILE')
    return proof.inspect(p,scope,reg['digest'],data,profile['memory'].encode())
if __name__=='__main__':
    try:r=main();rc=0
    except proof.Refused as e:r={'error':str(e),'resume_authorized':False};rc=2
    except (KeyError,OSError,ValueError,TypeError,AttributeError,RecursionError):r={'error':'COLD_INPUT_UNAVAILABLE','resume_authorized':False};rc=2
    print(json.dumps(r,sort_keys=True));sys.exit(rc)
