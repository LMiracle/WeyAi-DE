"""Three serial prompts in one network-isolated Linux DSH. Host brokers only gated QA content."""
import base64
from contextlib import contextmanager, ExitStack
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import queue
import re
import runpy
import threading
import time

HERE=Path(__file__).resolve().parent
P=runpy.run_path(str(HERE/'policy.py'))
H=runpy.run_path(str(HERE/'host.py'))
need=P['need']
UUID=r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}'

def digest(bs): return hashlib.sha256(bs).hexdigest()

def unique_object(pairs):
    d={}
    for k,v in pairs:
        need(k not in d,'DUPLICATE_JSON_KEY');d[k]=v
    return d

def sse_text(status,media,data):
    need(status==200 and media=='text/event-stream' and len(data)<=2_000_000,'UPSTREAM_SHAPE')
    text=[];done=False;stop=False
    for line in data.splitlines():
        if not line.startswith(b'data:'):continue
        raw=line[5:].strip();need(not done,'SSE_AFTER_DONE')
        if raw==b'[DONE]':done=True;continue
        ob=json.loads(raw,object_pairs_hook=unique_object); cs=ob['choices'];need(isinstance(cs,list) and len(cs)<=1,'SSE_CHOICES')
        if not cs:continue  # optional usage trailer
        c=cs[0];delta=c['delta'];need(c.get('index',0)==0 and isinstance(delta,dict) and not delta.get('tool_calls') and not delta.get('function_call'),'SSE_DELTA')
        v=delta.get('content');need(v is None or type(v) is str,'SSE_TEXT');need(not stop,'SSE_AFTER_STOP');text.append(v or '')
        reason=c.get('finish_reason');need(reason in (None,'stop'),'SSE_FINISH');stop=reason=='stop'
    need(stop and done,'SSE_INCOMPLETE');return ''.join(text)

def public_sse(text):
    # Only the verified public completion goes back into DSH; do not persist hidden reasoning/metadata.
    def chunk(delta,reason):return b'data: '+json.dumps({'choices':[{'index':0,'delta':delta,'finish_reason':reason}]},ensure_ascii=False).encode()+b'\n\n'
    return chunk({'role':'assistant','content':text},None)+chunk({},'stop')+b'data: [DONE]\n\n'

