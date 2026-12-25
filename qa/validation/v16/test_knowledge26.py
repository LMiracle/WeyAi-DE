"""Scoped employee search against an isolated HTTPS KB contract fixture."""
import json,ssl,sys,threading,tempfile,subprocess,unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-client/enterprise16'))
from knowledge26 import lookup

class Endpoint(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):self.dispatch(None)
    def do_POST(self):self.dispatch(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
    def dispatch(self,body):
        f=self.server;f.calls.append((self.path,body))
        if self.headers.get('Authorization')!='Bearer '+f.key:return self.send_error(401)
        if self.path=='/agent/v1/me':
            f.checks+=1
            obj=dict(org=dict(org_id=f.org,status='active',engine_status='ready'),user=dict(user_id=f.uid))
        elif self.path=='/agent/v1/digital-employees/e1/search':
            if f.deny:return self.send_error(403)
            obj=dict(library_ids=['kb1'],libraries_searched=1,results=[dict(library_id=f.lib,document_id='doc1',document_name='操作手册',content='复位请按蓝色按钮',score=1,matched_on='content')])
        elif self.path=='/agent/v1/search':
            if f.deny:return self.send_error(403)
            if f.redirect:
                self.send_response(302);self.send_header('Location','/unexpected');self.end_headers();return
            obj=dict(libraries_searched=1,results=[dict(library_id=f.lib,document_id='doc1',document_name='操作手册',content='复位请按蓝色按钮',score=.91,matched_on='content')])
            if f.changed:f.uid='another'
        else:return self.send_error(404)
        self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(json.dumps(obj).encode())

class Tests(unittest.TestCase):
    def setUp(self):
        self.dir=Path(self.enterContext(tempfile.TemporaryDirectory()));self.policy=self.dir/'policy.json'
        cert=self.dir/'ca';key=self.dir/'key'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1','-keyout',key,'-out',cert],check=True,stderr=subprocess.DEVNULL)
        f=self.f=ThreadingHTTPServer(('127.0.0.1',0),Endpoint);f.key='qa-employee-1';f.org='org';f.uid='user';f.lib='kb1';f.deny=f.redirect=f.changed=False;f.calls=[];f.checks=0
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert,key);f.socket=ctx.wrap_socket(f.socket,server_side=True)
        threading.Thread(target=f.serve_forever,daemon=True).start();self.addCleanup(f.server_close);self.addCleanup(f.shutdown)
        self.cfg=dict(tenant='t',employee='e',org='org',user='user',libraries=['kb1'],provider='qa')
        self.write();self.model=SimpleNamespace(wey_token=True,headers={'Authorization':'Bearer '+f.key})
        self.opts=dict(origin='https://127.0.0.1:'+str(f.server_port),context=ssl.create_default_context(cafile=str(cert)))
    def write(self):self.policy.write_text(json.dumps(self.cfg))
    def ask(self):return lookup(self.policy,'t','e',self.model,'如何复位？',**self.opts)
    def test_digital_grant_live(self):
        def ask():return lookup(None,'t','e1',self.model,'如何复位？',**self.opts)
        self.assertIn('蓝色按钮',ask())
        self.assertEqual(self.f.calls,[('/agent/v1/digital-employees/e1/search',{'query':'如何复位？'})])
        self.f.lib='foreign';self.assertNotIn('蓝色按钮',ask())
        self.f.deny=True;self.assertIn('无权',ask());self.assertEqual(len(self.f.calls),3)
    def test_search_and_revoke(self):
        result=self.ask();self.assertIn('操作手册',result);self.assertIn('蓝色按钮',result)
        self.assertEqual(self.f.calls[1],('/agent/v1/search',dict(query='如何复位？',library_ids=['kb1'],top_k=3)))
        self.assertEqual(self.f.checks,2);self.f.deny=True
        self.assertIn('无权',self.ask());self.policy.unlink();self.assertIn('未配置',self.ask())
    def test_scope(self):
        for k in ('tenant','employee'):
            old=self.cfg[k];self.cfg[k]='wrong';self.write();self.assertIn('不匹配',self.ask());self.cfg[k]=old
        self.write();self.model.wey_token=False;self.assertIn('专属',self.ask());self.assertFalse(self.f.calls)
        self.model.wey_token=True;self.f.org='other';self.assertIn('不匹配',self.ask());self.assertEqual(len(self.f.calls),1)
    def test_rotation(self):
        self.f.key='qa-replaced';self.assertIn('失效',self.ask());self.model.headers['Authorization']='Bearer '+self.f.key
        self.assertIn('蓝色按钮',self.ask());self.f.changed=True;self.assertIn('不匹配',self.ask())
    def test_foreign_hit_redirect_tls(self):
        self.f.lib='kb2';self.assertNotIn('蓝色按钮',self.ask());self.f.redirect=True;self.ask()
        self.assertNotIn('/unexpected',[p for p,_ in self.f.calls]);self.opts['context']=ssl.create_default_context();self.assertIn('证书',self.ask())

if __name__=='__main__':unittest.main()
