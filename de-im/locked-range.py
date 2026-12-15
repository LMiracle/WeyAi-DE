"""Slow official npm transport fallback; do not accept unverified ranges."""
from pathlib import Path
import json, subprocess as sp, re, base64, hashlib, concurrent.futures as cf
base=Path('de-im/.t02-cache'); lock=json.loads((base/'runtime/package-lock.json').read_bytes())['packages']['node_modules/drizzle-orm']; url=lock['resolved']; assert url.startswith('https://registry.npmjs.org/')
def get(a,b,headers=False):
    cmd=['curl.exe','-q','--fail','--silent','--show-error','--max-time','90','--range',f'{a}-{b}']+(['-D','-'] if headers else [])+[url]; r=sp.run(cmd,capture_output=True); r.check_returncode(); return r.stdout
h=get(0,0,True); m=re.search(rb'(?i)content-range:\s*bytes 0-0/(\d+)', h); assert m, 'server did not support byte ranges'; size=int(m[1]); step=65536
def part(i):
    n=min(step,size-i); data=get(i,i+n-1); assert len(data)==n;return data
with cf.ThreadPoolExecutor(18) as p: full=b''.join(p.map(part,range(0,size,step)))
dig=hashlib.sha512(full); assert 'sha512-'+base64.b64encode(dig.digest()).decode()==lock['integrity']; (base/'npm-tar'/dig.hexdigest()).write_bytes(full); print('sha512 verified range bytes',len(full))
