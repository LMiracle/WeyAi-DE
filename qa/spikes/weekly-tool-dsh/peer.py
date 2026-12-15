"""Independent loopback-only scripted model. Reads only the wire; never calls a tool or opens data."""
import json,secrets,http.client,threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from contextlib import contextmanager

def chunks(delta,finish):
    def c(d,r):return b'data: '+json.dumps({'choices':[{'index':0,'delta':d,'finish_reason':r}]},ensure_ascii=False).encode()+b'\n\n'
    return c({'role':'assistant',**delta},None)+c({},finish)+b'data: [DONE]\n\n'

class LocalModel(BaseHTTPRequestHandler):
    def log_message(self,*_):pass
    def do_POST(self):
        if self.path!='/v1/chat/completions':self.send_error(404);return
        wire=json.loads(self.rfile.read(int(self.headers['Content-Length'])));m=wire['messages'];last=m[-1]
        if last['role']=='tool':data=chunks({'content':last['content']},'stop')
        else:
            text=last['content'];tool=wire['tools'][0]['function']['name'];dataset='other-sales' if 'other-sales' in text else 'weekly-sales';view='region' if '区域' in text else 'total'
            call={'index':0,'id':'call_'+secrets.token_hex(10),'type':'function','function':{'name':tool,'arguments':json.dumps({'dataset':dataset,'view':view})}}
            data=chunks({'tool_calls':[call]},'tool_calls')
        self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)

@contextmanager
def peer():
    server=ThreadingHTTPServer(('127.0.0.1',0),LocalModel);t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
    def send(body):
        conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)
        try:
            conn.request('POST','/v1/chat/completions',body=json.dumps(body).encode(),headers={'Content-Type':'application/json'});res=conn.getresponse();return res.status,res.getheader('Content-Type'),res.read()
        finally:conn.close()
    try:yield send
    finally:server.shutdown();server.server_close();t.join(3)
