"""Loopback OpenAI transport to the selected Ollama server. DSH owns all tool decisions."""
from contextlib import contextmanager
from http.client import HTTPConnection,HTTPSConnection
from http.server import BaseHTTPRequestHandler,HTTPServer
import json,threading
from urllib.parse import urlsplit

def local_limit(model,body):
    if model!='qwen3:4b' or not body.get('tools'):
        return 512
    # Ollama counts the reasoning preamble against completion tokens too.
    # A resumed user turn may need to plan multiple reads before its first call.
    return 4096


def qwen_stream(lines):
    # The pinned Ollama qwen3:4b emits an untagged preamble ending in </think>.
    # Strip before SDK persistence. Never release a truncated preamble.
    marker='</think>';pending='';visible=False
    for line in lines:
        if line.startswith(b'data: {'):
            packet=json.loads(line[6:]);changed=False
            for choice in packet.get('choices',[]):
                delta=choice.get('delta',{})
                if not visible and delta.get('content'):
                    prefix,sep,suffix=(pending+delta['content']).partition(marker)
                    pending=prefix[-(len(marker)-1):];visible=bool(sep)
                    delta['content']=suffix;changed=True
            if changed:line=b'data: '+json.dumps(packet).encode()+b'\n'
        yield line

@contextmanager
def local_provider(endpoint,model,reserve,receipt,*,remote=None):
    target=urlsplit(endpoint)
    if remote is not None:
        if target.scheme!='https' or target.username or target.password or target.query or target.fragment or not remote.get('Authorization'):raise ValueError('REMOTE_ENDPOINT')
    elif target.scheme!='http' or target.hostname not in ('host.docker.internal','127.0.0.1') or target.path not in ('','/') or not target.port:raise ValueError('LOCAL_ENDPOINT')
    class Proxy(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            conn=(HTTPSConnection if remote is not None else HTTPConnection)(target.hostname,target.port,timeout=120)
            sent=False
            try:
                size=int(self.headers.get('Content-Length','0'))
                if self.path!='/v1/chat/completions' or not 0<size<=4*1024*1024:raise ValueError('MODEL_REQUEST')
                body=json.loads(self.rfile.read(size))
                if body.get('model')!=model or body.get('stream') is not True:raise ValueError('MODEL_ROUTE')
                if getattr(self.server,'memory_notice',None):
                    # Never persist retrieved context in the SDK transcript.
                    notice=getattr(self.server,'memory_notice','')
                    if notice:
                        messages=body['messages']
                        at=max(i for i,m in enumerate(messages) if m.get('role')=='user')
                        messages.insert(at,dict(role='user',content=notice))
                if remote is None:
                    limit=local_limit(model,body)
                    body.update(temperature=0,max_tokens=limit,reasoning_effort='none')
                else:
                    body={k:body[k] for k in ('model','messages','tools','stream') if k in body}
                    body.update(store=False,max_tokens=2048)
                body['stream_options']={'include_usage':True}
                mid=reserve()
                path=self.path if remote is None else target.path.rstrip('/')+'/chat/completions'
                conn.request('POST',path,json.dumps(body).encode(),{'Content-Type':'application/json',**(remote or {})})
                response=conn.getresponse()
                if response.status!=200:raise ValueError('MODEL_HTTP_'+str(response.status))
                self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers();sent=True
                lines=qwen_stream(response) if remote is None and model=='qwen3:4b' else response
                for line in lines:
                    if line.startswith(b'data: ') and not line.startswith(b'data: [DONE]'):
                        usage=json.loads(line[6:]).get('usage')
                        if usage:receipt(mid,usage['prompt_tokens'],usage['completion_tokens'])
                    self.wfile.write(line)
            except Exception as exc:
                self.server.fault=str(exc) if isinstance(exc,ValueError) and str(exc).replace('_','').isalnum() else 'PROVIDER_ERROR'
                if not sent:self.send_error(503)
            finally:conn.close()
    with HTTPServer(('127.0.0.1',0),Proxy) as server:
        server.fault=None
        server.url='http://127.0.0.1:'+str(server.server_port)+'/v1'
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        try:yield server
        finally:server.shutdown();t.join()
