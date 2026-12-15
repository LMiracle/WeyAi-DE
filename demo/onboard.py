"""Local DE-Server onboarding demo. Windows orchestrator; waits for an operator click."""
import argparse
from contextlib import ExitStack,contextmanager
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time
import webbrowser

HERE=Path(__file__).resolve().parent;ROOT=HERE.parent;sys.path.insert(0,str(HERE))
import live,live_web,live_provider as model
from onboard_control import Control,ScopedProvider,ScopedWeb,Hop,Error,need,put,member_web

HOME=ROOT/'qa/evidence/onboarding-demo-a'
PORTS={'start':18467,'rehearse':18469,'paid-check':18471}
SAFE=re.compile(r'[A-Za-z0-9_:@.\-]{1,100}')
HEX=re.compile('[0-9a-f]{64}')

def reason(exc):
    raw=str(exc);return raw if SAFE.fullmatch(raw) else type(exc).__name__

def candidate():
    files=('onboard.py','onboard_control.py','onboard_seat.py','onboard_guest.py','onboard_bootstrap.py','onboard.html','onboard_browser.mjs','presentation_gateway.py','presentation.py','delivery.py','worker_host.py','seat.py')
    return live.identity()|{f:live.sha((HERE/f).read_bytes()) for f in files}

def wsl_available():
    exe=Path(os.environ['SystemRoot'])/'System32/wsl.exe'
    r=subprocess.run([str(exe),'--list','--quiet'],capture_output=True,timeout=15)
    raw=r.stdout.decode('utf-16-le' if b'\0' in r.stdout else 'utf-8-sig',errors='replace')
    return r.returncode==0 and 'Ubuntu-22.04' in [n.strip('\ufeff\r \t') for n in raw.splitlines()]

class Deployment:
    def __init__(self,folder,mode,port,available):
        self.folder,self.mode,self.port=folder,mode,port;self.hop=Hop();self.quit=threading.Event();self.thread=None
        self.seat=self.provider=self.pump=None
        self.control=Control(folder,'rehearsal' if mode=='rehearse' else 'real',available,self.start)

    def start(self,config):
        need(self.thread is None,'ALREADY_STARTED');self.thread=threading.Thread(target=self.deploy,args=(config,),name='onboarding',daemon=False);self.thread.start()

    def deploy(self,config):
        seat=None;c=self.control
        try:
            from onboard_seat import OnboardSeat
            seat=OnboardSeat()
            with ExitStack() as stack:
                stack.callback(seat.close);seat.boot();self.seat=seat
                c.change(stage='WSL 已连接，正在检查员工配置和安装包')
                review=live.call(seat,op='review',config=config)
                approval={k:review[k] for k in ('base','live','profile')};need(all(isinstance(h,str) and HEX.fullmatch(h) for h in approval.values()),'REVIEW_INVALID')
                live.exclusive(self.folder/'approval.json',dict(config=config,**approval))
                c.change(stage='配置已确认，正在目标 WSL 下发和安装员工')
                s=live.call(seat,op='deploy',**approval);need(s['online'] is True,'WORKER_OFFLINE')
                c.change(stage='安装已返回，正在核对 Cumora 成员与设备心跳')
                a=live.call(seat,op='audit');b=a['binding'];w=a['worker'];need(a['config']==config and a['profile']==approval['profile'] and a['base']==approval['base'] and a['live']==approval['live'],'CONFIG_READBACK')
                need(a['ssh_verified'] is True and a['display_name']==config['name'] and b['org']=='A' and b['employee']=='A-sales' and b['heartbeat'] is True and w['online'] is True and b['device']==s['device']==w['device'] and not a['rows'],'EMPLOYEE_BINDING')
                p=ScopedProvider(ROOT,self.folder/'requests.sqlite','intro' if self.mode=='paid-check' else config['capability']);self.provider=p
                pump=live.Pump(seat,p);self.pump=pump;t=threading.Thread(target=pump.run,daemon=True);t.start()
                def end_pump():pump.stop.set();t.join(65)
                stack.callback(end_pump);stack.enter_context(member_web(ScopedWeb(seat,p),self.port+1,self.hop))
                proof=dict(display_name=a['display_name'],employee=b['employee'],device=b['device'],profile=a['profile'],ssh_verified=True,heartbeat=True)
                live.exclusive(self.folder/'installed.json',dict(config=config,proof=proof,base=a['base'],live=a['live'],target='Ubuntu-22.04'))
                c.change(phase='online',stage='已安装并接入 Cumora',proof=proof,chat_url='/im/start');print('ONBOARDED',flush=True)
                until=time.monotonic()+12
                while not self.quit.wait(.5):
                    need(not pump.error and seat.proc.poll() is None,'SEAT_STOPPED')
                    if time.monotonic()>=until:
                        a=live.call(seat,op='audit');need(a['worker']['online'] and a['binding']['heartbeat'] and a['binding']['device']==proof['device'],'EMPLOYEE_OFFLINE');until=time.monotonic()+12
        except Exception as exc:c.fail(reason(exc));print('DEPLOYMENT ERROR',reason(exc),flush=True)
        finally:
            if getattr(seat,'cleaned',False):put(self.folder/'cleanup.json',dict(cleaned=True,scope=seat.unit));print('WSL CLEANUP VERIFIED',flush=True)

    def close(self):
        self.quit.set()
        if self.thread:self.thread.join(300);need(not self.thread.is_alive(),'CLEANUP_PENDING')

