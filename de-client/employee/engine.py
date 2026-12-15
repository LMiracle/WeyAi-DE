"""One Linux SDK turn. Caller supplies verified immutable active/, a fresh private home,
and a private PID/UTS/network sandbox (loopback only). No reusable service or agent profile.
"""
from contextlib import contextmanager
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import subprocess
import threading
import time

EXE = 'deepseek-harness-sdk-runtime-linux-x64'
NATIVE = 'immutable-native/node-addon-require-builtin-linux-x64-gnu/0.1.10/linux-x64-gnu/linux-x64-gnu-napi-v9.node'
SYSTEM = 'pkg/dfa6d5861f51ddb5112a7c92e560752d79c2a89362c0634c8d4f0fc888b21487/@deepseek-ai/node-addon-system-linux-x64/bin/glibc/system.node'
OFF = ('llm-deepseek','deepseek-auth','deepseek-llm-api-extensions','plugin-package-inventory-deepseek',
       'session-log-deepseek','tool-fs','terminal-bash','terminal-pwsh','persistent-bash','persistent-pwsh',
       'pty','subprocess','llm-retry','mcp-resources')
LIMIT = 131072

class EngineError(RuntimeError):
    """Stable error code only; never includes prompt, model response, stderr or credentials."""

def _need(test, code):
    if not test:
        raise EngineError(code)

def _check_request(body, text):
    _need(type(body) is dict and body.get('model') == 'deployment-chat' and body.get('stream') is True, 'MODEL_REQUEST')
    _need(not body.get('tools') and not body.get('functions') and body.get('tool_choice') in (None,'none')
          and body.get('function_call') in (None,'none'), 'TOOLS_PRESENT')
    messages = body.get('messages')
    _need(type(messages) is list and 1 <= len(messages) <= 4, 'MODEL_MESSAGES')
    matching = 0
    for msg in messages:
        _need(type(msg) is dict and msg.get('role') in ('user','system','developer') and not msg.get('tool_calls'), 'MODEL_MESSAGES')
        c = msg.get('content')
        if type(c) is list:
            _need(all(type(x) is dict and x.get('type')=='text' and type(x.get('text')) is str for x in c), 'MODEL_CONTENT')
            c = ''.join(x['text'] for x in c)
        _need(type(c) is str and len(c.encode()) <= 32768, 'MODEL_CONTENT')
        matching += msg['role']=='user' and c==text
    _need(matching==1, 'MODEL_INPUT_MISMATCH')

def _model_packet(body, text, persona, home):
    """Validate the SDK's internal context, then send only the authorized turn."""
    _check_request(body, text)
    messages = body['messages']
    _need(2 <= len(messages) <= 3, 'MODEL_CONTEXT')
    def content(msg):
        _need(set(msg) == {'role','content'}, 'MODEL_CONTEXT')
        c = msg['content']
        if isinstance(c, list):
            _need(len(c) == 1 and set(c[0]) == {'type','text'}, 'MODEL_CONTEXT')
            return c[0]['text']
        return c
    _need(messages[0]['role'] in ('system','developer') and content(messages[0]) == persona.strip(), 'MODEL_PERSONA')
    reminder = ('<system-reminder>\nThe following information describes your current session:\n\n'
                'Current working directory: ' + json.dumps(str(home), ensure_ascii=False) + '.\n</system-reminder>')
    users = [content(m) for m in messages[1:] if m['role']=='user']
    _need(len(users)==len(messages)-1 and (users==[text] or (len(users)==2 and sorted(users)==sorted([text,reminder]))), 'MODEL_CONTEXT')
    return json.dumps(dict(model='deployment-chat', stream=True, store=False, max_tokens=512,
                           messages=[dict(role='system',content=persona),dict(role='user',content=text)]),ensure_ascii=False).encode()

