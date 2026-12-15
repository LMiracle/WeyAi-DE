"""Offline only. A scripted localhost HTTP/SSE fixture, independent of engine validation."""
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading

FIXTURES=('按退款日统计，并把退款单列吗？','本周销售230元，退款30元，净额200元。','华东：销售150元，退款20元，净额130元；华南：销售80元，退款10元，净额70元。')

@contextmanager
def peer():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_POST(self):
            if self.path!='/v1/chat/completions' or not 0<=self.server.count<3: self.send_error(400);return
            n=self.server.count; self.server.count+=1
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            decoded=json.dumps(body,ensure_ascii=False)
            assert body['stream'] is True and len(body['messages'])==2*(n+1)
            assert all(v not in decoded for v in ('/tmp/home','system-reminder','local-transport-only',FIXTURES[n]))
            answer=FIXTURES[n]; part=len(answer)//2
            def event(delta,finish=None):
                value={'id':'offline-weekly','model':'offline-qa','choices':[{'index':0,'delta':delta,'finish_reason':finish}]}
                return b'data: '+json.dumps(value,ensure_ascii=False).encode()+b'\n\n'
            wire=event({'role':'assistant'})+event({'content':answer[:part]})+event({'content':answer[part:]})+event({},'stop')+b'data: [DONE]\n\n'
            self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(wire)));self.end_headers();self.wfile.write(wire)
    with HTTPServer(('127.0.0.1',0),Handler) as server:
        server.count=0
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        def send(body):
            conn=HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            try:
                conn.request('POST','/v1/chat/completions',json.dumps(body).encode(),{'Content-Type':'application/json'})
                r=conn.getresponse();return r.status,r.getheader('Content-Type'),r.read()
            finally: conn.close()
        try: yield send
        finally: server.shutdown();t.join(2)
