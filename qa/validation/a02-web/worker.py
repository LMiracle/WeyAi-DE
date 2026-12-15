"""A-02 QA supervisor. Only accepts a DE-Server published release. Model peer is deliberately scripted."""
from contextlib import contextmanager, closing
from pathlib import Path
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import hashlib, json, os, re, secrets, select, socket, sqlite3, subprocess as sp, threading

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
DEB=ROOT/'qa/evidence/verify13-hostpkg-4283cfdc96fe931a/weyai-de-worker-host_0.1.0~pilot1-1_amd64.deb'
DEB_SHA='b96818d2d4400b87db7c7a9b20bc226a777ab9e3297d05b0c94c95d9f89398bf'
PKG=Path('/tmp/a02-host-package'); STORE=Path('/var/lib/weyai-de-host'); STATE=Path('/var/lib/weyai-de-worker'); RUN=Path('/run/weyai-de')
SRC=Path('/var/lib/weyai-de/seat/current'); TRUST=Path('/opt/weyai-de/trusted'); IMAGE=Path('/opt/weyai-de/running'); RESIDENT=Path('/opt/weyai-de/service/resident.py'); UID=61124
ENV={'PATH':'/usr/sbin:/usr/bin:/bin','LANG':'C.UTF-8','HOME':'/tmp'}

def need(ok,code):
    if not ok: raise ValueError(code)