@contextmanager
def _guard(port, text, deadline, *, persona=None, home=None):
    """Inspect before forwarding. Never strip a tool definition to manufacture a pass.
    The scripted local pilot needs just OpenAI text SSE. Buffer and reject any tool
    delta before the SDK can consume it. No redirects, inherited proxy or auth headers.
    """
    state = {'requests':0, 'error':None, 'output':None}
    stop = threading.Event()
    lock = threading.Lock()
    live = []
    def track(sock):
        with lock:
            _need(not stop.is_set() and time.monotonic()<deadline, 'MODEL_TIMEOUT')
            live.append(sock)
    class Handler(BaseHTTPRequestHandler):
        timeout = 4
        def log_message(self, *_): pass
        def do_POST(self):
            upstream = response = None
            try:
                _need(self.path=='/v1/chat/completions' and not state['requests'] and state['error'] is None,'MODEL_ROUTE')
                _need(self.headers.get_all('Authorization')==['None'] and 'x-api-key' not in self.headers,'UNEXPECTED_AUTH')
                n = int(self.headers.get('Content-Length','-1'))
                _need(0<n<=LIMIT and 'Transfer-Encoding' not in self.headers, 'MODEL_SIZE')
                data = self.rfile.read(n)
                _need(len(data)==n, 'MODEL_SIZE')
                body=json.loads(data)
                _check_request(body,text)
                _need(persona is not None and home is not None,'MODEL_CONTEXT')
                data=_model_packet(body,text,persona,home)
                upstream = http.client.HTTPConnection('127.0.0.1',port,timeout=max(.1,min(20,deadline-time.monotonic())))
                upstream.connect(); track(upstream.sock)
                state['requests'] += 1
                upstream.request('POST','/v1/chat/completions',data,{'Content-Type':'application/json','Accept':'text/event-stream'})
                response = upstream.getresponse()
                _need(response.status==200 and response.getheader('Content-Type','').split(';')[0].strip()=='text/event-stream','MODEL_HTTP')
                sse = bytearray(); parts = []; stopped = False
                while len(sse)<LIMIT and time.monotonic()<deadline:
                    line = response.readline(32769)
                    _need(0<len(line)<=32768 and len(line)+len(sse)<=LIMIT,'MODEL_STREAM')
                    sse.extend(line)
                    if not line.strip() or line.startswith(b':'): continue
                    _need(line.startswith(b'data:'),'MODEL_STREAM')
                    item = line[5:].strip()
                    if item==b'[DONE]': break
                    obj = json.loads(item); choices = obj.get('choices')
                    _need('error' not in obj and type(choices) is list and len(choices)<=1,'MODEL_STREAM')
                    for c in choices:
                        delta = c['delta']
                        _need(c.get('index')==0 and not stopped and c.get('finish_reason') in (None,'stop') and
                              type(delta) is dict and set(delta)<= {'role','content'} and delta.get('role','assistant')=='assistant','MODEL_DELTA')
                        content = delta.get('content'); _need(content is None or type(content) is str,'MODEL_DELTA')
                        parts.append(content or ''); stopped = c.get('finish_reason')=='stop'
                else: raise EngineError('MODEL_STREAM')
                output = ''.join(parts).strip(); _need(stopped and 0<len(output.encode())<=8192,'MODEL_OUTPUT')
                state['output'] = output
                sse.extend(b'\n'); self.send_response(200); self.send_header('Content-Type','text/event-stream')
                self.send_header('Content-Length',str(len(sse))); self.end_headers(); self.wfile.write(sse)
            except Exception as err:
                state['error'] = str(err) if isinstance(err,EngineError) else 'MODEL_PROTOCOL'
                try: self.send_error(403)
                except OSError: pass
            finally:
                if response: response.close()
                if upstream: upstream.close()
    class Server(HTTPServer):
        def get_request(self):
            sock,addr=super().get_request()
            try: track(sock)
            except EngineError:
                sock.close(); raise OSError('MODEL_TIMEOUT') from None
            return sock,addr
        def handle_error(self, *_): pass  # Never print wire data or paths.
    with Server(('127.0.0.1',0),Handler) as server:
        # handle_request is bounded, and the listener is done after a single SDK request.
        server.timeout = .1
        def serve():
            while not stop.is_set() and time.monotonic()<deadline and not live:
                server.handle_request()
        thread = threading.Thread(target=serve,daemon=True); thread.start()
        try: yield f'http://127.0.0.1:{server.server_port}/v1', state
        finally:
            # Also interrupt a peer drip-feeding an incomplete line (a read timeout
            # alone is idle-only). All model and SDK sockets belong to this call.
            with lock:
                stop.set()
                for sock in live:
                    try: sock.shutdown(socket.SHUT_RDWR)
                    except OSError: pass
            thread.join(2)
            _need(not thread.is_alive(),'MODEL_STOP')

