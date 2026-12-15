"""Private Chrome → DE-Server release UI. No public listener, personal login or external model."""
import argparse
from http.client import HTTPConnection
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path
from websocket import create_connection

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path[:0]=[str(HERE),str(HERE.parent/'server-release'),str(ROOT/'de-server/release')]
import run as fixture
from admin_web import admin_api
from catalog import candidate
from control import Control
from ledger import Ledger, Principal

@contextmanager
def chrome(directory):
    exe=Path(os.environ.get('DE_TEST_CHROME',r'C:\Program Files\Google\Chrome\Application\chrome.exe'))
    profile=directory/'browser'; profile.mkdir()
    cmd=[str(exe),'--headless=new','--disable-gpu','--disable-background-networking','--disable-component-update','--disable-extensions','--disable-sync','--no-first-run','--no-default-browser-check','--remote-debugging-address=127.0.0.1','--remote-debugging-port=0','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--user-data-dir='+str(profile),'about:blank']
    proc=subprocess.Popen(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); ws=None
    try:
        portfile=profile/'DevToolsActivePort'; deadline=time.monotonic()+20
        while not portfile.exists() and proc.poll() is None and time.monotonic()<deadline:time.sleep(.05)
        port,endpoint=portfile.read_text().splitlines()[:2]; ws=create_connection('ws://127.0.0.1:'+port+endpoint,timeout=15,suppress_origin=True,http_no_proxy=['127.0.0.1']);seq=0
        def rpc(name,args=None,session=None):
            nonlocal seq
            seq+=1; pkt={'id':seq,'method':name,'params':args or {}}
            if session:pkt['sessionId']=session
            ws.send(json.dumps(pkt))
            while True:
                r=json.loads(ws.recv())
                if r.get('id')==seq:
                    if 'error' in r:raise RuntimeError(name+': '+str(r['error'].get('code')))
                    return r['result']
        yield rpc
    finally:
        if ws:
            try:ws.send(json.dumps({'id':999999,'method':'Browser.close'}))
            finally:ws.close()
        try:proc.wait(timeout=10)
        except subprocess.TimeoutExpired:proc.terminate();proc.wait(timeout=10)

class Browser:
    def __init__(self,rpc,url,token):
        self.rpc=rpc; self.url=url; ctx=rpc('Target.createBrowserContext')['browserContextId']; tid=rpc('Target.createTarget',{'browserContextId':ctx,'url':'about:blank'})['targetId'];self.s=rpc('Target.attachToTarget',{'targetId':tid,'flatten':True})['sessionId']
        self.call('Network.enable'); self.call('Network.setExtraHTTPHeaders',{'headers':{'Authorization':'Bearer '+token}}); self.call('Page.enable'); self.go()
    def call(self,name,arg=None):return self.rpc(name,arg,self.s)
    def go(self):self.call('Page.navigate',{'url':self.url})
    def val(self,expr):return self.call('Runtime.evaluate',{'expression':expr,'returnByValue':True})['result'].get('value')
    def wait(self,expr):
        end=time.monotonic()+120
        while time.monotonic()<end:
            if self.val(expr):return
            time.sleep(.12)
        raise AssertionError('browser condition: '+expr+'; safe code: '+str(self.val("document.querySelector('code')?.textContent")))
    def text(self,text):self.wait('document.body?.innerText.includes('+json.dumps(text)+')')
    def click(self,selector):
        xy=self.val('(()=>{const e=document.querySelector('+json.dumps(selector)+');if(!e)return null;e.scrollIntoView({block:"center"});const r=e.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]})()');assert xy
        for typ in ('mousePressed','mouseReleased'):self.call('Input.dispatchMouseEvent',dict(type=typ,x=xy[0],y=xy[1],button='left',clickCount=1))

class NoTransport:
    """Read-only historical enrollment identifier. No target methods and no dispatch in review-only mode."""
    def identity(self):return json.loads((fixture.E/'verify13-server-release-d5260fe4235df04d/review.json').read_bytes())['release']['binding']

