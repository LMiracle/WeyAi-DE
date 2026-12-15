"""Bounded recovery for slow CDN objects; verify complete assembled bytes before use."""
from runpy import run_path
from pathlib import Path as P
from concurrent.futures import ThreadPoolExecutor
import base64,hashlib,urllib.request as u
G=run_path(str(P(__file__).with_name('acquire.py')));items=[]
for f in G['files']:
    if not (G['S']/f).exists():items.append((f,G['root']+f,G['S']/f,'git',G['files'][f]))
for f in sorted(G['wanted']):
    row=G['pkgs'][f];h=base64.b64decode(row['integrity'].split('-')[1]).hex();p=G['T']/h
    if not p.exists():items.append((f,row['resolved'],p,'npm',h))
def part(q):
    addr,a,b=q
    for i in range(3):
        try:
            req=u.Request(addr+'?t04part='+str(a)+'-'+str(b)+'-'+str(i),headers={'Range':f'bytes={a}-{b}','User-Agent':'T04-public-build'})
            with u.urlopen(req,timeout=14) as r:
                assert r.status==206 and r.headers['Content-Range'].startswith(f'bytes {a}-{b}/');v=r.read();assert len(v)==b-a+1;return v,int(r.headers['Content-Range'].split('/')[-1])
        except Exception:
            if i==2:raise
with ThreadPoolExecutor(max_workers=20) as pool:
    groups=[]
    for f,addr,path,kind,h in items:
        _,n=part((addr,0,0));groups.append((f,path,kind,h,[pool.submit(part,(addr,a,min(a+131071,n-1))) for a in range(0,n,131072)]))
    for f,p,kind,h,futures in groups:
        data=b''.join(a.result()[0] for a in futures);dig=hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest() if kind=='git' else hashlib.sha512(data).hexdigest();assert dig==h;G['save'](p,data);print('recovered',f,len(data),flush=True)
