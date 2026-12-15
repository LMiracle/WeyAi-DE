"""Guest mailbox. Only the employee's local socket UID can enqueue; no external route or key."""
from contextlib import contextmanager
from http.server import HTTPServer, BaseHTTPRequestHandler
import json, re, secrets, threading
from pathlib import Path


def need(ok,code):
    if not ok:raise ValueError(code)


def sse(obj):
    c,=obj['choices'];m=c['message']; why=c['finish_reason']
    need(m['role']=='assistant' and why in ('stop','tool_calls'),'MODEL_CHOICE')
    delta={'role':'assistant'}
    if why=='stop':delta['content']=m['content']
    else:
        tool,=m['tool_calls'];delta['tool_calls']=[dict(tool,index=0)]
    def part(d,f):
        return b'data: '+json.dumps({'id':'chatcmpl-local','object':'chat.completion.chunk','model':'deployment-chat','choices':[{'index':0,'delta':d,'finish_reason':f}]},ensure_ascii=False,separators=(',',':')).encode()+b'\n\n'
    return part(delta,None)+part({},why)+b'data: [DONE]\n\n'


class Mailbox:
    def __init__(self):self.cv=threading.Condition();self.job=None
    def submit(self,body):
        with self.cv:
            need(self.job is None,'MODEL_BUSY');token=secrets.token_hex(16)
            self.job={'id':token,'body':body,'phase':'queued','result':None};return token
    def take(self):
        with self.cv:
            if self.job is None or self.job['phase']!='queued':return None
            self.job['phase']='issued';return {k:self.job[k] for k in ('id','body')}
    def finish(self,token,result):
        with self.cv:
            if not self.job or self.job['phase']!='issued' or self.job['id']!=token:return False
            self.job.update(phase='settled',result=result);self.cv.notify_all();return True
    def wait(self,token,timeout,pulse=None):
        import time
        deadline=time.monotonic()+timeout
        with self.cv:
            need(self.job and self.job['id']==token,'MODEL_UNKNOWN')
            try:
                while self.job['phase']!='settled':
                    left=deadline-time.monotonic();need(left>0,'MODEL_TIMEOUT')
                    if not self.cv.wait_for(lambda:self.job['phase']=='settled',min(3,left)) and pulse:pulse()
                return self.job['result']
            finally:self.job=None


def employee_socket(src,dst):
    local='0100007F:%04X'%src;remote='0100007F:%04X'%dst
    for line in Path('/proc/net/tcp').read_text().splitlines()[1:]:
        f=line.split()
        if f[1:4]==[local,remote,'01']:return f[7]=='61124'
    return False

@contextmanager
def listener(box):
    class H(BaseHTTPRequestHandler):
        timeout=5
        def log_message(self,*_):pass
        def do_POST(self):
            try:
                need(self.path=='/v1/chat/completions' and employee_socket(self.client_address[1],self.server.server_port),'MODEL_ROUTE')
                sizes=self.headers.get_all('Content-Length',[])
                need(len(sizes)==1 and re.fullmatch('[1-9][0-9]{0,4}',sizes[0]) and int(sizes[0])<=32768 and 'Transfer-Encoding' not in self.headers and 'Authorization' not in self.headers,'MODEL_HEADERS')
                body=json.loads(self.rfile.read(int(sizes[0])));need(body.get('model')=='deployment-chat','MODEL_ALIAS');token=box.submit(body)
            except (ValueError,KeyError,TypeError,AttributeError):
                self.send_response(403);self.send_header('Content-Length','0');self.end_headers();return
            # Comments keep the SDK's idle read alive; they never signal a successful model turn.
            try:
                self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Connection','close');self.end_headers()
                def pulse():self.wfile.write(b': pending\n\n');self.wfile.flush()
                res=box.wait(token,55,pulse);need('choices' in res,'MODEL_REFUSED');self.wfile.write(sse(res))
            except (ValueError,KeyError,TypeError,AttributeError,OSError):pass  # EOF without [DONE] fails the DSH guard.
    with HTTPServer(('127.0.0.1',0),H) as srv:
        thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
        try:yield f'http://127.0.0.1:{srv.server_port}/v1'
        finally:srv.shutdown();thread.join(5)
