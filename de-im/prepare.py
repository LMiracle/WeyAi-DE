"""Pinned Git blobs + lock-verified server-only npm dependency closure. No install hooks.
Run from WeyAi-DE, Python 3.11+ on Windows. Source not patched. Use Linux x64 node.
"""
import base64, concurrent.futures as cf, hashlib, io, json, os, pathlib, re, shutil, subprocess, sys, tarfile, time
P=pathlib.Path
CACHE=P('de-im/.t02-cache'); GIT=CACHE/'upstream'; OUT=CACHE/'runtime'; E=P('qa/evidence/m0-im'); PIN='c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b'
TEST={'_helpers.ts','computer-pairing-rotation.test.ts','runtime-server.test.ts','agent-host-placement.test.ts'}
def cmd(*args):return subprocess.check_output(args,text=True).strip()
def fetch(url,verify,local=()):
    assert url.startswith(('https://raw.githubusercontent.com/yetone/cumora/'+PIN+'/', 'https://registry.npmjs.org/'))
    for p in local:
        if p.is_file():
            b=p.read_bytes()
            if verify(b):return b,'local'
    for _ in range(2):
        r=subprocess.run(['curl.exe','-q','-fsSL','--proto','=https','--proto-redir','=https','--connect-timeout','10','--max-time','75',url],capture_output=True)
        if r.returncode==0 and verify(r.stdout):return r.stdout,'official-https'
    raise RuntimeError('Failed immutable file: '+url+' curl='+str(r.returncode))
def source():
    assert cmd('git','-C',str(GIT),'rev-parse','v0.18.10^{commit}')==PIN
    paths={}
    for l in cmd('git','-C',str(GIT),'ls-tree','-r',PIN).splitlines():
        meta,name=l.split('\t',1)
        if name in {'package.json','package-lock.json','LICENSE','docs/API.md','docs/BYOA.md','tsconfig.json','server/run-integration-tests.mjs','server/tsconfig.json'} or (name.startswith(('server/src/','shared/','agent-cli/src/')) and '/__tests__/' not in name and ('/__integration__/' not in name or P(name).name in TEST)):
            assert meta.startswith('100') and '..' not in P(name).parts
            paths[name]=meta.split()[-1]
    def task(k):
        f=OUT/k; b,s=fetch('https://raw.githubusercontent.com/yetone/cumora/'+PIN+'/'+k,lambda b: hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()==paths[k],(f,GIT/k,CACHE/'peek'/k)); f.parent.mkdir(parents=True,exist_ok=True); f.write_bytes(b); return {'path':k,'gitBlob':paths[k],'via':s}
    run('source',paths,task)
def deps():
    raw=OUT/'package-lock.json'; b=raw.read_bytes(); assert hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()==cmd('git','-C',str(GIT),'rev-parse',PIN+':package-lock.json'); pkgs=json.loads(b)['packages']
    wanted=set(); roots=['@aws-sdk/client-s3','@aws-sdk/s3-request-presigner','compression','dotenv','drizzle-orm','express','fzstd','ioredis','lib0','openai','pg','tsx','ws','y-protocols','yjs','js-yaml','y-prosemirror','@tiptap/y-tiptap','@tiptap/pm','emoji-regex']
    def resolve(parent,name):
        while True:
            key=(parent+'/' if parent else '')+'node_modules/'+name
            if key in pkgs:return key
            if not parent:return None
            parent=parent.rpartition('/node_modules/')[0] if '/node_modules/' in parent else ''
    def add(key):
        if key is None or key in wanted:return
        x=pkgs[key]
        if 'os' in x and 'linux' not in x['os'] or 'cpu' in x and 'x64' not in x['cpu']:return
        wanted.add(key)
        for n in (set(x.get('dependencies',{}))|set(x.get('optionalDependencies',{}))|{p for p in x.get('peerDependencies',{}) if not x.get('peerDependenciesMeta',{}).get(p,{}).get('optional')}):add(resolve(key,n))
    for n in roots:add(resolve('',n))
    def task(k):
        x=pkgs[k]; algo,encoded=x['integrity'].split('-',1); assert algo=='sha512'; h=base64.b64decode(encoded).hex(); sub=P('_cacache/content-v2/sha512')/h[:2]/h[2:4]/h[4:]; tar=CACHE/'npm-tar'/h; b,s=fetch(x['resolved'],lambda b:hashlib.sha512(b).hexdigest()==h,(tar,P('D:/DevTool/Environment/Node/node_cache')/sub)); tar.parent.mkdir(parents=True,exist_ok=True); tar.write_bytes(b)
        # Extraction in Linux preserves npm filenames, executable bits, case and nested modules.
        return {'path':k,'name':k.split('node_modules/')[-1],'version':x['version'],'tar':h,'via':s}
    run('npm',sorted(wanted),task)
def run(name,items,fn):
    E.mkdir(parents=True,exist_ok=True); rows=[]; errors=[]
    with cf.ThreadPoolExecutor(18) as pool:
        futures={pool.submit(fn,k):k for k in items}
        for fut in cf.as_completed(futures):
            try:rows.append(fut.result())
            except Exception as err:errors.append(str(err));print(str(err),flush=True)
    r={'commit':PIN,'exit':int(bool(errors)),'verified':len(rows),'errors':errors,'items':sorted(rows,key=lambda a:a['path'])}; (E/(name+'-receipt.json')).write_text(json.dumps(r,indent=2)+'\n',encoding='utf8'); print(name,r['verified'],r['exit']); sys.exit(r['exit'])
if __name__=='__main__': {'source':source,'npm':deps}[sys.argv[1]]()
