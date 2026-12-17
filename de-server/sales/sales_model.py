"""Private loopback Ollama for the Windows sales trial. Never touch an existing listener."""
import json, hashlib, os, shutil, socket, subprocess, time, secrets, threading
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path

MODEL='qwen2.5:1.5b'
PIN='65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b'
TOOLS='read_weekly_sales'

def need(ok,code='SALES_PROTOCOL'):
    if not ok:raise ValueError(code)

class Local:
    def __init__(self,port):self.port=port
    def request(self,url,data=None):
        with closing(HTTPConnection('127.0.0.1',self.port,timeout=65 if url=='/api/generate' else getattr(self,'chat_timeout',13))) as c:
            c.request('GET' if data is None else 'POST',url,None if data is None else json.dumps(data).encode(),{'Content-Type':'application/json'})
            with c.getresponse() as r:
                raw=r.read(131073);need(r.status==200 and len(raw)<=131072,'LOCAL_MODEL_HTTP');return json.loads(raw)

    def chat(self,rows,schema=None):
        opts=dict(model=MODEL,messages=rows,stream=False,keep_alive='4m',options=dict(temperature=0,num_predict=128,num_ctx=4096))
        if schema:opts['format']=schema
        r=self.request('/api/chat',opts);m=r.get('message',{});s=m.get('content')
        need(r.get('done') is True and r.get('model')==MODEL and m.get('role')=='assistant' and isinstance(s,str) and 0<len(s.strip().encode())<=3000,'MODEL_OUTPUT')
        return s.strip()

    def infer(self,msgs):
        need(type(msgs) is list and 2<=len(msgs)<=12 and msgs[0]['role']=='system')
        if msgs[-1]['role']=='tool':
            need(msgs[-2]['tool_calls'][0]['function']['name']==TOOLS)
            data=msgs[-1]['content'];need(len(data)<1024 and isinstance(json.loads(data),dict))
            # The SDK requires a final answer. Monetary fields are rendered by the worker, not inferred.
            return {'text':self.chat([dict(role='system',content='用一句简短中文概述刚查得的销售汇总，金额不要改写。'),dict(role='user',content=data)])}
        need(msgs[-1]['role']=='user' and all(set(m)=={'role','content'} and type(m['content']) is str for m in msgs))
        prompt=('选择本次工具动作。只寒暄、文案、非数据问题选 chat。本周销售汇总、退款、净额选 total。'
                '按地区、分区、各区域、再按区域拆开等追问选 region。只判断最后一句。')
        schema={'type':'object','properties':{'action':{'type':'string','enum':['total','region','chat']}},'required':['action'],'additionalProperties':False}
        action=json.loads(self.chat([dict(role='system',content=prompt),*msgs[1:]],schema))['action']
        need(action in ('total','region','chat'))
        if action=='chat':return {'text':self.chat(msgs)}
        return {'view':action}

def ollama_executable():
    # Explorer can retain a stale PATH. Don't search the current directory.
    if os.name!='nt':
        exe=shutil.which('ollama')
        need(exe,'OLLAMA_MISSING')
        return exe
    candidates=[]
    for var,rel in [('LOCALAPPDATA','Programs/Ollama'),('ProgramFiles','Ollama')]:
        root=os.environ.get(var)
        if root:candidates.append(Path(root)/rel)
    candidates.extend(Path(x.strip('"')) for x in os.get_exec_path() if x)
    for folder in candidates:
        exe=folder/'ollama.exe'
        if exe.is_absolute() and folder.resolve()!=Path.cwd() and exe.is_file():
            return str(exe.resolve(strict=True))
    raise ValueError('OLLAMA_MISSING')


def model_root():
    configured=os.environ.get('OLLAMA_MODELS')
    roots=[Path(configured)] if configured else [Path('D:/DevTool/Repository/Ollama'),Path.home()/'.ollama/models']
    for root in roots:
        manifest=root/'manifests/registry.ollama.ai/library'/MODEL.replace(':','/')
        if manifest.is_file() and hashlib.sha256(manifest.read_bytes()).hexdigest()==PIN:
            return root
    need(any(r.is_dir() for r in roots),'MODELS_NOT_FOUND')
    raise ValueError('LOCAL_MODEL_NOT_INSTALLED')


