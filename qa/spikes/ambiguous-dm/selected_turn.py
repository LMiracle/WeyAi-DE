"""One offline Linux DSH prompt, exclusively for the already resolved original discussion."""
import json,sys,os,subprocess
from pathlib import Path
from contextlib import contextmanager
H=Path(__file__).resolve().parent;N=H.parent/'weekly-tool-dsh';sys.path.insert(0,str(N))
from host import host
from sdk import SDK,parse
from run import local_settings,verify_audit
from policy import OPTIONS,PERSONA,REMINDER,user,exact,NAME,TOOL,clean_response
from peer import chunks
from binding import need,h

@contextmanager
def model():
 env={k:os.environ[k] for k in ('SystemRoot','WINDIR') if k in os.environ};p=subprocess.Popen([sys.executable,'-B','-I',str(H/'model.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env)
 def send(body):
  p.stdin.write((json.dumps(body)+'\n').encode());p.stdin.flush();res=json.loads(p.stdout.readline(32000));need(type(res) is list and len(res)==2,'LOCAL_RESPONSE');return chunks(*res)
 try:yield send
 finally:
  p.stdin.close()
  try:p.wait(timeout=5)
  except subprocess.TimeoutExpired:p.kill();p.wait(timeout=2)
  p.stdout.close()

def canonical(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'))
def one(b):
 r=b['origin'];other=b['other'];sid=b['sid'];prompt=r['text']+'\n已确认的统计口径：按退款日扣除退款。';hidden=[other[k] for k in ('message_id','conversation','text')]+[b['decision'],b['question'],'SYNTH-A-MANAGER-ONLY','SYNTH-B-DM-ONLY'];need(all(k not in prompt for k in hidden),'PRIVATE_PROMPT');log=[]
 with host(PERSONA,sid) as holder,model() as send:
  e=SDK(holder,sid);name=e.initialize();boundary=local_settings(holder.name);base=[{'role':'system','content':PERSONA},user(prompt),user(REMINDER)];pub=[{'role':'user','content':prompt}];req=e.prompt(prompt);e.wait(lambda:len(e.wires)==1 and req in e.replies);mid=e.replies.pop(req)['messageId'];entered=[v for ev in e.events if ev['type']=='agent/inbox/spliced' for v in ev['data']['inserted']];need(len(entered)==1 and entered[0]['id']==mid and entered[0]['content']==[{'type':'text','text':prompt}],'SDK_INPUT')
  def relay(i,ctx,visible):
   body=e.wires[i];need(exact(body,dict(OPTIONS,messages=ctx,tools=[TOOL])) and all(k not in canonical(body) for k in hidden),'WRONG_MODEL_CONTEXT');public={'tools':body['tools'],'messages':visible};log.append({'rawSha':h(canonical(body)),'peerSha':h(canonical(public)),'roles':[x['role'] for x in visible]});bs=send(public);call,ans=clean_response(200,'text/event-stream',bs);return bs,call,ans
  bs,call,answer=relay(0,base,pub);need(call and call['args'] in ({'dataset':'weekly-sales','view':'region'},{'dataset':'weekly-sales','view':'total'}),'BAD_MODEL_TOOL');cid=call['id'];e.reply(1,bs);e.wait(lambda:len(e.wires)==2 and len(e.audits)>=6 and any(x['type']=='tool/result' for x in e.events));am,tc,tr=[x['data'] for x in e.events if x['type'] in ('assistant/message','tool/call','tool/result')];v,=am['message']['content'];need(v['type']=='tool-call' and v['name']==NAME and v['id']==cid and exact(parse(v['arguments']),call['args']) and am['message']['source']['kind']=='model' and tc['callId']==cid and tc['name']==NAME and exact(parse(tc['arguments']),call['args']),'SDK_TOOL_CALL');tm=tr['message'];need(tm['role']=='tool' and tm['source']=={'kind':'tool','callId':cid} and tm['toolCallId']==cid and tm['isError'] is False and len(tm['content'])==1 and tm['content'][0]['type']=='text','NATIVE_RESULT');value=tm['content'][0]['text'];audit=e.audits[:];verify_audit(audit,sid,cid,True);pair=[{'role':'assistant','content':None,'tool_calls':[{'type':'function','id':cid,'function':{'name':NAME,'arguments':v['arguments']}}]},{'role':'tool','tool_call_id':cid,'content':value}];bs,again,answer=relay(1,base+pair,pub+pair);need(again is None and answer and len(answer)<300,'BAD_FINAL');e.reply(2,bs);e.wait(lambda:any(x['type']=='turn/end' for x in e.events));e.request('session/wait',{'sessionId':sid});seen=[x for x in e.events if x['type'] in ('turn/start','assistant/message','tool/call','tool/result','turn/end')];need([x['type'] for x in seen]==['turn/start','assistant/message','tool/call','tool/result','assistant/message','turn/end'] and seen[-1]['data']['reason']=={'kind':'completed'} and len(e.audits)==6,'INCOMPLETE_TURN');end=seen[-2]['data']['message'];need(end['source']['kind']=='model' and end['source']['provider']=='weyai' and end['content']==[{'type':'text','text':answer}],'SDK_FINAL');e.request('shutdown',{});need(e.proc.wait(timeout=15)==0,'SDK_EXIT');proof={'source':{k:r[k] for k in ('message_id','author','org_id','employee','conversation')},'sid':sid,'sdk':name,'promptId':mid,'callId':cid,'arguments':call['args'],'nativeToolResultId':tm['id'],'nativeValue':parse(value),'finalMessageId':end['id'],'answerDigest':h(answer),'sdkChain':[{k:x[k] for k in ('seq','type')} for x in seen],'audit':audit,'modelWire':log,'model':'local-scripted','remoteModelAttempts':0,'container':boundary,'product':holder.productHashes};return answer,proof
