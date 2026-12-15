"""Windows-side demo control plane. No remote shell, web-provided path, or key."""
from contextlib import contextmanager
import json
import os
import re
import secrets
import threading
import time

import live_provider as model
import live_web as native
from presentation_gateway import Presentation, ManualWeb


class Error(RuntimeError):
    pass


def need(ok,code):
    if not ok: raise Error(code)


def put(path, value):
    tmp=path.with_suffix('.'+secrets.token_hex(5)+'.tmp')
    with tmp.open('x',encoding='utf8') as f:
        json.dump(value,f,ensure_ascii=False,sort_keys=True);f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)


class Control:
    def __init__(self,folder,mode,available,start):
        self.lock=threading.RLock(); self.path=folder/'state.json';self.start=start;self.available=available
        self.data=dict(phase='draft',revision=0,config=dict(name='销售数字员工',server='',capability='weekly'),
            servers=[dict(id='wsl-local',label='本机 WSL · Ubuntu-22.04',enabled=available),dict(id='example-remote',label='远程服务器（示例，未登记）',enabled=False)],
            stage='等待配置',error=None,chat_url=None,proof=None,mode=mode)
        put(self.path,self.data)

    def state(self):
        with self.lock:return json.loads(self.path.read_bytes())

    def change(self,**fields):
        with self.lock:
            new=self.data|fields;put(self.path,new);self.data=new;return self.state()

    def revision(self,rev):need(type(rev) is int and self.data['revision']==rev,'REVISION_CHANGED')

    def save(self,rev,cfg):
        with self.lock:
            self.revision(rev);need(self.data['phase'] in ('draft','saved'),'CONFIG_LOCKED')
            need(type(cfg) is dict and set(cfg)=={'name','server','capability'},'INVALID_CONFIG')
            n=cfg['name'];need(type(n) is str and n==n.strip() and re.fullmatch(r'[A-Za-z0-9\u4e00-\u9fff _-]{1,24}',n),'INVALID_NAME')
            need(self.available and cfg['server']=='wsl-local','SERVER_UNAVAILABLE');need(cfg['capability'] in ('weekly','intro'),'INVALID_CAPABILITY')
            return self.change(phase='saved',stage='配置已保存，尚未安装',revision=rev+1,config=dict(cfg))

    def onboard(self,rev):
        with self.lock:
            self.revision(rev)
            if self.data['phase'] in ('deploying','online'):return self.state()
            need(self.data['phase']=='saved','SAVE_REQUIRED');s=self.change(phase='deploying',stage='正在连接所选 WSL 服务器')
            self.start(dict(s['config']));return self.state()

    def fail(self,code):
        return self.change(phase='error',stage='入职或运行已中止',chat_url=None,error=code)


class ScopedProvider(Presentation):
    def __init__(self,root,ledger,capability):
        need(capability in ('weekly','intro'),'INVALID_CAPABILITY');self.capability=capability;super().__init__(root,ledger)

    def allows(self,text):return model.Provider.approve_text(text) and (self.capability=='weekly' or text==model.HELLO_TEXT)

    def accept(self,mid,text):
        if not self.allows(text):raise model.ProviderError('CAPABILITY_DENIED')
        return super().accept(mid,text)


class ScopedWeb(ManualWeb):
    def call(self,msg):
        if msg.get('op')=='native_web' and msg.get('action')=='rest' and msg.get('method')=='POST' and re.fullmatch(r'/api/conversations/[\w-]+/messages',msg.get('target',''),re.ASCII):
            b=msg.get('body');t=b.get('body') if isinstance(b,dict) else None
            if not self.provider.allows(t):return self.denied(422,'CAPABILITY_DENIED')
        return super().call(msg)


class Hop:
    """One-shot top-level navigation from the local admin to the separate member origin."""
    def __init__(self):self.lock=threading.Lock();self.active={}
    def issue(self):
        with self.lock:
            now=time.monotonic();self.active={k:v for k,v in self.active.items() if v>now}
            need(len(self.active)<64,'TOO_MANY_NAVIGATIONS');k=secrets.token_urlsafe(32);self.active[k]=now+30;return k
    def take(self,k):
        with self.lock:return self.active.pop(k,0)>time.monotonic()


@contextmanager
def member_web(seat,port,hop):
    class Request(native._Request):
        def do_GET(self):
            if not self.path.startswith('/entry/'):
                return super().do_GET()
            token=self.path[7:];srv=self.server
            if not (self.client_address[0]=='127.0.0.1' and self._one('Host')==srv.hostport and not srv.stopping.is_set()
                    and self._one('Sec-Fetch-Site') in ('same-site','same-origin','none') and self._one('Sec-Fetch-Mode')=='navigate'
                    and self._one('Sec-Fetch-Dest')=='document' and re.fullmatch(r'[A-Za-z0-9_-]{43}',token) and hop.take(token)):
                return self._deny()
            # The navigation token is not a chat credential. Set only the ordinary-member cookie.
            return self._reply(200,native.BOOT,'text/html; charset=utf-8',bootstrap=True)
    with native._Server(port,seat,native._assets()) as server:
        server.RequestHandlerClass=Request
        th=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.1},daemon=True);th.start()
        try:yield
        finally:server.stopping.set();server.shutdown();th.join()
