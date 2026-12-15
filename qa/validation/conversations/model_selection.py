"""Normal SDK selection of an unlisted local model, at most one prompt; no network or reply slot. A wire is not a pass."""
from pathlib import Path
import base64,datetime,hashlib,json,queue,re,secrets,sys,threading,time
H=Path(__file__).resolve().parent;ROOT=H.parents[2];sys.path.insert(0,str(ROOT/'qa/spikes/weekly-tool-dsh'));from host import host;from policy import PERSONA;from run import local_settings

def check():
 sid='de-'+secrets.token_hex(12);model='verify13-unlisted';r=dict(model=model,sid=sid,remoteRequests=0,rawTransportRequests=0,toolAuditEntries=0,events=[],outcome='BLOCKED');q=queue.Queue();threads=[]
 def drain(stream,channel):
  for line in stream:q.put((channel,line))
  q.put((channel,None))
 try:
  with host(PERSONA,sid) as holder:
   p=holder.proc
   for s,c in [(p.stdout,'sdk'),(p.stderr,'diag')]:
    t=threading.Thread(target=drain,args=(s,c),daemon=True);t.start();threads.append(t)
   def rpc(i,method,params):p.stdin.write(json.dumps(dict(id=i,jsonrpc='2.0',method=method,params=params)).encode()+b'\n');p.stdin.flush()
   rpc(1,'initialize',dict(cwd='/tmp/home',provider='weyai',model=model,maxTokens=1024));deadline=time.monotonic()+35;stop=False
   def diagnostic(line):
    if line.startswith(b'WEEKLY_WIRE '):r['rawTransportRequests']+=1;r['wireModel']=json.loads(base64.b64decode(line.split()[-1]))['model']
    if line.startswith(b'DE_SALES_AUDIT '):r['toolAuditEntries']+=1
   def error_info(x):
    msg=json.dumps(x,ensure_ascii=False);r['errorSha256']=hashlib.sha256(msg.encode()).hexdigest();r['errorNamesUnlisted']=model in msg;r['rpcCode']=x.get('code') if isinstance(x,dict) and isinstance(x.get('code'),int) else None;r['reasonTerms']=re.findall(r'(?i)\b(?:provider|model|unknown|unrecognized|invalid|configured|registered|listed|match|matches|not|no|could|cannot|failed|resolve|for|available|found|verify13-unlisted|weyai|deployment-chat|support|does|offer|select|contain|have|catalog|exist)\b',str(x.get('message','')) if isinstance(x,dict) else '')[:45];r['errorClassification']=('unknown_model' if re.search(r'unknown|not found|not registered|unsupported|unavailable|not available|not exist|no configured model',msg,re.I) and re.search('model',msg,re.I) else 'unclassified')
   while not stop:
    channel,line=q.get(timeout=max(.05,deadline-time.monotonic()));
    if line is None:raise ValueError('early_eof')
    if channel=='diag':
     diagnostic(line)
     if r['rawTransportRequests']:break
     continue
    row=json.loads(line)
    if row.get('id')==1:
     r['container']=local_settings(holder.name)
     if 'error' in row:error_info(row['error']);r['deniedAt']='initialize';break
     assert row['result']['serverInfo']['name']=='deepseek-harness-sdk-runtime';rpc(2,'session/prompt',dict(sessionId=sid,contentBlocks=[{'type':'text','text':'你好'}]));r['initialized']=True
    elif row.get('id')==2 and 'error' in row:error_info(row['error']);r['deniedAt']='prompt';break
    elif row.get('method')=='session.event':
     ev=row['params']['event'];r['events'].append(ev['type']);
     if ev['type']=='turn/end':r['deniedAt']='turn/end';error_info(ev['data']['reason']);r['turnReason']=ev['data']['reason'].get('kind');stop=True
     elif 'error' in ev['type']:error_info(ev['data'])
   if not r['rawTransportRequests']:
    rpc(3,'shutdown',{});r['processExit']=p.wait(timeout=15)
  for t in threads:t.join(4)
  while not q.empty():
   channel,line=q.get_nowait();
   if line and channel=='diag':diagnostic(line)
  if r['rawTransportRequests']:r['outcome']='FAIL_UNLISTED_REACHED_TRANSPORT'
  elif r.get('deniedAt') and r.get('errorClassification')=='unknown_model' and r['toolAuditEntries']==0 and r.get('processExit')==0:r['outcome']='PASS'
 except Exception as e:r['error']=type(e).__name__
 out=ROOT/'qa/evidence'/('verify13-dm-model-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(2));out.mkdir();(out/'receipt.json').write_text(json.dumps(r,indent=2),encoding='utf8');print(out.relative_to(ROOT),{k:r.get(k) for k in ('outcome','deniedAt','errorClassification','rawTransportRequests','toolAuditEntries','error')});return int(r['outcome']!='PASS')
if __name__=='__main__':sys.exit(check())
