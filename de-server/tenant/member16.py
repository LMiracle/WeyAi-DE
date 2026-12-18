"""Public member surface, independent of DE-Server. No admin/runtime forwarding."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from http.client import HTTPConnection
from contextlib import closing

import json,os
from urllib.parse import urlsplit
from im_sso17 import Broker,ORIGIN
broker=Broker()

class Member(BaseHTTPRequestHandler):
    timeout=12
    def log_message(self,*args):pass
    def result(self,status,obj):
        data=json.dumps(obj).encode();self.send_response(status)
        self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','no-referrer');self.send_header('Content-Length',str(len(data)))
        self.end_headers();self.wfile.write(data)
    def do_GET(self):
        if self.path=='/?desktop=1':self.path='/'
        if self.path.startswith('/sso/'):
            path,_,query=self.path.partition('?')
            try:ok=broker.callback(path,query)
            except ValueError:ok=False
            self.send_response(200 if ok else 400);self.send_header('Content-Type','text/html;charset=utf-8')
            self.send_header('Cache-Control','no-store');self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',"default-src 'none';frame-ancestors 'none'");self.end_headers()
            self.wfile.write(('<title>WeyAi IM</title><h2>'+('授权成功，请返回数字员工 IM。' if ok else '授权未完成，请返回数字员工 IM 查看原因。')+'</h2>').encode());return
        if self.path not in ('/','/health'):return self.send_error(404)
        self.forward(None,{})
    def do_POST(self):
        if self.path not in ('/sso/start','/sso/complete','/sso/poll','/sso/logout','/member/me','/member/history','/member/send','/member/download'):
            return self.send_error(404)
        if self.headers.get_content_type()!='application/json' or 'Transfer-Encoding' in self.headers:return self.send_error(400)
        size=self.headers.get('Content-Length','')
        if not size.isdecimal() or len(size)>8 or int(size)>8000000:return self.send_error(413)
        raw=self.rfile.read(int(size));auth=self.headers.get('Authorization','')
        try:
            if self.path.startswith('/sso/'):
                if not os.getenv('DE_IM_SIGNING_KEY'):return self.result(503,dict(error='SSO_DISABLED'))
                if not self.sso_origin_allowed():return self.result(403,dict(error='ORIGIN'))
                if self.path=='/sso/logout':
                    broker.authorize(auth,'logout');return self.result(200,dict(ok=True))
                data=json.loads(raw)
                if self.path=='/sso/complete':
                    if not isinstance(data,dict) or set(data)!={'nonce','query'} or not isinstance(data['query'],str) or len(data['query'])>4096 or not isinstance(data['nonce'],str):
                        return self.result(400,dict(error='INVALID_REQUEST'))
                    if not broker.callback('/sso/desktop',data['query'],nonce=data['nonce']):
                        return self.result(400,dict(error='DENIED'))
                    return self.result(200,dict(ok=True))
                if self.path=='/sso/start':
                    if os.getenv('DE_IM_CALLBACK_MODE')=='unregistered':
                        return self.result(409,dict(error='当前候选环境未启用授权回调，原试用环境不受影响。'))
                    relay=data.get('delivery')=='loopback'
                    if os.getenv('DE_IM_CALLBACK_MODE')=='remote' and data['client']=='desktop' and not relay:
                        return self.result(409,dict(error='LOOPBACK_REQUIRED'))
                    return self.result(200,broker.start(data['client'],relay=relay))
                return self.result(200,broker.poll(data['nonce']))
            if os.getenv('DE_IM_SIGNING_KEY'):auth=broker.authorize(auth,self.path.split('/')[-1])
        except (ValueError,KeyError,TypeError) as e:
            code=str(e) if str(e) in ('BUSY','EXPIRED','NOT_BOUND','DENIED','EXCHANGE_FAILED','UNAUTHORIZED','IM_UNAVAILABLE') else 'INVALID_REQUEST'
            return self.result(401 if code=='UNAUTHORIZED' else 400,dict(error=code))
        self.forward(raw,{'Authorization':auth,'Content-Type':'application/json'})
    def forward(self,body,headers):
        try:
            with closing(HTTPConnection('im',8080,timeout=25)) as upstream:
                upstream.request(self.command,self.path,body,headers)
                res=upstream.getresponse();raw=res.read(12000001)
                if len(raw)>12000000:return self.send_error(502)
                self.send_response(res.status)
                self.send_header('Content-Type','text/html; charset=utf-8' if self.path=='/' else 'application/json')
                self.send_header('Cache-Control','no-store')
                self.send_header('X-Frame-Options','DENY')
                self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
        except OSError:self.send_error(502)

    def sso_origin_allowed(self):
        return self.headers.get('Origin',ORIGIN)==ORIGIN

def handler(origin):
    if not origin:return Member
    from member_native import native_handler
    return native_handler(Member,broker,origin)

if __name__=='__main__':
    import signal,threading
    with ThreadingHTTPServer(('0.0.0.0',8080),handler(os.getenv('DE_IM_NATIVE_ORIGIN'))) as httpd:
        def stop(signum,frame):
            threading.Thread(target=httpd.shutdown,daemon=True).start()
        signal.signal(signal.SIGTERM,stop)
        httpd.serve_forever(poll_interval=.2)
