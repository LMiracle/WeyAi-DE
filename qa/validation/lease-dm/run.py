"""Bounded, no-egress lease/IM/DSH integration. Model peer scripted; no .env use."""
import datetime as dt,hashlib,json,os,queue,re,secrets,subprocess as sp,sys,threading,traceback
from pathlib import Path
H=Path(__file__).resolve().parent;R=H.parents[2];tools=R/'qa/spikes/weekly-tool-dsh';sys.path.insert(0,str(tools));from host import host,RUNTIME
from sdk import SDK
from peer import chunks
nonce=secrets.token_hex(8);out=R/'qa/evidence'/('verify13-lease-dm-'+nonce);mount=H/('ns-'+nonce);out.mkdir();mount.mkdir();sid='de-'+secrets.token_hex(12);fixtures=[*H.glob('*.mjs'),*H.glob('*.py'),H/'isolated.sh',R/'de-client/authorization/lease-action.mjs',R/'de-server/lifecycle/lifecycle.py',R/'qa/evidence/t05-web-20261208-004831/attempt1/web.sqlite',*(tools/x for x in ['sdk.py','host.py','transport.mjs','peer.py']),*(R/'qa/spikes/t03-im-bridge'/x for x in ['host.ts','http.mjs','materialize.py']),R/'de-im/upstream.lock.json'];pins=lambda:{x.relative_to(R).as_posix():hashlib.sha256(x.read_bytes()).hexdigest() for x in fixtures}; report=dict(scope='isolated IM/PG + real DSH + scripted local model + signed config + unavailable management fixture; no release binary install',result='FAIL',externalModelAttempts=0,sources=pins(),session=sid,runtime=RUNTIME,markers=[],turns=[],frames=[],command='python -I -B -X utf8 qa/validation/lease-dm/run.py');p=None;stage='boot'
def need(v,code):
 if not v:raise ValueError(code)
try:
 with host('Reply only with the requested marker.',sid) as holder:
  e=SDK(holder,sid);report['sdk']=e.initialize();stage='im';env={k:os.environ[k] for k in ('SystemRoot','WINDIR')};cmd=[str(Path(env['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04','--exec','/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/bin','LANG=C.UTF-8','timeout','-k','3','260','unshare','--mount','--propagation','private','--net','--ipc','--pid','--fork','--kill-child','--mount-proc','/bin/bash','--noprofile','--norc','qa/validation/lease-dm/isolated.sh',nonce];p=sp.Popen(cmd,cwd=R,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,env=env);q=queue.Queue()
  def read():
   for line in p.stdout:q.put(line)
   q.put(None)
  threading.Thread(target=read,daemon=True).start();dm=None
  while True:
   line=q.get(timeout=150)
   if line is None:break
   need(len(line)<32768,'FRAME_BOUND');line=line.decode().strip()
   if re.fullmatch(r'@[a-z_]+|cache_blobs=\d+ npm=\d+ deb=\d+',line):report['markers'].append(line);continue
   frame=json.loads(line);kind=frame['event'];stage=kind;report['frames'].append(frame)
   if kind!='model':continue
   i=frame['i'];v=frame['input'];need(i==len(report['turns'])+1 and 1<=i<=3 and (v['org'],v['emp'])==('A','A-sales'),'MODEL_BINDING');dm=dm or v['room'];need(dm==v['room'],'DM_CHANGE');w=len(e.wires);n=len(e.events);r=e.prompt(v['text']);e.wait(lambda:len(e.wires)==w+1 and r in e.replies);mid=e.replies.pop(r)['messageId'];ms=e.wires[-1]['messages'];need(any(nonce in json.dumps(m,ensure_ascii=False) for m in ms if m['role']=='user'),'MISSING_FIRST_TURN');need(any(v['text'] in json.dumps(m,ensure_ascii=False) for m in ms if m['role']=='user'),'CURRENT_INPUT');need(sum(m['role']=='assistant' for m in ms)==i-1,'LOST_HISTORY');ans=f'LEASE-{nonce}-{i}';e.reply(w+1,chunks({'content':ans},'stop'));e.wait(lambda:any(x['type']=='turn/end' for x in e.events[n:]));e.request('session/wait',{'sessionId':sid});events=e.events[n:];end=next(x for x in events if x['type']=='turn/end');msg=next(x['data']['message'] for x in reversed(events) if x['type']=='assistant/message');need(end['data']['reason']=={'kind':'completed'} and msg['content']==[{'type':'text','text':ans}] and not e.audits,'DSH_TURN');report['turns'].append({'i':i,'dm':dm,'origin':v['id'],'input':mid,'answer':msg['id'],'text':msg['content'][0]['text'],'priorAssistantTurns':i-1,'source':msg['source']['kind']});p.stdin.write(json.dumps({'id':v['id'],'text':msg['content'][0]['text']}).encode()+b'\n');p.stdin.flush()
  report['imExit']=p.wait(timeout=10);need(report['imExit']==0 and '@signer_exited' in report['markers'],'IM_NOT_VERIFIED');views,obs=report['frames'][-2:];need(views['event']=='views' and obs['event']=='observed' and views['rows']==obs['rows'] and len(report['turns'])==len(e.wires)==3 and views['origins'][:3]==[t['origin'] for t in report['turns']],'RECEIPT_JOIN');need([r['body'] for r in obs['rows'] if r['author']=='A-sales']==[t['text'] for t in report['turns'][:2]],'CONTENT_JOIN');e.request('shutdown',{});report['dshExit']=e.proc.wait(timeout=15);need(report['dshExit']==0 and report['sources']==pins(),'FINAL_INPUT');report['result']='PASS_FIXTURE'
except Exception as ex:
 report['at']=stage;report['error']=str(ex) if re.fullmatch('[A-Z0-9_]{1,80}',str(ex)) else type(ex).__name__;report['lines']=[f'{Path(t.filename).name}:{t.lineno}' for t in traceback.extract_tb(ex.__traceback__)[-3:]]
finally:
 if p:
  p.stdin.close()
  try:p.wait(timeout=9)
  except sp.TimeoutExpired:p.terminate();p.wait(timeout=6)
  p.stdout.close()
 mount.rmdir();report['finished']=dt.datetime.now().astimezone().isoformat();(out/'receipt.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
print(out.relative_to(R),report['result'],report['markers'],report.get('error'),report.get('lines'),[(x['event'],x.get('stage')) for x in report['frames']]);sys.exit(0 if report['result']=='PASS_FIXTURE' else 1)
