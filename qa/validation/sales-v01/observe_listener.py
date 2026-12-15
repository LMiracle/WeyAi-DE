import sys,os,time,subprocess as sp,shutil,socket,json,re,threading,http.client
from pathlib import Path
here=Path(__file__).resolve().parent
out=here/'listener-observation.json';start=here/'listener-start.json'
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
with start.open('x') as f:json.dump({'purpose':'Ollama loopback bind observation only; no inference','port':port,'epoch':time.time()},f)
obs={'port':port,'milestones':[]};begin=time.monotonic();env=dict(os.environ,OLLAMA_HOST='127.0.0.1:'+str(port),OLLAMA_MODELS='D:/DevTool/Repository/Ollama',OLLAMA_NO_CLOUD='1',OLLAMA_NUM_PARALLEL='1')
with sp.Popen([shutil.which('ollama'),'serve'],env=env,stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.PIPE) as p:
 def lines():
  for line in p.stderr:
   msg=line.decode(errors='ignore').lower()
   for label in ['listening','bind','permission denied','address already','gpu','server config','fatal','error','update','version','access is denied','winsock','key','manifest','unknown flag','panic']:
    if label in msg and len(obs['milestones'])<22:obs['milestones'].append([round(time.monotonic()-begin,1),label,str(port) in msg])
 t=threading.Thread(target=lines,daemon=True);t.start()
 try:
  while p.poll() is None and time.monotonic()-begin<60:
   c=http.client.HTTPConnection('127.0.0.1',port,timeout=1)
   try:
    c.request('GET','/api/tags');r=c.getresponse();obs['tags']=[x['name'] for x in json.load(r)['models'] if 'qwen' in x['name']];obs['ready_s']=round(time.monotonic()-begin,2);break
   except OSError as e:obs['last_error']=type(e).__name__;time.sleep(.3)
   finally:c.close()
 finally:
  obs['exit_before_cleanup']=p.poll()
  if p.poll() is None:p.terminate();p.wait(6)
  t.join(2)
  with socket.socket() as sock:sock.settimeout(1);obs['closed']=sock.connect_ex(('127.0.0.1',port))!=0
  with out.open('x') as f:json.dump(obs,f)
  print(obs)
