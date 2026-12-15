"""One private offline seat → one installed Windows loopback model. No cloud fallback."""
from contextlib import closing,contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import hashlib,json,secrets,threading,time
MODEL='qwen2.5:1.5b';PIN='65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b'
def need(v,c='LOCAL_MODEL_INPUT'):
    if not v:raise ValueError(c)
def http(path,body=None):
    need(path in ('/api/tags','/api/chat'));raw=None if body is None else json.dumps(body).encode()
    with closing(HTTPConnection('127.0.0.1',11434,timeout=18)) as c:
        c.request('GET' if raw is None else 'POST',path,raw,{'Content-Type':'application/json'})
        with c.getresponse() as res:
            buf=res.read(131073);need(res.status==200 and len(buf)<=131072,'LOCAL_MODEL_UNAVAILABLE');return json.loads(buf)
def check_model():need(any(m.get('name')==MODEL and m.get('digest')==PIN for m in http('/api/tags')['models']),'LOCAL_MODEL_NOT_INSTALLED')
def valid(a):return type(a) is list and len(a)==2 and all(type(m) is dict and set(m)=={'role','content'} and m['role']==r and type(m['content']) is str and 0<len(m['content'].encode())<=limit for m,r,limit in zip(a,('system','user'),(8192,4096)))
def infer(messages):
    need(valid(messages));r=http('/api/chat',dict(model=MODEL,messages=messages,stream=False,options=dict(temperature=0,num_predict=96),keep_alive='3m'));m=r.get('message',{});a=m.get('content');need(r.get('model')==MODEL and r.get('done') is True and m.get('role')=='assistant' and not m.get('tool_calls') and type(a) is str and 0<len(a.strip().encode())<=4096,'LOCAL_MODEL_OUTPUT');return a.strip()
class Mailbox:
    def __init__(self):self.lock=threading.Condition();self.question=None;self.job=None;self.count=0;self.answers=[]
    def admit(self,q):
        with self.lock:
            need(self.question is None and self.job is None and self.count<32 and type(q) is str and 0<len(q.strip())<=800,'TURN_NOT_AVAILABLE');self.question=q
    def publish(self,a):
        with self.lock:
            need(valid(a) and self.job is None and self.question==a[1]['content'],'UNAPPROVED_MODEL_TURN');j=self.job={'id':secrets.token_hex(12),'messages':a,'taken':False,'done':False};self.question=None;self.count+=1
            try:
                need(self.lock.wait_for(lambda:j['done'],timeout=18),'LOCAL_MODEL_TIMEOUT');ans=j.get('answer');need(ans,'LOCAL_MODEL_FAILED');self.answers.append(hashlib.sha256(ans.encode()).hexdigest());return ans
            finally:self.job=None
    def take(self):
        with self.lock:
            j=self.job
            if j is None or j['taken']:return {'work':None}
            j['taken']=True;return {'work':{'id':j['id'],'messages':j['messages']}}
    def finish(self,q):
        with self.lock:
            j=self.job;need(j and j['taken'] and not j['done'] and q.get('id')==j['id'],'MODEL_JOB');v=q.get('answer');need(v is None or type(v) is str and 0<len(v.encode())<=4096);j.update(done=True,answer=v);self.lock.notify_all();return {'recorded':True}
@contextmanager
def serve(box):
    class H(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def do_POST(self):
            try:
                need(self.path=='/v1/chat/completions' and not self.headers.get('Authorization') and not self.headers.get('Transfer-Encoding'));n=int(self.headers['Content-Length']);need(0<n<=65536);d=json.loads(self.rfile.read(n));need(d['model']=='deployment-chat' and d.get('stream') is True and not d.get('tools'));s=box.publish(d['messages']);out=b''.join(b'data: '+json.dumps(dict(model='deployment-chat',id='rc1-local',object='chat.completion.chunk',choices=[dict(index=0,delta=x,finish_reason=y)])).encode()+b'\n\n' for x,y in ((dict(role='assistant',content=s),None),({},'stop')))+b'data: [DONE]\n\n';self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(out)));self.end_headers();self.wfile.write(out)
            except Exception:self.send_error(503)
    with ThreadingHTTPServer(('127.0.0.1',0),H) as srv:
        th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
        try:yield srv.server_port
        finally:srv.shutdown();th.join(4)
