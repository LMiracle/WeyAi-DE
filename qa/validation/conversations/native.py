"""Use native SDK prompts only. Never invoke the tool from this host or read the tables here."""
import json,os,subprocess,sys
from contextlib import contextmanager
from pathlib import Path
H=Path(__file__).resolve().parent;N=H.parents[1]/'spikes/weekly-tool-dsh'
sys.path.insert(0,str(N))
from host import host
from sdk import SDK,parse
from policy import TOOL,PERSONA,OPTIONS,REMINDER,NAME,user,exact,clean_response
from peer import chunks
from run import local_settings
sys.path.append(str(N.parent/'weekly-native-im'))
from contract import need,canon,digest,privacy
FIRST='你好';CONFIRMED='汇总本周销售';FOLLOW='再按区域拆开';ASK='你好，我可以帮你汇总本周销售。'

@contextmanager
def local_peer():
 env={k:os.environ[k] for k in ('SystemRoot','WINDIR') if k in os.environ};proc=subprocess.Popen([sys.executable,'-I','-B',str(H/'offline_model.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env)
 try:
  def send(w):
   proc.stdin.write((json.dumps(w,ensure_ascii=True)+'\n').encode());proc.stdin.flush();reply=parse(proc.stdout.readline(32000));need(set(reply)=={'delta','finish'},'LOCAL_MODEL');return chunks(reply['delta'],reply['finish'])
  yield send
 finally:
  proc.stdin.close()
  try:proc.wait(timeout=5)
  except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=2)
  proc.stdout.close()

class Session:
 def __init__(self,holder,sid,send):
  self.e=SDK(holder,sid);self.sid=sid;self.send=send;self.raw=[];self.public=[];self.turns=[];self.cids=set();self.runtime=self.e.initialize();self.container=local_settings(holder.name);self.hashes=holder.productHashes
 def turn(self,prompt,ref,stage,hidden):
  e=self.e;w0=len(e.wires);a0=len(e.audits);v0=len(e.events);n=len(self.turns)+1;need(((stage,prompt),n) in [(('ask',FIRST),1),(('total',CONFIRMED),2),(('region',FOLLOW),3)],'STAGE');tool=stage!='ask';aud=[];cid=None;result=None;toolmsg=None;wlog=[]
  rid=e.prompt(prompt);e.wait(lambda:len(e.wires)==w0+1 and rid in e.replies);mid=e.replies.pop(rid)['messageId'];events=lambda:e.events[v0:];inserted=[v for t in events() if t['type']=='agent/inbox/spliced' for v in t['data']['inserted']];need(len(inserted)==1 and inserted[0]['id']==mid and inserted[0]['content']==[{'type':'text','text':prompt}],'INBOX')
  prefix=self.raw+[user(prompt)] if self.raw else [{'role':'system','content':PERSONA},user(prompt),user(REMINDER)];pub=self.public+[{'role':'user','content':prompt}]
  def relay(ix,expected,public):
   body=e.wires[w0+ix];privacy(body,hidden);need(exact(body,dict(OPTIONS,messages=expected,tools=[TOOL])),'RAW_CONTEXT');wire={'messages':public,'tools':body['tools']};privacy(wire,hidden);data=self.send(wire);call,answer=clean_response(200,'text/event-stream',data);wlog.append({'rawDigest':digest(canon(body)),'publicDigest':digest(canon(wire)),'publicRoles':[m['role'] for m in public],'wireSlot':w0+ix+1});return data,call,answer
  bs,call,answer=relay(0,prefix,pub)
  if tool:
   expected_args={'dataset':'weekly-sales','view':stage};need(call and exact(call['args'],expected_args) and call['id'] not in self.cids,'LOCAL_MODEL_SELECTION');self.cids.add(call['id']);cid=call['id'];e.reply(w0+1,bs);e.wait(lambda:len(e.wires)==w0+2 and any(x['type']=='tool/result' for x in events()) and len(e.audits)>=a0+6)
   picked=[x['data'] for x in events() if x['type'] in ('assistant/message','tool/call','tool/result')];need(len(picked)==3,'CALL_CHAIN');am,tc,tr=picked;block=am['message']['content'];need(len(block)==1 and block[0]['type']=='tool-call' and block[0]['name']==NAME and block[0]['id']==cid and exact(parse(block[0]['arguments']),expected_args) and am['step']==1 and am['message']['source']['kind']=='model','MODEL_EVENT');need(tc['callId']==cid and tc['name']==NAME and exact(parse(tc['arguments']),expected_args),'TOOL_EVENT');tm=tr['message'];need(tm['role']=='tool' and tm['source']=={'kind':'tool','callId':cid} and tm['toolCallId']==cid and tm['isError'] is False and len(tm['content'])==1 and tm['content'][0]['type']=='text','TOOL_RESULT');content=tm['content'][0]['text'];result=parse(content);toolmsg=tm['id'];aud=e.audits[a0:];need([a['type'] for a in aud]==['decision','data-open','data-read','data-open','data-read','complete'] and aud[0]['allow'] is True and all(a['callId']==cid and a['sessionId']==self.sid and a['revision']==1 for a in aud) and [a['file'] for a in aud[1:5]]==['sales.csv','sales.csv','refunds.csv','refunds.csv'],'TOOL_AUDIT')
   # Compare original DSH transcript including the SDK-rendered tool result BEFORE the next response.
   rawpair=e.wires[w0+1]['messages'][-2:];ar={'role':'assistant','content':None,'tool_calls':[{'id':cid,'type':'function','function':{'name':NAME,'arguments':block[0]['arguments']}}]};rt={'role':'tool','tool_call_id':cid,'content':content};need(exact(rawpair,[ar,rt]),'CALL_CONTEXT');prefix=prefix+rawpair;pub=pub+rawpair
   bs,again,answer=relay(1,prefix,pub);need(again is None,'UNEXPECTED_SECOND_TOOL');e.reply(w0+2,bs)
  else:
   need(call is None and answer==ASK,'CLARIFICATION_WITHOUT_READ');e.reply(w0+1,bs)
  e.wait(lambda:any(t['type']=='turn/end' for t in events()));e.request('session/wait',{'sessionId':self.sid});key=('turn/start','step/start','assistant/message','tool/call','tool/result','step/end','turn/end');chain=[x for x in events() if x['type'] in key];types=[x['type'] for x in chain];expected=['turn/start','step/start','assistant/message']+(['tool/call','tool/result','step/end','step/start','assistant/message'] if tool else [])+['step/end','turn/end'];need(types==expected and chain[-1]['data']['reason']=={'kind':'completed'} and all(x['data']['turn']==n for x in chain),'TURN_END');need((len(e.audits)-a0)==(6 if tool else 0),'UNEXPECTED_AUDIT');msg=chain[-3]['data']['message'];need(msg['source']['kind']=='model' and msg['source']['provider']=='weyai' and msg['content']==[{'type':'text','text':answer}],'SDK_FINAL_TEXT');privacy(answer,hidden);self.raw=prefix+[{'role':'assistant','content':answer}];self.public=pub+[{'role':'assistant','content':answer}];self.turns.append(dict(stage=stage,sid=self.sid,ref=ref,inputDigest=digest(prompt),sdkPromptId=mid,callId=cid,tool=NAME if tool else None,args=call['args'] if tool else None,toolResultId=toolmsg,result=result,audit=aud,wires=wlog,chain=[{k:x[k] for k in ('seq','type')} for x in chain],seqTurn=n,sdkAnswerId=msg['id'],answerDigest=digest(answer),finalMatchesPeer=True,completed=True));return answer