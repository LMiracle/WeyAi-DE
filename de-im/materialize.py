from pathlib import Path as P
import hashlib,json,sys,tarfile,subprocess as sp
out,lib=map(P,sys.argv[1:]); c=P('de-im/.t02-cache'); e=P('qa/evidence/m0-im');
source=json.loads((e/'source-receipt.json').read_bytes()); npm=json.loads((e/'npm-receipt.json').read_bytes()); assert source['exit']==npm['exit']==0
for r in source['items']:
 b=(out/r['path']).read_bytes();assert hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()==r['gitBlob']
for r in npm['items']:
 f=c/'npm-tar'/r['tar']; assert hashlib.sha512(f.read_bytes()).hexdigest()==r['tar']; dst=out/r['path'];dst.mkdir(parents=True,exist_ok=True)
 with tarfile.open(f) as t:
  for m in t:
   seg=P(m.name).parts; assert seg and not P(m.name).is_absolute() and '..' not in seg
   if len(seg)==1:continue
   assert m.isfile() or m.isdir(); m.name='/'.join(seg[1:]);t.extract(m,dst,filter='data')
for f,h in {'redis-final.deb':'6e5c009ce7761d0a956dafcfcf054ddeecc7a51efcc38215f26bb5794a4e93e1','redis-server_7.0.15-1ubuntu0.24.04.5_amd64.deb':'5f41607fb77674078c013b2a6196a748c3a5f6ec4bd3201cd08478dce3e26d05','libjemalloc2_5.3.0-2build1_amd64.deb':'0cccf7701765b5a633b964ed551c2bd1c074cad17daea8fa20a4e9cad0adb5a8','liblzf1_3.6-4_amd64.deb':'253182d4718271565d6c24125f27dd93da56fce34b34d8226615cb3553bbe73f'}.items():
 p=c/'deb'/f;assert hashlib.sha256(p.read_bytes()).hexdigest()==h;sp.run(['dpkg-deb','-x',str(p),str(lib)],check=True)
print('CHECK verified_git_blobs=%d locked_npm=%d ubuntu_debs=4'%(len(source['items']),len(npm['items'])))
