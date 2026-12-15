"""Test harness additions to temporary copies, not to pinned application sources."""
import tarfile,json,hashlib,sys,shutil
from pathlib import Path as P
H=P(__file__).resolve().parent;M=P(sys.argv[1]); T=M/'test'; E=H.parents[2]/'qa/evidence/t04-weekly-ui-20261208-122824'; b=json.loads((E/'build.json').read_bytes());arc=E/'official-ui-dist.tar.gz';assert hashlib.sha256(arc.read_bytes()).hexdigest()==b['archiveSha256']
with tarfile.open(arc) as t:t.extractall(T,filter='data')
assert {f.relative_to(T/'dist').as_posix():hashlib.sha256(f.read_bytes()).hexdigest() for f in (T/'dist').rglob('*') if f.is_file()}=={i['path']:i['sha256'] for i in b['files']}
shutil.copy2(H/'capture.py',T/'capture.py'); (T/'browser-hook.mjs').write_bytes((H/'browser-hook.mjs').read_bytes())
def replace(f,old,new):
    p=T/f;v=p.read_text();assert v.count(old)==1;p.write_text(v.replace(old,new))
replace('host.ts',"import express from 'express'","import express from 'express'\nimport {attachWebSocket} from './server/src/ws.js'")
replace('host.ts',"const server=app.listen", """app.use((req,res,next)=>{res.setHeader('Referrer-Policy','no-referrer');res.setHeader('Content-Security-Policy',\"default-src 'self'; connect-src 'self' ws://127.0.0.1:*; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; worker-src 'self' blob:; object-src 'none'; frame-src 'none'; form-action 'self'; base-uri 'self'\");next()});app.use(express.static('dist'));
  const server=app.listen""")
replace('host.ts',"    const a=server.address()", "    attachWebSocket(server);const a=server.address()")
replace('human.mjs',"import assert from 'node:assert/strict';","import assert from 'node:assert/strict';\nimport {capture} from './browser-hook.mjs';")
replace('human.mjs',"  report('@views_ok');", "  for(const [role,dm,session] of [['requester',rDM,requester],['manager',mDM,manager]]){stage='ui_'+role;await capture({url,role,dm,session},report)}\n  report('@views_ok');")
