"""Acquire only public fixed Git blobs & lockfile frontend tarballs. No npm scripts."""
from pathlib import Path as P
import base64,concurrent.futures as cf,hashlib,json,sys,time,urllib.request as u,urllib.parse as url,subprocess as sp,threading
H=P(__file__).resolve().parent; R=H.parents[2]; C=R/'de-im/.t02-cache'; E=R/'qa/evidence/t04-weekly-ui-20261208-122824'; E.mkdir(exist_ok=True); W=H/'work'; W.mkdir(exist_ok=True); S=W/'source'; T=W/'tar'; pin='c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b'; root='https://raw.githubusercontent.com/yetone/cumora/'+pin+'/'
def sha(b):return hashlib.sha256(b).hexdigest()
def get(addr):
    assert url.urlsplit(addr).hostname in ('raw.githubusercontent.com','registry.npmjs.org','api.github.com') and url.urlsplit(addr).scheme=='https'
    return sp.check_output(['C:/Windows/System32/curl.exe','-q','--fail','--silent','--show-error','--max-time','45','--proto','=https',addr],timeout=49)
def save(path,d):path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(d)
def put(k,v):save(E/(k+'.json'),(json.dumps(v,ensure_ascii=False,indent=2)+'\n').encode())
def git(*a):return sp.check_output(['git','--no-lazy-fetch','-C',str(C/'upstream'),*a]);
assert git('rev-parse','v0.18.10^{commit}').decode().strip()==pin
files={};srcs='index.html vite.config.ts postcss.config.js tailwind.config.ts tsconfig.json tsconfig.node.json package.json package-lock.json LICENSE'.split()
for row in git('ls-tree','-rz',pin).split(b'\0'):
    if not row:continue
    meta,f=row.decode().split('\t');
    if f in srcs or f.startswith(('src/','shared/','public/')):
        assert '.env' not in f and '..' not in P(f).parts and meta.startswith('100');files[f]=meta.split()[-1]
def source(f):
    dest=S/f;cached=C/'runtime'/f
    d=dest.read_bytes() if dest.exists() else cached.read_bytes() if cached.is_file() else get(root+url.quote(f));oid=hashlib.sha1(b'blob '+str(len(d)).encode()+b'\0'+d).hexdigest();assert oid==files[f];save(dest,d);return {'path':f,'gitBlob':oid,'sha256':sha(d),'bytes':len(d)}
lock=(C/'runtime/package-lock.json').read_bytes(); assert sha(lock)=='fab1d7443a7b97869415b280b7c53296a52d9efeed7f7a20ea27fb8fcdef2c72';pkgs=json.loads(lock)['packages'];wanted=set();roots='@vitejs/plugin-react vite autoprefixer postcss tailwindcss @capacitor/app @capacitor/browser @capacitor/core @capacitor/haptics @capacitor/keyboard @capacitor/push-notifications @capacitor/splash-screen @capacitor/status-bar clsx emoji-regex framer-motion fzstd highlight.js lib0 mermaid posthog-js react react-dom react-markdown react-virtuoso remark-breaks remark-gfm tailwind-merge unist-util-visit y-protocols yjs zustand'.split()+[n for n in pkgs['']['dependencies'] if n.startswith('@tiptap/')];
def add(parent,n):
    while True:
        key=(parent+'/' if parent else '')+'node_modules/'+n
        if key in pkgs:break
        if not parent: return
        parent=parent.rpartition('/node_modules/')[0]
    if key in wanted:return
    it=pkgs[key];
    if any(field in it and v not in it[field] for field,v in [('os','linux'),('cpu','x64'),('libc','glibc')]):return
    wanted.add(key)
    for dep in set(it.get('dependencies',{}))|set(it.get('optionalDependencies',{}))|{d for d in it.get('peerDependencies',{}) if not it.get('peerDependenciesMeta',{}).get(d,{}).get('optional')}:add(key,dep)
for n in roots:add('',n)
# Optional static avatar not used by this two-user chat. Never substitute an image.
omit='public/starter-avatars/bram.png'
if not (S/omit).exists():files.pop(omit)
guard=threading.Lock();locks={}
def npm(k):
    p=pkgs[k];alg,b64=p['integrity'].split('-',1);assert alg=='sha512';digest=base64.b64decode(b64,validate=True).hex();assert url.urlsplit(p['resolved']).hostname=='registry.npmjs.org';dest=T/digest;cache=C/'npm-tar'/digest
    with guard:gate=locks.setdefault(digest,threading.Lock())
    with gate:
        d=dest.read_bytes() if dest.is_file() else cache.read_bytes() if cache.is_file() else get(p['resolved']);assert hashlib.sha512(d).hexdigest()==digest;save(dest,d)
    return {'path':k,'version':p['version'],'url':p['resolved'],'sha512':digest,'bytes':len(d)}
def batch(k,fn,items):
    out=[];errors=[]
    def run(i):
        for attempt in range(2):
            try:return fn(i)
            except Exception as e:err=type(e).__name__+':'+str(e)[:100]
        return {'error':err,'path':i}
    with cf.ThreadPoolExecutor(max_workers=18) as pool:
        for v in pool.map(run,sorted(items)):(errors if 'error' in v else out).append(v)
    put(k,{'pin':pin,'rootTree':git('rev-parse',pin+'^{tree}').decode().strip(),'lockSha256':sha(lock),'items':out,'errors':errors});print(k,len(out),len(errors),errors[:5],flush=True);return not errors
if __name__=='__main__':
    with cf.ThreadPoolExecutor(max_workers=2) as pool:
        jobs=[pool.submit(batch,'source',source,files),pool.submit(batch,'dependencies',npm,wanted)];ok=all([f.result() for f in jobs]);sys.exit(0 if ok else 1)
