"""Only inside the project's isolated QA PID 1. stdout is exactly the output tar.gz."""
from pathlib import Path,PurePosixPath
import hashlib,json,os,re,shutil,subprocess as sp,sys,tarfile,tempfile
ROOT=Path.cwd(); W=ROOT/'qa/spikes/weekly-ui/work'; E=ROOT/'qa/evidence/t04-weekly-ui-20261208-122824'; PATCH=ROOT/'de-im/patches/member-local-attachment-web.patch'
def materialize():
    assert os.getpid()==1 and os.getuid()==0 and not Path('/mnt/d').exists() and not Path('/mnt/c').exists() and sp.check_output(['hostname'],text=True).strip()=='A-test-linux' and sp.check_output(['stat','-f','-c','%T','/tmp'],text=True).strip()=='tmpfs','ISOLATION';import socket;assert [name for _,name in socket.if_nameindex()]==['lo'] and not sp.check_output(['ip','route','show']), 'NET_NAMESPACE';os.umask(0o022)
    with tempfile.TemporaryDirectory(prefix='protected-ui-',dir='/tmp') as td:
        p=Path(td);p.chmod(0o755);s=p/'source';s.mkdir();node=p/'node';shutil.copy2('/root/.nvm/versions/node/v24.14.1/bin/node',node)
        for name in ('source','dependencies'):
            manifest=json.loads((E/(name+'.json')).read_bytes());assert not manifest['errors']
            for row in manifest['items']:
                key=PurePosixPath(row['path']);assert not key.is_absolute() and '..' not in key.parts and not any(x.startswith('.env') for x in key.parts);dst=s/key;dst.parent.mkdir(parents=True,exist_ok=True)
                if name=='source':
                    f=W/'source'/key;assert hashlib.sha256(f.read_bytes()).hexdigest()==row['sha256'],'SOURCE_HASH:'+str(key);shutil.copyfile(f,dst);continue
                f=W/'tar'/row['sha512'];assert hashlib.sha512(f.read_bytes()).hexdigest()==row['sha512'],'PACKAGE_HASH:'+str(key);dst.mkdir(exist_ok=True)
                with tarfile.open(f) as pkg:
                    for entry in pkg:
                        k=PurePosixPath(entry.name);assert not k.is_absolute() and '..' not in k.parts
                        if len(k.parts)<2 or any(x.startswith('.env') for x in k.parts):continue
                        assert entry.isdir() or entry.isfile();entry.name='/'.join(k.parts[1:]);pkg.extract(entry,dst,filter='data')
        sp.run(['git','apply','--check',str(PATCH)],cwd=s,check=True);sp.run(['git','apply',str(PATCH)],cwd=s,check=True);home=p/'home';home.mkdir();dist=s/'dist';dist.mkdir();
        for d in (s,s/'node_modules',dist,home):os.chown(d,65534,65534)
        cmd=['setpriv','--reuid=nobody','--regid=nogroup','--clear-groups',str(node),'node_modules/vite/bin/vite.js','build','--mode','t10-isolated'];r=sp.run(cmd,cwd=s,env=dict(PATH=str(p)+':/usr/bin:/bin',LANG='C.UTF-8',HOME=str(home),TMPDIR=str(home)),stdout=sp.PIPE,stderr=sp.STDOUT,timeout=220);assert r.returncode==0, 'VITE_FAILED '+str(r.returncode);assert (dist/'index.html').is_file()
        with tarfile.open(fileobj=sys.stdout.buffer,mode='w|gz',compresslevel=3) as t:t.add(dist,arcname='dist')
if __name__=='__main__':materialize()
