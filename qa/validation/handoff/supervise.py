"""Controls only disposable, fixed employees. Commands over private QA pipes. HTTP is read-only status."""
import hashlib,http.server,json,os,re,sqlite3,subprocess as sp,sys,threading,time
from pathlib import Path
M=Path(sys.argv[1]);root=Path(sys.argv[2]);lane=Path(__file__).resolve().parent;admin=M/'admin';keys=admin/'keys';reg=admin/'registry';life=root/'de-server/lifecycle/lifecycle.py';targets={};pairs={};results=[]
def canon(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()
def cli(*args,data=None,negative=None):
 p=sp.run(['/usr/bin/python3','-I','-B',str(life),*map(str,args)],input=canon(data) if data is not None else b'',env={'PATH':'/usr/bin:/bin','TMPDIR':str(admin)},capture_output=True,timeout=6);require=p.returncode in [0,2] if negative=='check' else p.returncode==(2 if negative else 0);assert require,(args[0],p.returncode);v=json.loads(p.stdout);assert negative in (None,'check') or v['error']==negative;return v
def setup():
 global trust,cfg,revision
 os.umask(0o077);keys.mkdir();trust={}
 for k in ('lease','release'):
  f=keys/(k+'.pem');sp.run(['/usr/bin/openssl','genpkey','-algorithm','Ed25519','-out',str(f)],check=True);trust[k]=sp.check_output(['/usr/bin/openssl','pkey','-in',str(f),'-pubout','-outform','DER'])[-32:].hex()
 p=root/'qa/evidence/t05-web-20261208-004831/attempt1/web.sqlite';assert hashlib.sha256(p.read_bytes()).hexdigest()=='d5ad3e64663c032a26111264f9ccbb69fd3ab945339b8ca30276423f97224f44'
 with sqlite3.connect(p.as_uri()+'?mode=ro&immutable=1',uri=True) as db:revision,snapshot=db.execute('select revision,snapshot from approved').fetchone()
 cfg=json.loads(snapshot);cli('authority-init',reg)
slots={'old':('A-sales','A-test-linux'),'peer':('A-finance','A-test-linux'),'next':('A-sales','host-two'),'last':('A-sales','host-three')}
class Local(http.server.BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def do_GET(self):
  slot=self.path.removeprefix('/state/');
  if self.path!='/state/'+slot or slot not in slots or slot not in pairs:self.send_error(404);return
  v=cli('check',admin/slot,negative='check');raw=canon(v);self.send_response(200);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
def control(x):
 step=x['step'];slot=x['slot'];assert slot in slots;emp,host=slots[slot];seat=admin/slot
 if step=='enroll':
  dev=x['device'];assert re.fullmatch('[a-zA-Z0-9._:-]{1,96}',dev) and slot not in targets;t=dict(tenant='A',employee=emp,im=emp,host=host,instance=dev);cli('enroll',seat,data={'target':t,'keys':trust});targets[slot]=t;return {'enrolled':slot,'target':t}
 t=targets[slot]
 if step in ('activate','early'):
  l=cli('issue',reg,keys,{'old':8500,'peer':100000,'next':6500,'last':30000}[slot],data=t,negative='LEASE_OUTSTANDING' if step=='early' else None)
  if step=='early':return l
  c=dict(sorted(dict(cfg,employee=emp,host=host).items()));approval=hashlib.sha256(json.dumps([1,'A',emp,revision,c],ensure_ascii=False,separators=(',',':')).encode()).hexdigest();body=dict(type='de-profile-release/1',target=t,generation=l['body']['generation'],sequence=1,config_revision=revision,config_approval=approval,config=c,profile=dict(version='1.0.0',data_schema=1));release=cli('seal',keys,hashlib.sha256(canon(body)).hexdigest(),data=body);pair={'lease':l,'release':release};v=cli('activate',seat,data=pair);pairs[slot]=pair;(admin/(slot+'.backup')).write_bytes(canon(pair));return dict(v,starts_ms=l['body']['starts_ms'])
 if step in ('retire','withhold'):
  notice=cli('revoke',reg,keys,pairs[slot]['lease']['body']['generation'],data=t);return cli('retire',seat,data=notice) if step=='retire' else {'noticeDelivered':False,'issuerGeneration':notice['body']['generation']}
 if step=='restore':
  same=(admin/(slot+'.backup')).read_bytes();assert same==canon(pairs[slot]);code='REVOKED' if slot=='old' else 'EXPIRED';return dict(cli('activate',seat,data=json.loads(same),negative=code),backupSha256=hashlib.sha256(same).hexdigest())
 raise ValueError('unknown operation')
def observe():
 args=['setpriv','--reuid=postgres','--regid=postgres','--clear-groups','/usr/lib/postgresql/16/bin/psql','-XAtq','-w','-h',str(M/'socket'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1'];sql="SELECT json_build_object('rows',(SELECT json_agg(json_build_object('id',id,'room',conversation_id,'author',author_id,'quote',quoted_message_id,'body',body) ORDER BY conversation_id,sequence) FROM messages WHERE company_id='A'),'devices',(SELECT json_object_agg(id,revoked_at IS NOT NULL) FROM computers WHERE company_id='A'),'bindings',(SELECT json_object_agg(id,computer_id) FROM participants WHERE company_id='A' AND id in ('A-sales','A-finance')),'cloudModels',(SELECT count(*) FROM llm_calls),'cloudRuns',(SELECT count(*) FROM agent_runs))";return json.loads(sp.check_output(args+['-c',sql],timeout=10))
def main():
 setup();server=http.server.ThreadingHTTPServer(('127.0.0.1',35485),Local);threading.Thread(target=server.serve_forever,daemon=True).start();args=['/bin/bash','--noprofile','--norc','-c','exec 3>&1; exec "$@" >/dev/null 2>/dev/null','host',*sys.argv[3:]];p=sp.Popen(args,stdin=sp.PIPE,stdout=sp.PIPE);final=None
 try:
  for raw in p.stdout:
   assert len(raw)<60000;x=json.loads(raw)
   if x['event']=='failure':print(json.dumps(x),flush=True);return 2
   if x['event']=='control':
    v=control(x);results.append({'step':x['step'],'slot':x['slot'],'value':v});p.stdin.write(canon(v)+b'\n');p.stdin.flush()
   elif x['event']=='views':final=x
   elif x['event']=='transport':
    assert final is not None and 'imConnections' not in final; final['imConnections']=x['connections']
   else:raise ValueError('event')
  rc=p.wait(timeout=10);assert rc==0 and final;sql=observe();assert final['rows']==sql['rows'] and sql['cloudModels']==sql['cloudRuns']==0;by=final['devices'];assert sql['bindings']=={'A-sales':by['last'],'A-finance':by['peer']};assert [sql['devices'][by[k]] for k in ('old','next','peer','last')]==[True,True,False,False];
  event=dict(event='handoff',controls=results,imConnections=final.pop('imConnections'),client=final,sql=sql)
  import runpy
  runpy.run_path(str(lane/'audit.py'))['verify'](event)
  print(json.dumps(event,ensure_ascii=True),flush=True);return 0
 finally:server.shutdown();server.server_close();p.stdin.close();p.stdout.close()
if __name__=='__main__':
 try:sys.exit(main())
 except Exception as e:
  import traceback
  print(json.dumps({'event':'failure','stage':'observer','error':type(e).__name__,'line':traceback.extract_tb(e.__traceback__)[-1].lineno}),flush=True);sys.exit(2)