class _Engine:
    def __init__(self,proc,out,mode,prepare):
        self.proc=proc;self.out=out;self.mode=mode;self.prepare=prepare;self.send=None
        self.q=queue.Queue();self.rpc_id=0;self.pending={};self.responses={};self.sid=None
        self.past=[];self.totals=None;self.bus=threading.Lock();self.failed=False;self.active=None
        self.receipt={'mode':mode,'session':None,'initializeCount':0,'providerRequests':0,'loopbackRequests':0,
                      'factSource':'parent-authorized-aggregates','dshToolCalls':0,'turns':[],'errorCode':None,
                      'failedTurn':None,'lastAdmissionRefusal':None}
        self.threads=[threading.Thread(target=self._read,args=(s,k),daemon=True) for s,k in [(proc.stderr,'wire'),(proc.stdout,'sdk')]]
        for t in self.threads:t.start()

    def _read(self,stream,kind):
        try:
            for line in stream:
                if kind=='wire' and not line.startswith(b'WEEKLY_WIRE '): continue
                self.q.put((kind,line))
        finally:
            if kind=='sdk':self.q.put(('eof',b''))

    def rpc(self,method,args):
        self.rpc_id+=1;i=self.rpc_id;self.pending[i]=method
        self.proc.stdin.write((json.dumps({'jsonrpc':'2.0','id':i,'method':method,'params':args})+'\n').encode());self.proc.stdin.flush();return i

    def pump(self,until,seconds):
        end=time.monotonic()+seconds
        while not until():
            remaining=end-time.monotonic();need(remaining>0,'SDK_TIMEOUT')
            try: kind,raw=self.q.get(timeout=remaining)
            except queue.Empty: raise ValueError('SDK_TIMEOUT') from None
            need(kind!='eof','SDK_EXIT');s=self.active
            if kind=='wire':
                need(s is not None and s['wire'] is None and len(raw)<=100000,'WIRE_UNEXPECTED')
                _,sid,slot,enc=raw.strip().split(b' ');need(slot==str(s['n']).encode(),'WIRE_SLOT')
                bs=base64.b64decode(enc,validate=True);ob=json.loads(bs,object_pairs_hook=unique_object)
                s['wire']=P['gate'](ob,self.sid,sid.decode('ascii'),s['n'],int(slot),self.past,s['text']);s['wireSha']=digest(bs)
                s['rawRoles']=[m['role'] for m in ob['messages']];s['historyPairs']=s['rawRoles'].count('assistant');continue
            m=json.loads(raw);need(m.get('jsonrpc')=='2.0','SDK_FRAME');i=m.get('id')
            if i is not None:
                need(i in self.pending and i not in self.responses,'SDK_RPC_ID');method=self.pending.pop(i)
                need('error' not in m,'SDK_'+method.replace('/','_').upper());self.responses[i]=m['result'];continue
            method=m.get('method');par=m.get('params',{})
            if 'sessionId' in par:need(par['sessionId']==self.sid,'SDK_FOREIGN_SESSION')
            if method!='session.event':continue
            need(self.sid and par['sessionId']==self.sid,'SDK_SESSION');ev=par['event'];t=ev['type'];d=ev.get('data',{})
            need(not t.startswith('tool/'),'SDK_UNEXPECTED_TOOL')
            if t=='agent/inbox/spliced':
                for v in d.get('inserted',[]):
                    need(s is not None and v['role']=='user' and v['content']==[{'type':'text','text':s['text']}] and not s['spliced'],'SDK_INBOX');s['spliced']=v['id']
            if t=='turn/start':
                need(s is not None and d['turn']==s['n'] and not s['started'],'SDK_TURN_START');s['started']=True
            if t=='assistant/message':
                need(s is not None and s['answer'] is None and d['turn']==s['n'] and d['step']==1,'SDK_ASSISTANT_TURN')
                msg=d['message'];need(msg['role']=='assistant' and msg['source']['kind']=='model' and msg['source']['provider']=='weyai' and msg['source']['model']=='deployment-chat','SDK_ASSISTANT_SOURCE')
                blocks=msg['content'];need(blocks and all(b.get('type')=='text' for b in blocks),'SDK_ASSISTANT_BLOCKS')
                s['answer']=''.join(b['text'] for b in blocks);s['assistantId']=msg['id']
            if t=='turn/end':
                need(s is not None and d['turn']==s['n'] and d['reason']['kind']=='completed' and not s['ended'],'SDK_END');s['ended']=True

    def start(self):
        i=self.rpc('initialize',{'cwd':'/tmp/home','provider':'weyai','model':'deployment-chat','maxTokens':1024})
        self.pump(lambda:i in self.responses,25);info=self.responses.pop(i)['serverInfo'];need(info['name']=='deepseek-harness-sdk-runtime','SDK_IDENTITY')
        self.receipt.update(initializeCount=1,runtime=info['name'],runtimeSha256=H['RUNTIME'],image=H['RT']['IMAGE'])

    def turn(self,sid,user_text,facts):
        need(self.bus.acquire(blocking=False),'ENGINE_BUSY')
        try:
            need(not self.failed,'ENGINE_ABORTED');n=len(self.past)+1
            try: text,clean=P['admission'](n,sid,self.sid,user_text,facts,self.totals)
            except P['PolicyError'] as exc:
                self.receipt['lastAdmissionRefusal']=str(exc);raise
            self.sid=sid;self.receipt['session']=sid
            self.active=s={'n':n,'text':text,'wire':None,'spliced':None,'started':False,'answer':None,'ended':False}
            try:
                i=self.rpc('session/prompt',{'sessionId':sid,'contentBlocks':[{'type':'text','text':text}]})
                self.pump(lambda:s['wire'] is not None and i in self.responses and s['spliced'] and s['started'],25)
                mid=self.responses.pop(i)['messageId'];need(type(mid) is str and re.fullmatch(UUID,mid) and mid==s['spliced'] and mid not in [r['sdk_message_id'] for r in self.receipt['turns']],'SDK_ENQUEUE_ID')
                s['mid']=mid
                if self.send is None:self.send=self.prepare()
                key='providerRequests' if self.mode=='live' else 'loopbackRequests'
                need(self.receipt[key]==n-1,'BROKER_BUDGET');self.receipt[key]+=1  # count attempted sends, including failed sends
                status,media,data=self.send(s['wire']);s['httpStatus']=status;answer=sse_text(status,media,data)
                need(P['exact_answer'](n,clean,answer),'MODEL_ANSWER_OUTSIDE_CONTRACT')
                tmp=self.out/(str(n)+'.part');tmp.write_bytes(public_sse(answer));tmp.replace(self.out/(str(n)+'.sse'))
                self.pump(lambda:s['ended'],20);need(s['answer']==answer,'SDK_FINAL_MISMATCH');need(re.fullmatch(UUID,s['assistantId']),'SDK_ASSISTANT_ID')
                w=self.rpc('session/wait',{'sessionId':sid});self.pump(lambda:w in self.responses,15);self.responses.pop(w)
                self.receipt['turns'].append({'turn':n,'stage':clean['stage'],'session':sid,'sdk_message_id':mid,'sdk_assistant_id':s['assistantId'],
                    'sdkSpliced':True,'finish':'completed','httpStatus':status,'httpMedia':media,'httpStopAndDone':True,
                    'dshFinalMatchesModel':True,'completeWireChecked':True,'rawWireSha256':s['wireSha'],
                    'priorPairsObserved':s['historyPairs'],'rawWireRoles':s['rawRoles'],'localReminderRemoved':True,
                    'wireRoles':[m['role'] for m in s['wire']['messages']],
                    'modelTextSha256':digest(answer.encode()),'dshTextSha256':digest(s['answer'].encode())})
                self.past.append((text,s['answer']))
                if n==2:self.totals={k:clean[k] for k in P['METRICS']}
                return s['answer']
            except Exception as exc:
                self.failed=True;code=safe(exc);self.receipt['errorCode']=code
                h=re.fullmatch(r'UPSTREAM_HTTP_([1-5][0-9]{2})',code)
                self.receipt['failedTurn']={'turn':n,'stage':clean['stage'],'session':sid,'sdk_message_id':s.get('mid'),
                    'priorPairsObserved':s.get('historyPairs'),'rawWireSha256':s.get('wireSha'),
                    'httpStatus':int(h[1]) if h else s.get('httpStatus'),'errorCode':code}
                raise ValueError(code) from None
            finally:self.active=None
        finally:self.bus.release()

    def proof(self): return deepcopy(self.receipt)

    def close(self):
        if not self.failed:
            i=self.rpc('shutdown',{});self.pump(lambda:i in self.responses,10);need(self.proc.wait(timeout=10)==0,'SDK_SHUTDOWN')
        for t in self.threads:
            if not self.failed:t.join(2)


