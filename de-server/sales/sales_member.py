"""Temporary Windows loopback-only gate for one synthetic ordinary member.
No upstream credentials are accepted by or returned to Windows. No generic proxy.
"""
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
import hashlib, socket, sys, threading, secrets, time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'demo'))
import importlib.util
spec=importlib.util.spec_from_file_location('sales_private_web',ROOT/'demo/live_web.py')
web=importlib.util.module_from_spec(spec);spec.loader.exec_module(web)

class MemberRequest(web._Request):
    def _has_cookie(self):
        pairs=[x.strip().partition('=') for x in (self._one('Cookie') or '').split(';')]
        values=[v for k,sep,v in pairs if sep and k==self.server.session_key]
        return len(values)==1 and values[0].isascii() and secrets.compare_digest(values[0],self.server.cookie)
    def send_header(self,k,v):
        if k.lower()=='set-cookie':v=v.replace(web.COOKIE+'=',self.server.session_key+'=',1)
        super().send_header(k,v)
    def _trusted(self):
        # Only a top-level initial document can arrive via a different port.
        if self.path=='/' and self.command=='GET' and self._one('Sec-Fetch-Mode')=='navigate' and self._one('Sec-Fetch-Dest')=='document' and self._one('Sec-Fetch-Site')=='same-site':
            return (self.client_address[0]=='127.0.0.1' and self._one('Host')==self.server.hostport and
                    not self.headers.get_all('Origin') and not self.server.stopping.is_set())
        return super()._trusted()

    def do_GET(self):
        if self.path.startswith('/enter/'):
            s=self.server
            if not (self.client_address[0]=='127.0.0.1' and self._one('Host')==s.hostport and self._one('Sec-Fetch-Mode')=='navigate' and self._one('Sec-Fetch-Dest')=='document' and self._one('Sec-Fetch-Site') in ('same-site','same-origin') and not self.headers.get_all('Origin')):return self._deny()
            with s.bootstrap_lock:
                if not s.ticket or time.monotonic()>s.ticket[1] or not secrets.compare_digest(self.path,'/enter/'+s.ticket[0]):return self._deny()
                s.ticket=None
            return self._reply(200,web.BOOT,'text/html; charset=utf-8',bootstrap=True)
        if self.path=='/start' or not self._has_cookie() or not self._trusted():return self._deny()
        return super().do_GET()
    def do_POST(self):
        if not self._has_cookie():return self._deny()
        return super().do_POST()

class MemberPeer:
    def __init__(self,peer,role): self.peer=peer;self.role=role
    def call(self,msg):return self.peer.request(dict(msg,member=self.role),timeout=12)

@contextmanager
def entry(peer,proof,role):
    assert role in ('A-backup','A-peer')
    assets=web._assets(); port=None
    with web._Server(0, MemberPeer(peer,role), assets) as srv:
        srv.session_key='sales_'+secrets.token_hex(8);srv.RequestHandlerClass=MemberRequest;srv.ticket=None;srv.bootstrap_lock=threading.Lock()
        assert srv.server_address[0]=='127.0.0.1' and srv.server_port>0
        port=srv.server_port;proof.update(host='127.0.0.1',port=port,index_sha256=hashlib.sha256(assets['index.html']).hexdigest(),bundle_files=len(assets))
        th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
        try:
            # No uncredentialed bootstrap is available, even with native browser headers.
            for route in ('/','/start','/api/auth/me'):
                con=HTTPConnection('127.0.0.1',port,timeout=4)
                try:
                    con.request('GET',route,headers={'Sec-Fetch-Mode':'navigate','Sec-Fetch-Dest':'document','Sec-Fetch-Site':'none'});res=con.getresponse();assert res.status==403 and not res.getheader('Set-Cookie');res.read()
                finally:con.close()
            proof['anonymous_denied']=True
            yield srv
        finally:
            srv.stopping.set();srv.shutdown();th.join(5);assert not th.is_alive()
            srv.server_close()
            with socket.socket() as sock:
                sock.settimeout(1);proof['closed']=sock.connect_ex(('127.0.0.1',port))!=0
                assert proof['closed']