@contextmanager
def local(port=0):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',port));port=sock.getsockname()[1]
    exe=ollama_executable()
    root=model_root()
    env=dict(os.environ,OLLAMA_HOST='127.0.0.1:'+str(port),OLLAMA_MODELS=str(root),OLLAMA_NO_CLOUD='1',OLLAMA_NUM_PARALLEL='1')
    engine=Local(port)
    with subprocess.Popen([exe,'serve'],env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as p:
        try:
            # The listener starts before GPU discovery is finished. Bound readiness separately.
            until=time.monotonic()+75
            while True:
                need(p.poll() is None and time.monotonic()<until,'LOCAL_START')
                try:
                    with closing(HTTPConnection('127.0.0.1',port,timeout=2)) as c:
                        c.request('GET','/api/tags')
                        with c.getresponse() as resp:
                            need(resp.status==200,'MODEL_INVENTORY');models=json.loads(resp.read(131072))['models']
                    break
                except OSError:time.sleep(.25)
            need(any(row.get('name')==MODEL and row.get('digest')==PIN for row in models),'LOCAL_MODEL_NOT_INSTALLED')
            r=engine.request('/api/generate',dict(model=MODEL,prompt='',stream=False,keep_alive='4m',options=dict(num_ctx=4096)))
            need(r.get('done') and p.poll() is None,'LOCAL_WARMUP')
            yield engine
        finally:
            if p.poll() is None:
                try:engine.request('/api/generate',dict(model=MODEL,prompt='',stream=False,keep_alive=0))
                except Exception:pass
                p.terminate();p.wait(10)
            with socket.socket() as sock:
                sock.settimeout(1);need(sock.connect_ex(('127.0.0.1',port))!=0,'LOCAL_STOP')

class Mailbox:
    def __init__(self):
        self.wait_seconds=14
        self.lock=threading.Condition();self.job=None;self.origins=[];self.calls=[];self.outcomes=[];self.last=None
    def admit(self,mid,text):
        with self.lock:self.origins.append((mid,text))
    def publish(self,body):
        msgs=body['messages'];need(body['model']=='deployment-chat' and body['stream'] is True)
        online=getattr(self,'online',False)
        if online:
            need(body.get('tools') in (None,[]) and msgs[-1]['role']=='user' and body.get('origin'),'ONLINE_TEXT_ONLY')
        else:need(len(body['tools'])==1 and body['tools'][0]['function']['name']==TOOLS)
        with self.lock:
            need(self.job is None and len(self.calls)<(100 if getattr(self,'resident',False) else 64),'TURN_LIMIT')
            if msgs[-1]['role']=='tool':
                prior=self.last;need(prior and msgs[:-2]==prior[0] and msgs[-1]['tool_call_id']==prior[1] and msgs[-2]['tool_calls']==[prior[2]],'UNBOUND_RESULT')
                mid=prior[3];self.last=None
            else:
                need(msgs[-1]['role']=='user' and self.origins,'MODEL_NOT_ADMITTED')
                selected=next((i for i,(origin,text) in enumerate(self.origins) if text==msgs[-1]['content'] and
                               (not online or origin==body['origin'])),None)
                need(selected is not None,'WRONG_QUESTION')
                mid,text=self.origins.pop(selected);self.last=None
            j=self.job=dict(id=secrets.token_hex(12),messages=msgs,taken=False,done=False)
            self.calls.append(mid)
            try:
                need(self.lock.wait_for(lambda:j['done'],timeout=self.wait_seconds),'MODEL_TIMEOUT');a=j.get('answer');need(type(a) is dict,'MODEL_FAILED')
                if 'view' in a:
                    need(not online,'ONLINE_TEXT_ONLY')
                    need(a['view'] in ('total','region') and msgs[-1]['role']=='user','INVALID_CALL')
                    fn=dict(name=TOOLS,arguments=json.dumps(dict(dataset='weekly-sales',view=a['view']),separators=(',',':')))
                    call=dict(id='sale-'+j['id'],type='function',function=fn)
                    self.last=(msgs,call['id'],call,mid);self.outcomes.append(dict(mid=mid,selection=a['view'],id=call['id']))
                    return dict(role='assistant',tool_calls=[dict(call,index=0)]),'tool_calls'
                s=a['text'];need(type(s) is str and 0<len(s.encode())<=4096)
                self.outcomes.append(dict(mid=mid,text_sha=hashlib.sha256(s.encode()).hexdigest()))
                return dict(role='assistant',content=s),'stop'
            finally:self.job=None
    def take(self):
        with self.lock:
            j=self.job
            if j is None or j['taken']:return {'work':None}
            j['taken']=True;return {'work':dict(id=j['id'],messages=j['messages'])}
    def finish(self,q):
        with self.lock:
            j=self.job;need(j and j['taken'] and not j['done'] and q.get('id')==j['id'])
            j.update(done=True,answer=q.get('answer'));self.lock.notify_all();return {'recorded':True}

@contextmanager
def serve(box):
    class H(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def do_POST(self):
            try:
                need(self.path=='/v1/chat/completions' and not self.headers.get('Authorization') and not self.headers.get('Transfer-Encoding'))
                n=int(self.headers['Content-Length']);need(0<n<=65536)
                delta,reason=box.publish(json.loads(self.rfile.read(n)))
                out=b''.join(b'data: '+json.dumps(dict(model='deployment-chat',id='sales-local',object='chat.completion.chunk',choices=[dict(index=0,delta=x,finish_reason=y)])).encode()+b'\n\n' for x,y in ((delta,None),({},reason)))+b'data: [DONE]\n\n'
                self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(out)));self.end_headers();self.wfile.write(out)
            except Exception as exc:
                box.outcomes.append(dict(error=str(exc) if type(exc) is ValueError and str(exc).isupper() else 'MODEL_PROTOCOL'));self.send_error(503)
    with ThreadingHTTPServer(('127.0.0.1',0),H) as srv:
        th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
        try:yield srv.server_port
        finally:srv.shutdown();th.join(4)