def file_sha(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def kernel_root():
    return ['/usr/bin/bwrap','--die-with-parent','--unshare-pid','--unshare-ipc','--unshare-cgroup-try','--new-session','--ro-bind','/usr','/usr',*[v for n in ('bin','sbin','lib','lib64') for v in ('--symlink','usr/'+n,'/'+n)],'--proc','/proc','--dev','/dev','--tmpfs','/tmp','--clearenv','--setenv','PATH','/usr/bin:/bin','--setenv','LANG','C.UTF-8']

def preinstall():
    need(os.getpid()==1 and os.geteuid()==0 and socket.gethostname()=='A-test-linux' and {n for _,n in socket.if_nameindex()}=={'lo'},'TEST_SCOPE')
    need(file_sha(DEB)==DEB_SHA,'HOST_PACKAGE_PIN')
    sp.run(['/usr/bin/dpkg-deb','-x',str(DEB),str(PKG)],check=True,timeout=20)
    for p in (STORE,STATE,RUN): p.mkdir(mode=0o700)
    for p in (STATE,RUN): os.chown(p,UID,65534)
    need(not SRC.exists(),'TARGET_NOT_FRESH')

def publish_snapshot(digest,body):
    need(re.fullmatch(r'[a-f0-9]{64}',digest) and file_sha(SRC/'release.json')==digest and json.loads((SRC/'release.json').read_bytes())==body,'RELEASE_READBACK')
    manifest=SRC/'active/manifest.json';need(file_sha(manifest)==body['runtime_manifest'],'CONFIG_MANIFEST');cfg=json.loads(manifest.read_bytes())['config'];need(cfg['owner']=='A-backup','NOT_APPROVED_CONTACT')
    a=PKG/'etc/weyai-de/approval.json';a.write_bytes(json.dumps({'target':body['target'],'binding':body['binding'],'release':digest}).encode());a.chmod(0o600)
    helper=str(PKG/'usr/libexec/weyai-de-host/publish.py');cmd=[*kernel_root(),'--ro-bind',str(PKG/'etc/weyai-de'),'/etc/weyai-de','--ro-bind',str(TRUST),str(TRUST),'--ro-bind',str(SRC),str(SRC),'--bind',str(STORE),str(STORE),'--ro-bind',helper,'/publish.py','--','/usr/bin/python3','-IB','/publish.py']
    for verb,expected in [('prepare','PUBLISHED'),('verify','VERIFIED_EXISTING')]:
        r=sp.run([*cmd,verb],env=ENV,capture_output=True,timeout=35);need(r.returncode==0 and json.loads(r.stdout)=={'release':digest,'status':expected},'HOST_PACKAGE_'+verb.upper())
    return cfg['owner']

def sandbox():
    return [*kernel_root(),*[x for d in ('/var','/var/lib','/run','/opt','/opt/weyai-de','/opt/weyai-de/service') for x in ('--perms','0755','--dir',d)],'--setenv','HOME',str(STATE),'--bind',str(STATE),str(STATE),'--bind',str(RUN),str(RUN),'--chdir',str(STATE)]

DROP=['/usr/bin/setpriv','--reuid=61124','--regid=65534','--clear-groups','--bounding-set=-all','--inh-caps=-all','--ambient-caps=-all','--no-new-privs','--']

def verify_sandbox():
    check="import os,socket;from pathlib import Path;assert os.geteuid()==61124 and [x for _,x in socket.if_nameindex()]==['lo'] and not any(Path(p).exists() for p in ['/mnt','/root','.env.test.local','/tmp/a02-project','/opt/weyai-de/trusted','/run/sshd']);assert Path.cwd()==Path('/var/lib/weyai-de-worker');print('WORKER_SCOPE')"
    need(sp.check_output([*sandbox(),'--',*DROP,'/usr/bin/python3','-IB','-c',check],env=ENV,umask=0o022,timeout=12).strip()==b'WORKER_SCOPE','WORKER_ADMISSION')

def api(port,path,cred,body):
    with closing(HTTPConnection('127.0.0.1',port,timeout=12)) as c:
        headers={'Content-Type':'application/json','x-company-id':'A'}
        if cred: headers['Authorization']='Bearer '+cred
        c.request('POST',path,json.dumps(body),headers);r=c.getresponse();need(r.status in (200,201),'PAIR_API');return json.loads(r.read(32768))

def enrolled(im,target):
    code=api(im.port,'/api/computers',im.owner,{})['code'];pair=api(im.port,'/api/computers/pair',None,{'code':code,'hostName':target['host'],'engines':['claude']});dev=pair['computerId'];need(pair['companyId']==target['tenant']=='A' and re.fullmatch(r'comp-[a-z0-9-]{1,80}',dev),'PAIR_TARGET');api(im.port,'/api/agents/'+target['employee']+'/computer',im.owner,{'computerId':dev,'engine':'claude'});return dev,pair['deviceToken']

@contextmanager
def local_model():
    calls=[]
    class Peer(BaseHTTPRequestHandler):
        def log_message(self,*_): pass
        def do_POST(self):
            try:
                n=int(self.headers['Content-Length']);need(self.path=='/v1/chat/completions' and not calls and 0<n<=131072 and not self.headers.get('Authorization'),'LOCAL_MODEL_REQUEST');v=json.loads(self.rfile.read(n));need(v.get('model')=='deployment-chat' and v.get('stream') is True and not v.get('tools'),'LOCAL_MODEL_FORMAT');matches=[]
                for m in v['messages']:
                    if m['role']!='user':continue
                    body=m['content'] if isinstance(m['content'],str) else ''.join(x['text'] for x in m['content']);match=re.fullmatch(r'请汇总两笔合成金额：(\d{3})元和(\d{3})元，只返回合计。',body)
                    if match:matches.append((body,match.groups()))
                need(len(matches)==1,'LOCAL_MODEL_CONTENT');question,(left,right)=matches[0];out='合计%d元。'%(int(left)+int(right));calls.append({'question':question,'answer':out});data=b''
                for delta,stop in [({'role':'assistant','content':out},None),({},'stop')]:data+=b'data: '+json.dumps({'id':'local-test','model':'deployment-chat','object':'chat.completion.chunk','choices':[{'index':0,'delta':delta,'finish_reason':stop}]}).encode()+b'\n\n'
                data+=b'data: [DONE]\n\n';self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
            except (KeyError,ValueError,TypeError): self.send_error(400)
    with HTTPServer(('127.0.0.1',0),Peer) as server:
        t=threading.Thread(target=server.serve_forever);t.start()
        try:yield server.server_port,calls
        finally:server.shutdown();t.join(3)

def event(proc,wanted,timeout):
    need(select.select([proc.stdout],[],[],timeout)[0],'EMPLOYEE_EVENT_TIMEOUT');line=proc.stdout.readline(4097);need(0<len(line)<=4096,'EMPLOYEE_EXIT');v=json.loads(line)
    if v.get('event')=='stopped' and re.fullmatch('[A-Z_0-9]{1,64}',str(v.get('code',''))):raise ValueError('EMPLOYEE_'+v['code'])
    need(v.get('event')==wanted,'EMPLOYEE_EVENT');return v

@contextmanager
def resident(im,model,digest,dev,token):
    cmd=[*sandbox(),'--ro-bind',str(STORE/'current'),str(IMAGE),'--ro-bind',str(PKG/RESIDENT.relative_to('/')),str(RESIDENT),'--',*DROP,'/usr/bin/python3','-IB',str(RESIDENT)];boot=dict(im_base=f'http://127.0.0.1:{im.port}',model_base=f'http://127.0.0.1:{model}/v1',computer=dev,device_token=token,release=digest)
    p=sp.Popen(cmd,env=ENV,umask=0o022,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,bufsize=0)
    try:
        p.stdin.write(json.dumps(boot).encode()+b'\n');p.stdin.close();ready=event(p,'ready',35);need(ready['computer']==dev,'DIFFERENT_DEVICE');yield p,ready
    finally:
        if p.poll() is None:
            p.terminate()
            try:p.wait(5)
            except sp.TimeoutExpired:p.kill();p.wait(5)
        if not p.stdin.closed:p.stdin.close()
        p.stdout.close()

def check_origins(room,mid,dev,target):
    with closing(sqlite3.connect((STATE/'origins.sqlite').as_uri()+'?mode=ro',uri=True)) as con:
        need(con.execute('select room,id from origin').fetchall()==[(room,mid)],'MSG_CLAIM');[(raw,)]=con.execute('select value from scope');scope,device,allocation=json.loads(raw);need(scope==target and device==dev and re.fullmatch(r'[a-zA-Z0-9_-]{1,128}',allocation),'CLAIM_SCOPE');return allocation
