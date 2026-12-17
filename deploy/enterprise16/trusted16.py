"""Trusted OUT-OF-BAND bootstrap. Run with python -IB from a protected directory.
Requires OpenSSL 3 and Docker CLI on a trusted PATH. Never load policy from the ZIP.
"""
import argparse,hashlib,json,os,re,shutil,subprocess,sys,tempfile,time,zipfile
from pathlib import Path


def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def statement(policy,target):
    fields=('issuer','release','sha256','target','expires')
    if set(policy)!=set(fields)|{'revoked'}:raise ValueError('POLICY')
    for k in ('issuer','sha256'):
        if not re.fullmatch('[a-f0-9]{64}',policy[k]):raise ValueError('POLICY')
    if type(policy['revoked']) is not list or not all(isinstance(v,str) for v in policy['revoked']):raise ValueError('POLICY')
    if not re.fullmatch('[a-zA-Z0-9_.-]{1,96}',policy['release']):raise ValueError('RELEASE')
    if not target or target!=policy['target']:raise ValueError('TARGET')
    if type(policy['expires']) is not int or policy['expires']<=time.time():raise ValueError('EXPIRED')
    if {policy['issuer'],policy['sha256'],policy['release']}.intersection(policy['revoked']):raise ValueError('REVOKED')
    return b'WeyAi-DE/DSH16/zip/v1\0'+json.dumps({k:policy[k] for k in fields},sort_keys=True,separators=(',',':')).encode()


def issue(archive,policy,key,sig):
    data=statement(policy,policy['target'])
    if digest(archive)!=policy['sha256']:raise ValueError('DIGEST')
    public=subprocess.check_output(['openssl','pkey','-in',key,'-pubout'])
    if hashlib.sha256(public).hexdigest()!=policy['issuer']:raise ValueError('ISSUER')
    signature=subprocess.run(['openssl','dgst','-sha256','-sign',key],input=data,stdout=subprocess.PIPE,check=True).stdout
    with sig.open('xb') as f:f.write(signature)


def stage(archive,policy,pub,sig,out,target):
    data=statement(policy,target)
    with tempfile.TemporaryDirectory(dir=out.parent) as directory:
        tmp=Path(directory);key=tmp/'pub.pem';copy=tmp/'payload.zip'
        shutil.copyfile(pub,key)
        if digest(key)!=policy['issuer']:raise ValueError('ISSUER')
        shutil.copyfile(archive,copy)
        if digest(copy)!=policy['sha256']:raise ValueError('DIGEST')
        result=subprocess.run(['openssl','dgst','-sha256','-verify',key,'-signature',sig],input=data,capture_output=True)
        if result.returncode:raise ValueError('SIGNATURE')
        with zipfile.ZipFile(copy) as z:
            seen=set()
            for entry in z.infolist():
                name=entry.orig_filename
                if (name.lower() in seen or any(not re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9_.-]*',part) or part.endswith('.')
                    or re.fullmatch(r'(?i:con|prn|aux|nul|com[0-9]|lpt[0-9])',part.split('.')[0]) for part in name.split('/'))):raise ValueError('ENTRY')
                seen.add(name.lower())
            if 'manifest.json' not in seen:raise ValueError('MANIFEST')
            out.mkdir(mode=0o700)
            try:z.extractall(out)
            except Exception:
                shutil.rmtree(out);raise


def engine():
    if os.environ.get('DOCKER_HOST') or subprocess.check_output(['docker','context','show'],text=True).strip()!='desktop-linux':raise ValueError('CONTEXT')
    endpoint=subprocess.check_output(['docker','context','inspect','desktop-linux','--format','{{.Endpoints.docker.Host}}'],text=True).strip()
    if endpoint!='npipe:////./pipe/dockerDesktopLinuxEngine':raise ValueError('ENDPOINT')
    kind,arch,identity=subprocess.check_output(['docker','info','--format','{{.OSType}} {{.Architecture}} {{.ID}}'],text=True).split()
    if (kind,arch)!=('linux','x86_64'):raise ValueError('PLATFORM')
    return identity


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('op',choices=['issue','stage','check','start'])
    for name in ('archive','policy','key','signature'):p.add_argument(name,type=Path)
    p.add_argument('--out',type=Path);a=p.parse_args()
    policy=json.loads(a.policy.read_bytes())
    if a.op=='issue':return issue(a.archive,policy,a.key,a.signature)
    if not a.out:p.error('--out must be a new directory under a trusted parent')
    stage(a.archive,policy,a.key,a.signature,a.out,engine())
    print('VERIFIED',policy['release'],policy['sha256'],flush=True)
    if a.op=='stage':return
    if json.loads((a.out/'manifest.json').read_bytes()).get('flavor')!='dsh':raise ValueError('FLAVOR')
    statement(policy,engine())
    subprocess.run([sys.executable,'-IB','-X','utf8','deploy/enterprise16/offline16.py']+(['--check'] if a.op=='check' else []),cwd=a.out,check=True)

if __name__=='__main__':main()
