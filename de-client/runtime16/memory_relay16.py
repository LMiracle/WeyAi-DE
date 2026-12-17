"""One employee, one pinned upstream; no redirects or key in the plugin."""
import json,secrets,threading
from contextlib import contextmanager,closing
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler,HTTPServer
from urllib.parse import urlsplit

@contextmanager
def memory_relay(model,reserve,receipt):
    url=urlsplit(model.target[1]);token=secrets.token_urlsafe(32)
    if not getattr(model,'wey_token',False) or url.scheme!='https' or url.path.rstrip('/')!='/v1' or not url.hostname or url.username or url.query or url.fragment:
        raise ValueError('MEMORY_ENDPOINT')
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,format,*args):pass
        def do_POST(self):
            try:
                if not secrets.compare_digest(self.headers.get('Authorization',''),'Bearer '+token):raise ValueError()
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=4194304:raise ValueError()
                data=json.loads(self.rfile.read(size))
                if self.path=='/embeddings' and data['model']=='kinfra-text-embedding-4b':
                    packet=dict(model=data['model'],input=data['input'],encoding_format='float')
                elif self.path=='/chat/completions' and data['model']==model.name:
                    packet=dict(model=model.name,messages=data['messages'],stream=False,store=False)
                    for k in ('max_tokens','temperature'):
                        if k in data:packet[k]=data[k]
                else:raise ValueError()
                with closing(HTTPSConnection(url.hostname,url.port,timeout=25)) as conn:
                    mid=reserve()
                    conn.request('POST','/v1'+self.path,json.dumps(packet).encode(),{'Content-Type':'application/json','Authorization':model.headers['Authorization']})
                    res=conn.getresponse()
                    if res.status!=200:raise ValueError()
                    raw=res.read(67108865)
                    if len(raw)>67108864:raise ValueError()
                    usage=json.loads(raw).get('usage') or {}
                    receipt(mid,usage.get('prompt_tokens'),0 if self.path=='/embeddings' else usage.get('completion_tokens'))
                self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(raw)
            except Exception:self.send_error(503)
    with HTTPServer(('127.0.0.1',0),Handler) as server:
        thread=threading.Thread(target=lambda:server.serve_forever(.05),daemon=True);thread.start()
        try:yield dict(endpoint='http://127.0.0.1:'+str(server.server_port),authorizedModel=model.name,nonce=token)
        finally:server.shutdown();thread.join()
