"""Load RC6 payloads by checksum, reuse one disposable TLS worker for both scenarios."""
import hashlib,json,os,secrets,shutil,subprocess as sp,sys,tempfile,zipfile
from pathlib import Path
here=Path(__file__).resolve().parent
root=here.parents[2]

def run(*args,**kwargs):
    return sp.run(args,check=True,stdout=sp.PIPE,**kwargs).stdout.decode().strip()

def main(archive,pin):
    with archive.open('rb') as raw:
        if hashlib.file_digest(raw,'sha256').hexdigest()!=pin:raise ValueError('package digest')
        raw.seek(0)
        with zipfile.ZipFile(raw) as z,tempfile.TemporaryDirectory(dir=root/'.de16',prefix='rc6bundle-') as folder:
            work=Path(folder);pins=json.loads(z.read('images.json'))
            checks={k:v for v,k in (line.split('  ',1) for line in z.read('SHA256SUMS').decode().splitlines())}
            assert len(checks)+1==len(z.namelist()) and set(checks)|{'SHA256SUMS'}==set(z.namelist())
            def extract(name,dest):
                dest.parent.mkdir(exist_ok=True)
                with z.open(name) as src,dest.open('xb') as out:shutil.copyfileobj(src,out,1<<20)
                with dest.open('rb') as src:assert hashlib.file_digest(src,'sha256').hexdigest()==checks[name]
                return dest
            extract('images.json',work/'images.json')
            extract('bin/de-node-rc6',work/'rc6/de-node-rollback');extract('bin/runtime-edge',work/'node20/runtime-edge')
            index=json.loads(z.read('store/index.json'));digest=index[pins['candidate']]['sha256']
            for role in ('server','im','candidate'):
                src='store/'+digest+'.tar.gz' if role=='candidate' else 'images/'+role+'.tar'
                path=extract(src,work/'payload')
                if role=='candidate':assert checks[src]==digest
                result=run('docker','image','load','-i',str(path),timeout=360)
                assert pins[role] in result and run('docker','image','inspect','-f','{{.Id}}',pins[role])==pins[role]
                path.unlink();print('PASS archive load',role,pins[role])
            tmp=work/'trust';tmp.mkdir();tag='derc6-trust:'+secrets.token_hex(10)
            run('openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=fixture.invalid','-addext','subjectAltName=DNS:fixture.invalid,DNS:kb.weytoken.com','-keyout',work/'peer.key','-out',work/'peer.crt',stderr=sp.DEVNULL)
            shutil.copyfile(work/'peer.crt',tmp/'peer.crt')
            run('docker','tag',pins['candidate'],tag)
            try:
                spec=f'FROM {tag}\nCOPY peer.crt /usr/lib/ssl/cert.pem\n'
                worker=run('docker','build','--network','none','--pull=false','-q','-f','-',str(tmp),input=spec.encode())
                def layers(image):return json.loads(run('docker','image','inspect','-f','{{json .RootFS.Layers}}',image))
                assert layers(worker)[:-1]==layers(pins['candidate'])
                (work/'qa-image').write_text(worker)
                for mode in ('move','rollback'):
                    print('START',mode,pin,worker,flush=True)
                    sp.run([sys.executable,'-IBu',here/'deploy.py','--rc60-chat-'+mode],cwd=root,env=dict(os.environ,DE_RC6_QA_BUNDLE=str(work)),check=True,timeout=540)
                    print('PASS RC6 bundle',mode,flush=True)
            finally:
                if run('docker','image','inspect','-f','{{.Id}}',tag)==pins['candidate']:run('docker','image','rm',tag)
if __name__=='__main__':
    if not __debug__:raise SystemExit('assertions required')
    main(Path(sys.argv[1]),sys.argv[2])