def run(seat, directory, full):
    enrollment=dict(target=fixture.T,binding=seat.identity(),**fixture.PINS); source=lambda:candidate(fixture.F,enrollment)
    body=source(); ledger=Ledger(directory/'ledger.sqlite');ledger.enroll(body['target'],seat.identity()); digest=ledger.stage(body)
    pristine={'release':None,'cli_version':None,'apply_count':0}
    if full:
        assert seat.candidate()==body and seat.readback()==pristine, 'pristine seat / signed catalog mismatch'
    principals={'p':Principal('A','browser-publisher-A','publisher'),'d':Principal('A','browser-deployer-A','deployer'),'v':Principal('A','browser-viewer-A','viewer'),'b':Principal('B','browser-publisher-B','publisher')}; tokens={k:secrets.token_urlsafe(32) for k in principals}; resolve={tokens[k]:v for k,v in principals.items()}.get
    def sql(query):
        with closing(sqlite3.connect(ledger.path.as_uri()+'?mode=ro',uri=True)) as db:return db.execute(query).fetchall()
    with admin_api(Control(ledger,source,seat),resolve,fixture.F.configuration_db) as http:
        t=threading.Thread(target=http.serve_forever);t.start()
        try:
            page=f'http://127.0.0.1:{http.server_port}/admin/employees/A-sales/release'
            with chrome(directory) as rpc:
                p,d,v,b=[Browser(rpc,page,tokens[k]) for k in ('p','d','v','b')]; p.text('A-manager → A-backup');p.text('只读销售样表 → 只允许返回汇总'); v.text('只读成员');b.text('未找到可访问的发布');assert 'A-backup' not in b.val('document.body.innerText'); d.text('尚未批准'); assert d.val('document.querySelectorAll("form").length')==v.val('document.querySelectorAll("form").length')==0
                p.call('Emulation.setDeviceMetricsOverride',dict(width=375,height=812,deviceScaleFactor=1,mobile=True));assert p.val('document.documentElement.scrollWidth <= innerWidth');p.click('summary');p.text(digest);p.click('form button');p.wait("Array.from(document.querySelectorAll('dt')).some(dt=>dt.textContent==='发布批准人' && dt.nextElementSibling.textContent==='browser-publisher-A')");assert sql('select approver,phase from heads')==[('browser-publisher-A',None)]
                d.go();d.text('部署到登记主机'); print('Chrome: 2 configuration changes reviewed; cross-tenant hidden; publisher click -> independent SQL approval; deployer now enabled.',flush=True)
                if full:
                    assert seat.readback()==pristine, 'approval unexpectedly changed the target'
                    d.click('form button'); d.text('已核实安装'); d.text('未经在线核实'); readback=seat.readback();assert (readback['release'],readback['cli_version'],readback['apply_count'])==(digest,body['cli_version'],1)
                    previous=d.val('performance.timeOrigin');d.click('form button');d.wait('performance.timeOrigin !== '+json.dumps(previous));d.text('已核实安装');v.go();v.text('已核实安装');assert sql('select event,actor from journal order by id')==[('staged','catalog'),('approved','browser-publisher-A'),('dispatch_reserved','browser-deployer-A'),('installed_verified','browser-deployer-A')]; assert seat.readback()['apply_count']==1
                    with closing(HTTPConnection('127.0.0.1',http.server_port,timeout=15)) as api:
                        api.request('GET','/v1/employees/A-sales/release',headers={'Authorization':'Bearer '+tokens['v']});r=api.getresponse();j=json.loads(r.read());assert r.status==200 and j['digest']==digest and j['last_receipt']['cli_version']==body['cli_version'] and j['last_receipt']['im_online'] is None
                    print('Browser deployment -> target version:',readback['cli_version'],'; apply count: 1; JSON/SQLite readback: installed_verified; IM not verified.',flush=True)
        finally:http.shutdown();t.join()

if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--review-only',action='store_true');mode=a.parse_args();assert __debug__ and sys.platform=='win32'
    if mode.review_only:target=nullcontext(NoTransport())
    else:
        from seat_fixture import disposable_seat
        target=disposable_seat()
    with tempfile.TemporaryDirectory(prefix='run-',dir=HERE) as tmp:
        folder=Path(tmp)
        with target as seat:run(seat,folder,not mode.review_only)
        if not mode.review_only:
            assert seat.cleanup_verified, 'WSL fixture cleanup not verified'
            print('WSL cleanup verified: scope inactive, cgroup absent, guest mount namespace released.')
    assert not folder.exists();print('PASS '+('REVIEW_ONLY' if mode.review_only else 'RELEASE_WEB_TO_LOCAL_TARGET')+'; temporary browser profile and SQL removed.')