def safe(exc):
    # Only our own fixed labels / the endpoint's fixed ProbeError diagnostics cross the API.
    if isinstance(exc,P['PolicyError']):return str(exc)
    if type(exc) is ValueError and str(exc) in ('SDK_TIMEOUT','RUNTIME_PINS'):return str(exc)
    if type(exc).__name__=='ProbeError' and (str(exc) in {'CONFIG_SCOPE','CONFIG_NOT_FOUND','CONFIG_INVALID','HTTPS_BASE_REQUIRED','UNRECOGNIZED_ENDPOINT_SHAPE','RESPONSE_TOO_LARGE'} or re.fullmatch(r'UPSTREAM_HTTP_[1-5][0-9]{2}',str(exc))):return str(exc)
    if type(exc).__name__=='ProbeError' and re.fullmatch(r'TRANSPORT_[A-Za-z]{1,48}',str(exc)):return str(exc)
    return 'ENGINE_'+type(exc).__name__.upper() if type(exc).__name__ in ('FileNotFoundError','TimeoutExpired','ConnectionError','BrokenPipeError','OSError','KeyError','ValueError','TypeError','UnicodeError','JSONDecodeError') else 'ENGINE_ERROR'

@contextmanager
def engine(*,mode='live'):
    need(mode in ('live','offline'),'MODE')
    with ExitStack() as stack:
        def prepare():
            if mode=='offline': return stack.enter_context(runpy.run_path(str(HERE/'offline_peer.py'))['peer']())
            endpoint=runpy.run_path(str(HERE.parents[1]/'server-model/live_endpoint.py'));cfg=endpoint['config']()
            def send(body):
                status,media,data=endpoint['send'](cfg,body);need(cfg[3].encode() not in data,'UPSTREAM_SECRET_ECHO');return status,media,data
            return send
        try:
            proc,out=stack.enter_context(H['host'](P['PERSONA']));e=_Engine(proc,out,mode,prepare);e.start()
        except Exception as exc:raise ValueError(safe(exc)) from None
        try:yield e
        except BaseException:raise  # caller's error is not a runtime diagnostic
        else:
            try:e.close()
            except Exception as exc:raise ValueError(safe(exc)) from None
