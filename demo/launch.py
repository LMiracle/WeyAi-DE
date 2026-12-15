"""Workspace-only, offline by default: interactive Windows console ↔ private WSL seat."""
import argparse
from contextlib import closing, contextmanager
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess as sp
import sys
import threading
import webbrowser

HERE=Path(__file__).resolve().parent; ROOT=HERE.parent
sys.path.insert(0,str(ROOT/'qa/validation/release-web'))
from seat_fixture import WSL_ENV, _check_cleanup
PORT=18461

def encoded(obj):return json.dumps(obj,ensure_ascii=False,separators=(',',':')).encode('utf8')

class Seat:
    def __init__(self):
        self.unit='weyai-sales-demo-'+secrets.token_hex(8)+'.scope';self.ns='';self.proc=None
        self.lock=threading.Lock();self.out=queue.Queue();self.broken=False;self.cleaned=False
        self.wsl=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04','-u','root','--cd',str(ROOT),'--exec',*WSL_ENV]
    def read(self,timeout):
        try:r=self.out.get(timeout=timeout)
        except queue.Empty:
            self.broken=True;raise RuntimeError('SEAT_TIMEOUT_DO_NOT_RETRY') from None
        if r is None or r.get('event')=='failed':
            self.broken=True;raise RuntimeError(r['error'] if r else f'SEAT_EXIT_{self.proc.poll()}')
        return r
    def boot(self, *, native_live=False):
        cmd=self.wsl+['/usr/bin/systemd-run','--quiet','--scope','--unit='+self.unit,'--property=MemorySwapMax=0','--property=RuntimeMaxSec=2h','--property=TimeoutStopSec=6s','--','/usr/bin/unshare','--mount','--uts','--pid','--fork','--kill-child','--ipc','--net','--mount-proc','--','/usr/bin/python3','-IB','demo/bootstrap.py']
        if native_live:cmd.append('--native-live')
        self.proc=sp.Popen(cmd,cwd=ROOT,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,creationflags=sp.CREATE_NEW_PROCESS_GROUP)
        def pump():
            try:
                for raw in self.proc.stdout:
                    if raw.startswith(b'@demo ') and len(raw)<(4<<20):self.out.put(json.loads(raw[6:]))
            finally:self.out.put(None)
        threading.Thread(target=pump,daemon=True).start()
        n=self.read(60);assert n.get('event')=='namespace' and re.fullmatch(r'mnt:\[\d+\]',n['namespace']);self.ns=n['namespace']
        ready=self.read(140);assert ready['event']=='ready' and ready['data']['phase']=='draft'
    def call(self,obj):
        with self.lock:
            if self.broken or self.proc.poll() is not None:raise RuntimeError('SEAT_STOPPED')
            self.proc.stdin.write(encoded(obj)+b'\n');self.proc.stdin.flush();return self.read(180 if obj.get('op')=='deploy' else 25)
    def close(self):
        if self.proc is None:return
        try:
            try:self.proc.stdin.close()
            except (BrokenPipeError,OSError):pass
            try:self.proc.wait(15)
            except sp.TimeoutExpired:pass
            _check_cleanup(self.wsl,self.unit,self.ns);self.cleaned=True
        finally:
            if self.proc.poll() is None:
                try:self.proc.wait(8)
                except sp.TimeoutExpired:self.proc.kill();self.proc.wait(8)
            self.proc.stdout.close()

class Http(ThreadingHTTPServer):
    daemon_threads=True;allow_reuse_address=False

class Page(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,status,body,ctype='application/json; charset=utf-8'):
        data=body if isinstance(body,bytes) else encoded(body)
        self.send_response(status);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'");self.end_headers()
        try:self.wfile.write(data)
        except (ConnectionError,OSError):pass
    def denied(self,status,why):self.reply(status,{'ok':False,'error':why})
    def trusted(self):return self.headers.get('Host')==self.server.hostport
    def do_GET(self):
        if not self.trusted():return self.denied(403,'HOST_DENIED')
        path=self.path.partition('?')[0]
        if path in ('/','/im','/admin'):
            return self.reply(200,(HERE/'console.html').read_bytes(),'text/html; charset=utf-8')
        if path=='/health':return self.reply(200,{'service':'weyai-sales-demo','ready':not self.server.seat.broken and self.server.seat.proc.poll() is None})
        return self.denied(404,'NOT_FOUND')
    def do_POST(self):
        origin='http://'+self.server.hostport
        if not self.trusted() or self.headers.get('Origin')!=origin or self.headers.get('Sec-Fetch-Site','same-origin')!='same-origin':return self.denied(403,'ORIGIN_DENIED')
        if self.headers.get_content_type()!='application/json':return self.denied(415,'JSON_REQUIRED')
        try:
            n=int(self.headers.get('Content-Length','0'));assert 0<n<=8192;obj=json.loads(self.rfile.read(n));assert isinstance(obj,dict)
        except (AssertionError,ValueError,UnicodeError):return self.denied(400,'BAD_REQUEST')
        if self.path=='/shutdown' and obj=={'op':'stop'}:
            self.reply(200,{'ok':True,'data':{'stopping':True}});self.server.stopping.set();return
        if self.path!='/api' or obj.get('op') not in ('state','save','approve','deploy','history','send'):return self.denied(404,'NOT_FOUND')
        try:r=self.server.seat.call(obj)
        except (RuntimeError,OSError) as exc:return self.denied(503,str(exc) if isinstance(exc,RuntimeError) else 'SEAT_PIPE_CLOSED')
        self.reply(200 if r.get('ok') else 409,r)

@contextmanager
def environment():
    if os.name!='nt' or not __debug__:raise RuntimeError('Use Windows Python 3.11+ without -O')
    seat=Seat()
    try:seat.boot();yield seat
    finally:
        seat.close()
        if seat.cleaned:print('CLEANUP VERIFIED',seat.unit,flush=True)

def stop(port):
    host=f'127.0.0.1:{port}'
    with closing(http.client.HTTPConnection('127.0.0.1',port,timeout=5)) as c:
        c.request('GET','/health');r=c.getresponse();assert r.status==200 and json.loads(r.read())['service']=='weyai-sales-demo'
        c.request('POST','/shutdown',b'{"op":"stop"}',{'Origin':'http://'+host,'Content-Type':'application/json'});r=c.getresponse();assert r.status==200 and json.loads(r.read())['ok']
    print('Stop requested; the launcher reports verified scope cleanup.')

def main():
    ap=argparse.ArgumentParser();ap.add_argument('action',nargs='?',choices=['start','stop','check'],default='start');ap.add_argument('--port',type=int,default=PORT);ap.add_argument('--open',action='store_true');args=ap.parse_args()
    if args.action=='stop':return stop(args.port)
    if args.action=='check':
        with environment() as seat:
            assert seat.call({'op':'state'})['data']['online'] is False
            for actor in ('A-backup','A-peer','A-requester'):
                r=seat.call({'op':'history','actor':actor});assert r['ok'] and r['data']['rows']==[]
            print('PASS clean seat, Cumora member API, three empty private chats (no deployment/model).')
        return
    with Http(('127.0.0.1',args.port),Page) as http:
        http.hostport='127.0.0.1:'+str(http.server_port);url='http://'+http.hostport+'/'
        with environment() as seat:
            http.seat=seat;http.timeout=.5;http.stopping=threading.Event()
            print('READY',url,'IM',url+'im','(local scripted model, no external quota)',flush=True)
            if args.open:webbrowser.open(url)
            try:
                while not http.stopping.is_set() and seat.proc.poll() is None:http.handle_request()
            except KeyboardInterrupt:pass

if __name__=='__main__':main()
