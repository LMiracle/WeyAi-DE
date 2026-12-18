"""Isolated failure boundary. Reject first chat before contacting Ollama."""
import http.client,json,threading,time
from contextlib import closing
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

def fault_once(barrier=None):
    seen=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,format,*args):pass
        def do_POST(self):
            payload=self.rfile.read(int(self.headers['Content-Length']))
            if self.path=='/v1/chat/completions':
                seen.append(len(payload))
                if not barrier and len(seen)==1:return self.send_error(503)
            elif self.path!='/v1/embeddings':return self.send_error(404)
            with closing(http.client.HTTPConnection('127.0.0.1',18673,timeout=120)) as c:
                c.request('POST',self.path,payload,{'Content-Type':'application/json'})
                res=c.getresponse()
                if barrier and self.path=='/v1/chat/completions' and barrier[0].is_set():
                    barrier[0].clear();packet=res.read()
                    if res.status!=200 or b'[DONE]' not in packet:return self.send_error(502)
                    barrier[1].set()
                    if not barrier[2].wait(45):return self.send_error(504)
                    self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
                    self.wfile.write(packet);return
                self.send_response(res.status)
                self.send_header('Content-Type',res.getheader('Content-Type','application/json'));self.end_headers()
                for line in res:self.wfile.write(line)
    srv=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    return srv,seen

def fail_first(t,p,box,endpoint,headers,employee,seen,log):
    box.fill('请回复一条简短问候。')
    with p.expect_response(lambda r:r.url==endpoint and r.request.method=='POST') as ev:box.press('Enter')
    mid=ev.value.json()['id']
    p.get_by_text('本次处理未完成：MODEL_HTTP_503',exact=False).first.wait_for(timeout=50000)
    rows=p.request.get(endpoint,headers=headers).json()
    assert len(seen)==1 and len(rows)==2
    assert rows[1]['authorId']==employee and rows[1]['quotedMessageId']==mid
    assert 'MODEL_HTTP_503' in rows[1]['body']
    log('proof failed first turn',mid,rows[1]['id'])
    return {x['id'] for x in rows}
