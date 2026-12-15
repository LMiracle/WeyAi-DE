"""Only fresh local namespaces + synthetic data. No live mode, no credential input."""
import ctypes,datetime,hashlib,json,os,queue,re,secrets,subprocess as sp,sys,threading,traceback
from contextlib import contextmanager
from pathlib import Path
H=Path(__file__).resolve().parent;ROOT=H.parents[2];S=ROOT/'qa/spikes';sys.path[:0]=[str(H),str(S/'ambiguous-dm')];from binding import bind,session
from native import Session,PERSONA,host,local_peer
from selected_turn import one

def sha(x):return hashlib.sha256(x.encode()).hexdigest()
def record(p,obj):
 with p.open('x',encoding='utf8') as f:json.dump(obj,f,ensure_ascii=False,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
@contextmanager
def stream(nonce):
 assert sys.platform=='win32' and re.fullmatch('[a-f0-9]{16}',nonce);b=ctypes.create_unicode_buffer(32768);assert 0<ctypes.windll.kernel32.GetSystemDirectoryW(b,len(b))<len(b);system=Path(b.value);m=H/('ns-'+nonce);m.mkdir();p=None
 try:
  argv=[str(system/'wsl.exe'),'-d','Ubuntu-22.04','--exec','/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/bin','LANG=C.UTF-8','timeout','-k','4','600','unshare','--mount','--propagation','private','--net','--ipc','--pid','--fork','--kill-child','--mount-proc','/bin/bash','--noprofile','--norc',(H/'isolated.sh').relative_to(ROOT).as_posix(),nonce,('rotation-first' if sys.argv[1:]==['--rotation-first'] else 'departure-first')];p=sp.Popen(argv,cwd=ROOT,env={'SystemRoot':str(system.parent),'WINDIR':str(system.parent)},stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL);q=queue.Queue()
  def reader():
   for line in p.stdout:q.put(line)
   q.put(b'')
  threading.Thread(target=reader,daemon=True).start()
  def line(n=120):
   data=q.get(timeout=n);assert data and len(data)<65536;return data.decode().strip()
  def frame(tag):
   s=line();
   if s.startswith('@'):raise ValueError(s)
   x=json.loads(s)
   if x.get('event')=='failure':raise ValueError(x['code'])
   assert x['event']==tag;return x
  def send(op,**args):p.stdin.write((json.dumps(dict(op=op,**args),ensure_ascii=True)+'\n').encode());p.stdin.flush()
  assert line(60)=='@isolated';assert re.fullmatch(r'cache_blobs=\d+ npm=246 deb=4',line(260));yield frame,send,p
 finally:
  if p:
   if not p.stdin.closed:p.stdin.close()
   try:p.wait(timeout=15)
   except sp.TimeoutExpired:p.terminate();p.wait(timeout=12)
   p.stdout.close()
  m.rmdir()

def run():
 assert sys.argv[1:] in ([],['--rotation-first']);nonce=secrets.token_hex(8);out=ROOT/'qa/evidence'/('verify13-dm-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+nonce[:4]);out.mkdir();report={'outcome':'BLOCKED','stage':'start','rotationFirst':bool(sys.argv[1:]),'model':'local-scripted','remoteAttempts':0,'nonce':nonce,'frames':{},'weeklyTurns':[]};print('evidence='+str(out.relative_to(ROOT)),flush=True)
 try:
  with stream(nonce) as (frame,send,p):
   def take(tag):report['stage']=tag;v=frame(tag);report['frames'][tag]=v;return v
   isolation=take('isolation');mid=take('mid');assert mid['sqlVerified'];record(out/'before-selection.json',{'mid':mid,'handoffToolTurns':0});send('continue');sel=take('selected');d=sel['selected']['decision'];b=bind(mid,d);report['stage']='handoff-native';answer,proof=one(b);report['handoffTurn']=proof;send('answer',text=answer);end=take('handoff');rs=end['sql']['rows'];assert any((r['dm'],r['quote'],r['id'],r['bodySha'])==(d['originDm'],d['originId'],end['effect']['id'],sha(answer)) for r in rs)
   report['stage']='weekly-start';first=frame('weekly')['prompt'];sid=session(first);report['weeklySid']=sid;receipts=[];hidden=list(isolation['markers'].values())+[mid['managerDm'],mid['oldDecisionId']];report['weeklyReceipts']=receipts
   with host(PERSONA,sid) as holder,local_peer() as model:
    rt=Session(holder,sid,model);report.update(runtime=rt.runtime,container=rt.container,toolHashes=rt.hashes,weeklyTurns=rt.turns)
    for i,stage in enumerate(('ask','total','region')):
     report['stage']='weekly-'+stage;v=first if i==0 else frame('weekly')['prompt'];assert session(v)==sid and v['author']=='A-group-member' and v['org_id']=='A' and v['employee']=='A-sales';ans=rt.turn(v['text'],v['message_id'],stage,hidden);send('weekly-answer',text=ans);ack=frame('weekly-ack');assert ack['source']==v['message_id'] and ack['answerDigest']==sha(ans);receipts.append(dict(input=v,reply=ack));
    rt.e.request('shutdown',{});assert rt.e.proc.wait(timeout=15)==0
   final=take('final');p.stdin.close();assert p.wait(timeout=30)==0;report['namespaceExit']=0
   expected=json.loads((ROOT/'qa/fixtures/sales-week/expected.json').read_bytes());assert [t['result'] for t in rt.turns]==[None,expected['total'],expected['byRegion']];assert final['noSendCount']==0;rows=final['sql']['rows'];
   for item in receipts:
    v=item['input'];reply=item['reply'];assert any((r['dm'],r['author'],r['quote'],r['bodySha'],r['id'])==(v['conversation'],'A-sales',v['message_id'],reply['answerDigest'],reply['id']) for r in rows)
   report.update(outcome='PASS',stage='complete')
 except Exception as e:
  code=str(e) if re.fullmatch('[@a-zA-Z0-9_-]{1,90}',str(e)) else type(e).__name__;report['error']=code;report['errorLocation']=[Path(v.filename).name+':'+str(v.lineno) for v in traceback.extract_tb(e.__traceback__)[-3:]]
 record(out/'receipt.json',report);print(json.dumps({k:report.get(k) for k in ['outcome','stage','remoteAttempts','error','errorLocation']}));return int(report['outcome']!='PASS')
if __name__=='__main__':sys.exit(run())