@contextmanager
def admin_server(d):
    addr=f'127.0.0.1:{d.port}';origin='http://'+addr;page=(HERE/'onboard.html').read_bytes()
    class H(BaseHTTPRequestHandler):
        timeout=8
        def log_message(self,*args):pass
        def one(self,key):
            vals=self.headers.get_all(key,[]);return vals[0] if len(vals)==1 else None
        def emit(self,status,data,typ='application/json; charset=utf-8',location=None):
            raw=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode();self.send_response(status)
            for k,v in {'Content-Type':typ,'Content-Length':str(len(raw)),'Cache-Control':'no-store','X-Frame-Options':'DENY','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"}.items():self.send_header(k,v)
            if location:self.send_header('Location',location)
            self.end_headers()
            try:self.wfile.write(raw)
            except OSError:pass
        def trusted(self):return self.client_address[0]=='127.0.0.1' and self.one('Host')==addr
        def do_GET(self):
            if not self.trusted():return self.emit(403,{'error':'LOCAL_ONLY'})
            if self.path in ('/','/admin'):return self.emit(200,page,'text/html; charset=utf-8')
            if self.path=='/api/state':return self.emit(200,d.control.state())
            if self.path=='/im/start':
                if self.one('Sec-Fetch-Mode')!='navigate' or self.one('Sec-Fetch-Dest')!='document' or self.one('Sec-Fetch-Site') not in ('none','same-origin'):return self.emit(403,{'error':'NAVIGATION_REQUIRED'})
                if d.control.state()['phase']!='online':return self.emit(409,{'error':'NOT_ONLINE'})
                try:ticket=d.hop.issue()
                except Error as e:return self.emit(429,{'error':reason(e)})
                return self.emit(302,b'',location=f'http://127.0.0.1:{d.port+1}/entry/'+ticket)
            return self.emit(404,{'error':'NOT_FOUND'})
        def do_POST(self):
            if not self.trusted() or self.one('Origin')!=origin or self.one('Sec-Fetch-Site')!='same-origin':return self.emit(403,{'error':'ORIGIN_DENIED'})
            if self.path not in ('/api/save','/api/onboard'):return self.emit(404,{'error':'NOT_FOUND'})
            if self.headers.get_content_type()!='application/json' or self.headers.get_all('Transfer-Encoding') or not re.fullmatch(r'[1-9][0-9]{0,3}',self.one('Content-Length') or ''):return self.emit(400,{'error':'BAD_REQUEST'})
            try:
                body=json.loads(self.rfile.read(int(self.one('Content-Length'))));save=self.path=='/api/save';need(type(body) is dict and set(body)==({'revision','config'} if save else {'revision'}),'BAD_REQUEST')
                s=d.control.save(body['revision'],body['config']) if save else d.control.onboard(body['revision']);return self.emit(200 if save else 202,s)
            except Error as exc:return self.emit(409 if str(exc) in ('REVISION_CHANGED','CONFIG_LOCKED','SAVE_REQUIRED') else 422,{'error':reason(exc)})
            except (ValueError,TypeError,KeyError,RecursionError):return self.emit(400,{'error':'BAD_REQUEST'})
    with ThreadingHTTPServer(('127.0.0.1',d.port),H) as srv:
        t=threading.Thread(target=srv.serve_forever,kwargs={'poll_interval':.1},daemon=True);t.start()
        try:yield origin+'/'
        finally:srv.shutdown();t.join()

def verify_chat(d,witness):
    a=live.call(d.seat,op='audit');rows=a['rows'];q=[r for r in rows if r['author']=='A-backup' and r['body']==model.HELLO_TEXT];answers=[r for r in rows if r['author']=='A-sales' and len(q)==1 and r['quote']==q[0]['id']]
    need(len(q)==len(answers)==1 and len(rows)==2,'CHAT_HISTORY');sha=live.sha(answers[0]['body'].encode());events=d.pump.events
    need(witness.get('pass') and (witness['origin'],witness['reply'],witness['reply_sha256'])==(q[0]['id'],answers[0]['id'],sha),'BROWSER_DB_MISMATCH')
    need(events==[{'stage':'accepted','reply_digest':sha}] and d.provider.attempts()==1 and a['worker']['turns']==1 and not a['worker']['failures'] and a['binding']['heartbeat'],'MODEL_RECEIPT')
    return dict(origin=q[0]['id'],reply=answers[0]['id'],reply_sha256=sha,attempts=1,external_requests=int(d.mode=='paid-check'),name=a['display_name'],profile=a['profile'],device=a['binding']['device'],worker=a['worker']['mode'])

def main():
    ap=argparse.ArgumentParser();ap.add_argument('mode',choices=[*PORTS,'stop']);ap.add_argument('--open',action='store_true');args=ap.parse_args();mode=args.mode
    need(os.name=='nt' and __debug__,'WINDOWS_REQUIRED');HOME.mkdir(parents=True,exist_ok=True);lease=HOME/'current.json';verified=HOME/'rehearsed.json'
    if mode=='stop':
        if lease.exists():put(HOME/('stop-'+json.loads(lease.read_bytes())['id']),{'requested':True});print('Stop requested for onboarding only.')
        else:print('No active user onboarding service.')
        return
    port=PORTS[mode];run=secrets.token_hex(8);out=HOME/run;out.mkdir();files=candidate();live.exclusive(out/'candidate.json',files)
    if mode!='rehearse':
        need(verified.is_file() and json.loads(verified.read_bytes())['candidate']==files,'REHEARSAL_REQUIRED');model._config(ROOT)
    if mode=='paid-check':need(not (HOME/'paid-attempt.json').exists(),'PAID_ATTEMPT_ALREADY_USED')
    live_web.COOKIE='weyai_onboarding_'+str(port);available=wsl_available();need(available,'WSL_NOT_REGISTERED');d=Deployment(out,mode,port,available)
    with ExitStack() as stack:
        if mode=='rehearse':
            from unittest.mock import patch
            from presentation import local_response
            stack.enter_context(patch.object(model,'_config',return_value=('/offline','local-fixture')));stack.enter_context(patch.object(model,'_post',side_effect=local_response))
        if mode=='paid-check':
            from unittest.mock import patch
            external_post=model._post
            def single(path,key,wire,*rest):
                body=json.loads(wire);need(body['messages']==[{'role':'system','content':model._SYSTEM},{'role':'user','content':model.HELLO_TEXT}] and body['model']==model._PIN and 'tools' not in body,'PAID_SCOPE')
                try:live.exclusive(HOME/'paid-attempt.json',{'run':run,'policy':'one-synthetic-greeting-no-retry'})
                except FileExistsError:raise model.ProviderError('PAID_ATTEMPT_USED') from None
                return external_post(path,key,wire,*rest)
            stack.enter_context(patch.object(model,'_post',new=single))
        stack.callback(d.close);url=stack.enter_context(admin_server(d));print('ADMIN LISTENING',mode,url,flush=True)
        browser_mode={'start':'ready','rehearse':'rehearse','paid-check':'paid-check'}[mode]
        subprocess.run(['node',str(HERE/'onboard_browser.mjs'),browser_mode,str(out)],check=True,cwd=ROOT,timeout=360)
        witness=json.loads((out/'browser.json').read_bytes())
        if mode!='start':
            receipt=verify_chat(d,witness);live.exclusive(out/'pass.json',receipt);print('VERIFIED',mode,run,'quoted reply',flush=True)
        else:
            need(witness.get('pass') and d.control.state()['phase']=='draft' and d.thread is None,'NOT_DRAFT');live.exclusive(lease,{'id':run});print('ONBOARDING ADMIN READY',url,'waiting for operator',flush=True)
            try:
                if args.open:webbrowser.open(url)
                while not (HOME/('stop-'+run)).exists():time.sleep(.5)
            except KeyboardInterrupt:pass
            finally:
                if lease.exists() and json.loads(lease.read_bytes())['id']==run:lease.unlink()
    if mode=='rehearse':need(json.loads((out/'cleanup.json').read_bytes())['cleaned'],'CLEANUP_NOT_PROVEN');put(verified,dict(candidate=files,run=run))

if __name__=='__main__':
    try:main()
    except Exception as exc:print('ONBOARDING STOPPED',reason(exc),flush=True);sys.exit(2)