class _Wire:
    def __init__(self, proc, deadline, sid):
        self.p, self.end, self.sid = proc, deadline, sid
        self.buf = bytearray(); self.total = 0; self.seq = 0; self.events = []
        os.set_blocking(proc.stdin.fileno(), False)
    def ready(self, write=False):
        delay = self.end-time.monotonic(); _need(delay>0,'SDK_TIMEOUT')
        r,w,_ = select.select([] if write else [self.p.stdout], [self.p.stdin] if write else [], [],delay)
        _need(r or w,'SDK_TIMEOUT')
    def rpc(self, method, params):
        self.seq += 1
        data = memoryview(json.dumps(dict(jsonrpc='2.0',id=self.seq,method=method,params=params),ensure_ascii=False).encode()+b'\n')
        while data:
            self.ready(True); data = data[os.write(self.p.stdin.fileno(),data):]
        while True:
            while b'\n' not in self.buf:
                self.ready(); chunk = os.read(self.p.stdout.fileno(),32768); _need(chunk,'SDK_EOF')
                self.total += len(chunk); self.buf.extend(chunk); _need(len(self.buf)<=LIMIT and self.total<=8*LIMIT,'SDK_SIZE')
            line, _, self.buf = self.buf.partition(b'\n'); msg = json.loads(line)
            _need(type(msg) is dict and msg.get('jsonrpc')=='2.0','SDK_PROTOCOL')
            if 'id' in msg:
                _need(msg['id']==self.seq and 'result' in msg and 'error' not in msg,'SDK_RPC_'+method.replace('/','_'))
                return msg['result']
            if msg.get('method')=='session.event':
                params = msg['params']; _need(params['sessionId']==self.sid and type(params['event']) is dict,'SDK_SESSION')
                event = params['event']; kind = event['type']
                _need(not kind.startswith('tool/') and not kind.startswith('tool-call/'),'SDK_TOOL')
                if kind in ('agent/inbox/spliced','assistant/message','turn/end'): self.events.append(event)
                _need(len(self.events)<=64,'SDK_EVENTS')

def _result(events, mid):
    inserted=[]; replies=[]; ends=[]
    for event in events:
        d=event['data']; kind=event['type']
        if kind=='agent/inbox/spliced': inserted.extend(m['id'] for m in d['inserted'])
        elif kind=='assistant/message':
            blocks=d['message']['content']; _need(type(blocks) is list and all(b['type']=='text' for b in blocks),'SDK_CONTENT')
            replies.append(''.join(b['text'] for b in blocks).strip())
        elif kind=='turn/end': ends.append(d['reason']['kind'])
    _need(ends==['completed'],'SDK_TURN_INCOMPLETE')
    _need(inserted.count(mid)==1 and len(replies)==1 and 0<len(replies[0].encode())<=8192,'SDK_RESULT')
    return replies[0]

