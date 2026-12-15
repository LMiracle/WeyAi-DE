"""Inside a disposable net/mount namespace. Exact selected source; no npm lifecycle."""
from pathlib import Path as P,PurePosixPath
import hashlib,tarfile,json,os,sys,shutil,subprocess as sp
H=P(__file__).resolve().parent; W=H/'work'; E=H.parents[2]/'qa/evidence/t04-weekly-ui-20261208-122824'; M=W/'build-mount'; S=M/'src';S.mkdir();node='/root/.nvm/versions/node/v24.14.1/bin/node';shutil.copy2(node,M/'node')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
for file in ('source','dependencies'):
    m=json.loads((E/(file+'.json')).read_text());assert not m['errors']
    for row in m['items']:
        k=row['path'];assert not P(k).is_absolute() and '..' not in P(k).parts and '.env' not in k
        d=S/k;d.parent.mkdir(parents=True,exist_ok=True)
        if file=='source':
            p=W/'source'/k;assert sha(p)==row['sha256'];shutil.copyfile(p,d)
        else:
            p=W/'tar'/row['sha512'];assert hashlib.sha512(p.read_bytes()).hexdigest()==row['sha512'];d.mkdir(exist_ok=True)
            with tarfile.open(p) as t:
                for info in t:
                    path=PurePosixPath(info.name);assert not path.is_absolute() and '..' not in path.parts
                    if len(path.parts)<2 or any(x.startswith('.env') for x in path.parts):continue
                    assert info.isdir() or info.isfile(),(k,info.name);info.name='/'.join(path.parts[1:]);t.extract(info,d,filter='data')
# esbuild selects official platform binary from lock, no postinstall.
logs=E/'build.log';home=M/'home';home.mkdir();os.chown(home,65534,65534); (S/'dist').mkdir();os.chown(S/'dist',65534,65534);os.chown(S,65534,65534);os.chown(S/'node_modules',65534,65534)
cmd=['setpriv','--reuid=nobody','--regid=nogroup','--clear-groups',str(M/'node'),'node_modules/vite/bin/vite.js','build','--mode','t04-isolated']; env={'HOME':str(home),'TMPDIR':str(home),'PATH':str(M)+':/usr/bin:/bin','LANG':'C.UTF-8'}
with logs.open('wb') as f:rc=sp.run(cmd,cwd=S,env=env,stdout=f,stderr=sp.STDOUT,timeout=225).returncode
print('build vite',rc,flush=True)
if rc:sys.exit(rc)
rows=[{'path':p.relative_to(S/'dist').as_posix(),'sha256':sha(p),'bytes':p.stat().st_size} for p in sorted((S/'dist').rglob('*')) if p.is_file()];assert any(x['path']=='index.html' for x in rows)
with tarfile.open(E/'official-ui-dist.tar.gz','w:gz',compresslevel=3) as t:t.add(S/'dist',arcname='dist')
(E/'build.json').write_text(json.dumps({'pin':m['pin'],'mode':'t04-isolated; default same-origin API; no .env present','command':cmd,'nodeVersion':sp.check_output([M/'node','--version'],text=True).strip(),'nodeSha256':sha(M/'node'),'npmScriptsExecuted':0,'rootEgress':False,'archiveSha256':sha(E/'official-ui-dist.tar.gz'),'files':rows},indent=2)+'\n'); print('built',len(rows))
