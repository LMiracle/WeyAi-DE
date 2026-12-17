"""Local IM archive. Restore replaces only the read-only history of this tenant."""
import argparse,hashlib,json,os,re,subprocess
from pathlib import Path

def require(ok,reason):
    if not ok:raise ValueError(reason)

def transfer(action,project,tenant,archive,pin=''):
    def docker(*args,data=None):
        return subprocess.check_output(['docker',*args],input=data,timeout=180)
    require(docker('context','show').strip()==b'desktop-linux' and not os.getenv('DOCKER_HOST'),'LOCAL_ONLY')
    require(re.fullmatch('[a-z0-9][a-z0-9_-]{2,60}',project) and re.fullmatch('[a-f0-9]{32}',tenant),'INVALID_SCOPE')
    cid=docker('ps','-q','--filter','label=com.docker.compose.project='+project,'--filter','label=com.docker.compose.service=im').decode().strip()
    require(re.fullmatch('[a-f0-9]{12,64}',cid),'IM_REQUIRED')
    cmd=['exec','-i','--user','11001:11001',cid,'node','/app/archive16.mjs',action,tenant]
    if action=='pack':
        raw=docker(*cmd);doc=json.loads(raw);require(doc['tenant']==tenant and doc['version']=='im16-history-1','BACKUP_SCOPE')
        require(len(raw)<=128*1024*1024,'LIMIT')
        with os.fdopen(os.open(archive,os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,'O_BINARY',0),0o600),'wb') as f:
            f.write(raw);f.flush();os.fsync(f.fileno())
        return hashlib.sha256(raw).hexdigest()
    require(action=='restore' and not archive.is_symlink() and archive.is_file() and archive.stat().st_size<=128*1024*1024,'INVALID_ARCHIVE')
    raw=archive.read_bytes();require(hashlib.sha256(raw).hexdigest()==pin,'BAD_DIGEST')
    require(json.loads(raw)['tenant']==tenant,'BACKUP_SCOPE')
    require(docker(*cmd,data=raw).strip()==b'restored','RESTORE_FAILED')
    return pin

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['pack','restore']);parser.add_argument('project');parser.add_argument('tenant')
    parser.add_argument('archive',type=Path);parser.add_argument('--pin',default='')
    print(transfer(**vars(parser.parse_args())))