def _run(active, home, port, persona, org, employee, room, text):
    _need({name for _,name in socket.if_nameindex()}=={'lo'},'LOOPBACK_SANDBOX_REQUIRED')
    for p in (home,active):
        _need(p.is_absolute() and p==p.resolve(strict=True) and p.is_dir(),'RUNTIME_PATH')
    _need(home!=active and active not in home.parents and home not in active.parents and
          home.stat().st_uid==os.geteuid() and not any(home.iterdir()),'FRESH_HOME_REQUIRED')
    for rel in (EXE,NATIVE,SYSTEM):
        p=active/rel; _need(p==p.resolve(strict=True) and p.is_file(), 'RUNTIME_TREE')
    home.chmod(0o700)
    link=home/'.cache'/SYSTEM; link.parent.mkdir(parents=True,mode=0o700); link.symlink_to(active/SYSTEM)
    dsh=home/'dsh'; dsh.mkdir(mode=0o700); tmp=home/'tmp'; tmp.mkdir(mode=0o700)
    env={'HOME':str(home),'DSH_HOME':str(dsh),'TMPDIR':str(tmp),'PATH':'/usr/bin:/bin','DSH_TELEMETRY_DISABLED':'1',
         'NARB_NATIVE_CACHE_DIR':str(active/'immutable-native')}
    exe = active/EXE
    launch=['/usr/bin/setpriv','--no-new-privs','--','/usr/bin/prlimit','--core=0','--cpu=45','--fsize=16777216',
            '--nofile=128','--nproc=128','--',str(exe)]
    opts=dict(env=env,cwd=home,stderr=subprocess.DEVNULL,close_fds=True,start_new_session=True,umask=0o077)
    version=subprocess.run(launch+['--version'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,timeout=10,**opts)
    _need(version.returncode==0 and version.stdout.strip()==b'0.2.3-alpha.3','CLI_VERSION')
    sid='de-'+hashlib.sha256(json.dumps([org,employee,room],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()[:24]
    end=time.monotonic()+55
    with _guard(port,text,end,persona=persona,home=home) as (url,guard):
        # This SDK requires a nonempty header even for a keyless local server. The
        # scheme-only declaration has no token, authenticates nothing and never leaves
        # the private SDK-to-guard hop. The model-facing request has no auth header.
        provider={'displayName':'Local deployment','api':'openai-completions','baseURL':url,'headers':{'Authorization':'None'},
                  'models':[{'id':'deployment-chat','input':['text'],'contextWindow':16384,'maxTokens':512}]}
        profile=home/'sdk-profile.json'
        with profile.open('x',encoding='utf-8') as f:
            json.dump([{'id':name,'disabled':True} for name in OFF]+[
                {'id':'system-prompt','config':{'includeHarnessIdentity':False,'includeRuntimeContext':False,'personaPrefix':persona}},
                {'insert':[{'id':'de-pi','name':'@deepseek-ai/dsh-llm-pi-ai','config':{'providers':{'de-local':provider}}}]}],f)
        p=subprocess.Popen(launch+['--profile','sdk-minimal','--patch',str(profile)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0,**opts)
        try:
            wire=_Wire(p,end,sid)
            init=wire.rpc('initialize',dict(cwd=str(home),provider='de-local',model='deployment-chat',maxTokens=512))
            name=init['serverInfo']['name']; _need(name=='deepseek-harness-sdk-runtime' and init['serverInfo']['version'],'SDK_RUNTIME')
            _need(os.path.samefile('/proc/%d/exe'%p.pid,exe),'SDK_EXE')
            queued=wire.rpc('session/prompt',{'sessionId':sid,'contentBlocks':[{'type':'text','text':text}]})
            mid=queued['messageId']; _need(type(mid) is str and re.fullmatch(r'[A-Za-z0-9._:-]{1,160}',mid),'SDK_ENQUEUE')
            wire.rpc('session/wait',{'sessionId':sid}); _need(wire.rpc('shutdown',{})=={},'SDK_SHUTDOWN')
            p.stdin.close(); rc=p.wait(timeout=5); _need(rc==0,'SDK_EXIT')
            if guard['error']: raise EngineError(guard['error'])
            reply=_result(wire.events,mid)
            _need(guard['requests']==1 and reply==guard['output'],'SDK_MODEL_MISMATCH')
            return reply,dict(runtime_name=name,cli_version=version.stdout.decode().strip(),model_requests=guard['requests'],
                              session=sid,message_id=mid,finish='completed',sdk_exit=rc)
        finally:
            if p.poll() is None:
                try: os.killpg(p.pid,signal.SIGKILL)
                except ProcessLookupError: pass
                p.wait(timeout=3)
            p.stdin.close(); p.stdout.close()

def answer(active: Path, home: Path, model_base: str, persona: str, org: str, employee: str, room: str, text: str) -> tuple[str,dict]:
    """Return only a correlated, completed, text-only answer. Failure consumes this home."""
    m=re.fullmatch(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})/v1',model_base) if type(model_base) is str else None
    _need(m and int(m[1])<=65535,'MODEL_BASE')
    try:
        for s,limit in ((persona,8192),(org,256),(employee,256),(room,1024),(text,8192)):
            _need(type(s) is str and s.strip() and '\x00' not in s and len(s.encode())<=limit,'TURN_INPUT')
        return _run(active,home,int(m[1]),persona,org,employee,room,text)
    except EngineError: raise
    except (OSError,ValueError,KeyError,AttributeError,TypeError,RecursionError,subprocess.SubprocessError):
        raise EngineError('SDK_FAILURE') from None
