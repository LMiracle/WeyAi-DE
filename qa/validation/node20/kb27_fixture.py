"""Disposable container only: test HTTPS peer; no internet or user keys."""
import json,runpy,ssl,sys,threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
sys.path.insert(0,'/app/de-client/enterprise16')
import importlib,os
knowledge26=importlib.import_module('knowledge26')

class Handler(BaseHTTPRequestHandler):
    def log_message(self,format,*a):pass
    def do_GET(self):self.query(None)
    def do_POST(self):self.query(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
    def query(self,data):
        if not self.headers.get('Authorization','').startswith('Bearer '):return self.send_error(401)
        if self.path=='/agent/v1/me':
            result=dict(org=dict(org_id='OrgQA',status='active',engine_status='ready'),user=dict(user_id='AccountQA'))
        elif self.path=='/agent/v1/search' and data==dict(query='如何复位？',library_ids=['manual'],top_k=3):
            result=dict(libraries_searched=1,results=[dict(library_id='manual',document_id='doc1',document_name='操作手册',matched_on='content',content='复位请按蓝色按钮',score=.96)])
            with open('/data/qa-searches','a') as f:f.write('1')
        else:return self.send_error(403)
        self.send_response(200);self.end_headers();self.wfile.write(json.dumps(result).encode())

server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain('/qa.crt','/qa.key');server.socket=ctx.wrap_socket(server.socket,server_side=True)
threading.Thread(target=server.serve_forever,daemon=True).start()
lookup=knowledge26.lookup
knowledge26.lookup=lambda *args:lookup(*args,origin='https://127.0.0.1:'+str(server.server_port),context=ssl.create_default_context(cafile='/qa.crt'))
if os.getenv('QA_DROP_POLICY')=='1':
    import worker16
    real=worker16.Worker.command
    def simulate(self,op,body):
        reply=real(self,op,body)
        if op=='kbPolicy':
            try:open('/data/qa-confirm-'+str(body['revision']),'x').close()
            except FileExistsError:pass
            else:raise ConnectionError('test failure after durable save')
        return reply
    worker16.Worker.command=simulate
    worker=worker16.Worker('/data',os.environ)
    try:
        with worker16.server(worker) as httpd:
            threading.Thread(target=worker.pump,daemon=True).start()
            threading.Thread(target=worker.watch_expiry,daemon=True).start()
            httpd.serve_forever(poll_interval=.2)
    finally:worker.close()
else:runpy.run_path('/app/de-client/enterprise16/worker16.py',run_name='__main__')
