"""Local employee management; a dismissal only targets one immutable deployed identity."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json,re,threading
from html import escape
from onboard_control import Control,Error,need

CLEAN=('agent_stopped','workspace_removed','install_removed','device_revoked','history_preserved')

def proof_matches(bound,receipt):
    return (type(receipt) is dict and receipt.get('org')=='A' and receipt.get('employee')==bound.get('employee')=='A-sales' and
            all(receipt.get(k)==bound[k] for k in ('device','profile')) and all(receipt.get(k) is True for k in CLEAN))

class CareerControl(Control):
    def __init__(self,folder,mode,available,start,signal):
        super().__init__(folder,mode,available,start);self.signal=signal
        self.change(history_url=None,departure=None,chat_policy='free')
    def retire(self,req):
        with self.lock:
            need(type(req) is dict and set(req)=={'revision','profile','device','confirm'} and req.get('confirm') is True,'CONFIRM_REQUIRED');self.revision(req['revision'])
            bound=self.data.get('proof') or {};need(bound and req['profile']==bound.get('profile') and req['device']==bound.get('device'),'DEPLOYMENT_CHANGED')
            phase=self.data['phase']
            if phase in ('offboarding','departed'):return self.state()
            need(phase=='online','NOT_ONLINE');s=self.change(phase='offboarding',stage='正在撤销设备、停止员工并清理工作区',chat_url=None,history_url=None)
            self.signal();return s

class MemberGate:
    def __init__(self,inner,can_write):self.inner,self.can_write=inner,can_write
    def call(self,req):
        if req.get('action')=='rest' and req.get('method')=='POST' and not self.can_write():
            return {'ok':True,'data':{'status':410,'body':{'error':'EMPLOYEE_DEPARTED'}}}
        return self.inner.call(req)

@contextmanager
def admin(d):
    addr='127.0.0.1:'+str(d.port);origin='http://'+addr
    class H(BaseHTTPRequestHandler):
        timeout=8
        def log_message(self,*_):pass
        def one(self,k):
            v=self.headers.get_all(k,[]);return v[0] if len(v)==1 else None
        def emit(self,status,data,location=None):
            html=isinstance(data,bytes);raw=data if html else json.dumps(data,ensure_ascii=False).encode()
            self.send_response(status);self.send_header('Content-Type',('text/html' if html else 'application/json')+'; charset=utf-8');self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store');self.send_header('Referrer-Policy','no-referrer');self.send_header('X-Frame-Options','DENY');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            if location:self.send_header('Location',location)
            self.end_headers()
            try:self.wfile.write(raw)
            except OSError:pass
        def local(self):return self.one('Host')==addr and self.client_address[0]=='127.0.0.1'
        def do_GET(self):
            if not self.local():return self.emit(403,{'error':'LOCAL_ONLY'})
            if self.path in ('/','/admin'):return self.emit(200,d.page)
            if self.path=='/api/state':return self.emit(200,d.control.state())
            if self.path in ('/im/start','/im/history'):
                if self.one('Sec-Fetch-Mode')!='navigate' or self.one('Sec-Fetch-Dest')!='document' or self.one('Sec-Fetch-Site') not in ('none','same-origin'):return self.emit(403,{'error':'NAVIGATION_REQUIRED'})
                target='online' if self.path=='/im/start' else 'departed'
                if d.control.state()['phase']!=target:return self.emit(409,{'error':'EMPLOYEE_STATE_CHANGED'})
                if target=='departed':
                    # Cumora hides a departed DM in its roster. Read by the exact
                    # bound room using the same ordinary member, not an admin query.
                    answer=d.web.call(dict(op='native_web',action='rest',method='GET',target=d.dm_path,body=None)).get('data',{})
                    rows=answer.get('body');name=d.control.state()['config']['name']
                    if answer.get('status')!=200 or not isinstance(rows,list):return self.emit(503,{'error':'HISTORY_UNAVAILABLE'})
                    entries=[]
                    for row in rows:
                        if row.get('authorId') not in ('A-sales','A-backup'):continue
                        label=escape(name) if row['authorId']=='A-sales' else '负责人 · A-backup'
                        quote=row.get('quoted') or {};ref='<blockquote>'+escape(quote['body'])+'</blockquote>' if isinstance(quote.get('body'),str) else ''
                        entries.append('<article data-mid="'+escape(row['id'],quote=True)+'"><strong>'+label+'</strong>'+ref+'<p>'+escape(row['body'])+'</p></article>')
                    page='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>离职员工聊天历史</title><style>body{font:16px/1.6 system-ui;max-width:50rem;margin:2rem auto;padding:0 1rem;color:#19352d}article{padding:1rem;border-top:1px solid #b9cac4}p,blockquote{white-space:pre-wrap;overflow-wrap:anywhere}blockquote{margin:.6rem 0;padding:.35rem .7rem;border-left:3px solid #66877e;color:#425c52}</style><a href="/">返回员工管理</a><h1>'+escape(name)+' · 聊天历史</h1><p>只读 · 当前成员 A-backup · 已离职</p>'+(''.join(entries) or '<p>暂无消息</p>')+'</html>'
                    return self.emit(200,page.encode('utf-8'))
                try:key=d.hop.issue()
                except Error:return self.emit(429,{'error':'NAVIGATION_LIMIT'})
                return self.emit(302,b'',f'http://127.0.0.1:{d.port+1}/entry/'+key)
            return self.emit(404,{'error':'NOT_FOUND'})
        def do_POST(self):
            if not self.local() or self.one('Origin')!=origin or self.one('Sec-Fetch-Site')!='same-origin':return self.emit(403,{'error':'ORIGIN_DENIED'})
            route=self.path
            if route not in ('/api/save','/api/onboard','/api/offboard'):return self.emit(404,{'error':'NOT_FOUND'})
            if self.headers.get_content_type()!='application/json' or self.headers.get_all('Transfer-Encoding') or not re.fullmatch(r'[1-9][0-9]{0,3}',self.one('Content-Length') or ''):return self.emit(400,{'error':'BAD_REQUEST'})
            try:
                obj=json.loads(self.rfile.read(int(self.one('Content-Length'))))
                if route=='/api/offboard':s=d.control.retire(obj)
                elif route=='/api/save':
                    need(type(obj) is dict and set(obj)=={'revision','config'},'BAD_REQUEST');s=d.control.save(obj['revision'],obj['config'])
                else:
                    need(type(obj) is dict and set(obj)=={'revision'},'BAD_REQUEST');s=d.control.onboard(obj['revision'])
                return self.emit(200 if route=='/api/save' else 202,s)
            except Error as e:return self.emit(409 if str(e) in ('REVISION_CHANGED','DEPLOYMENT_CHANGED','CONFIG_LOCKED','NOT_ONLINE','SAVE_REQUIRED') else 422,{'error':str(e)})
            except (ValueError,TypeError,KeyError,RecursionError):return self.emit(400,{'error':'BAD_REQUEST'})
    with ThreadingHTTPServer(('127.0.0.1',d.port),H) as srv:
        t=threading.Thread(target=srv.serve_forever,kwargs={'poll_interval':.1},daemon=True);t.start()
        try:yield origin+'/'
        finally:srv.shutdown();t.join()
