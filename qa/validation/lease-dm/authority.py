"""One-shot *fixture* distribution endpoint, no remote input or arbitrary operations.
Runs in a fresh loopback-only PID/net namespace. Actual signer/checker: lifecycle.py.
"""
import hashlib,http.client,http.server,json,os,sqlite3,subprocess as sp,sys,time
from pathlib import Path
mode,m,project=sys.argv[1],Path(sys.argv[2]),Path(sys.argv[3]);ctl=project/'de-server/lifecycle/lifecycle.py';home=m/'admin';private=m/'verify';seat=private/'enrolled';keys=home/'issue-keys';reg=home/'registry';t=None
def enc(v):return json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()
def cli(*args,data=None,allow=False):
 p=sp.run(['/usr/bin/python3','-I','-B',str(ctl),*map(str,args)],input=enc(data) if data is not None else b'',capture_output=True,timeout=5,env={'PATH':'/usr/bin:/bin','TMPDIR':str(private if mode=='local' else home)});assert p.returncode in ((0,2) if allow else (0,));return json.loads(p.stdout)
def log(obj):
 with ((private if mode=='local' else home)/'trace').open('a') as f:f.write(json.dumps(obj)+'\n')
class H(http.server.BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def do_GET(self):
  if mode=='serve' and self.path=='/deployment':
   lease=cli('issue',reg,keys,24000,data=t);body=dict(type='de-profile-release/1',target=t,generation=lease['body']['generation'],sequence=1,config_revision=rev,config_approval=digest,config=cfg,profile=dict(version='1.0.0',data_schema=1));h=hashlib.sha256(enc(body)).hexdigest();release=cli('seal',keys,h,data=body);v={'lease':lease,'release':release};log({'stage':'issued','target':t,'digest':h,'start':lease['body']['starts_ms'],'expiry':lease['body']['expires_ms']})
  elif mode=='local' and self.path=='/check':v=cli('check',seat,allow=True);log({'stage':'localCheck','ms':v.get('checked_ms'),'result':v.get('error','ALLOW')})
  else:self.send_error(404);return
  b=enc(v);self.send_response(200);self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
if mode=='serve':
 keys.mkdir(mode=0o700);trust={};
 for name in ['lease','release']:
  k=keys/(name+'.pem');sp.run(['/usr/bin/openssl','genpkey','-algorithm','Ed25519','-out',str(k)],check=True);der=sp.check_output(['/usr/bin/openssl','pkey','-in',str(k),'-pubout','-outform','DER']);assert len(der)==44;trust[name]=der[-32:].hex()
 db=project/'qa/evidence/t05-web-20261208-004831/attempt1/web.sqlite';assert hashlib.sha256(db.read_bytes()).hexdigest()=='d5ad3e64663c032a26111264f9ccbb69fd3ab945339b8ca30276423f97224f44'
 with sqlite3.connect(db.as_uri()+'?immutable=1&mode=ro',uri=True) as s:tenant,emp,rev,snapshot,digest=s.execute('select tenant,employee,revision,snapshot,digest from approved').fetchone()
 cfg=json.loads(snapshot);t=dict(tenant=tenant,employee=emp,im=emp,host=cfg['host'],instance='lease-qa-1');cli('authority-init',reg);cli('enroll',seat,data={'target':t,'keys':trust})
 import pwd
 owner=pwd.getpwnam('daemon');os.chown(seat,owner.pw_uid,owner.pw_gid);os.chown(seat/'anchor.sqlite',owner.pw_uid,owner.pw_gid)
 with http.server.HTTPServer(('127.0.0.1',35481),H) as server:
  (home/'ready').touch();server.handle_request()
 log({'stage':'managerSocketClosed'});sys.exit(0)
if mode=='local':
 # Activate only once as an operation of this separate local verifier, before serving reads.
 conn=http.client.HTTPConnection('127.0.0.1',35481,timeout=5);conn.request('GET','/deployment');r=conn.getresponse();assert r.status==200;pair=json.loads(r.read());conn.close();v=cli('activate',seat,data=pair);del pair
 (m/'public/expected.json').write_bytes(enc({k:v[k] for k in ('target','generation','release_sha256')}));(m/'public/expected.json').chmod(0o644)
 with http.server.HTTPServer(('127.0.0.1',35482),H) as server:
  (private/'local-ready').touch();server.serve_forever()
