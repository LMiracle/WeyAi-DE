"""Synthetic owner attachment only. Provider credentials never cross the host boundary."""
import sys,ssl,tempfile,secrets,time,threading,subprocess,json,base64,re,hashlib,os
from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
from resident_e2e import Trial,ROOT,check
sys.path[:0]=[str(ROOT/'demo'),str(ROOT/'qa/spikes/server-model')]
import live_provider as lp,live_endpoint as ep
MODEL='gpt-6.2-sol'
TASK='把这条消息附带的文本中唯一的编号原样保存为工作区根目录的交付.md，不加任何其他字符。把文件发回给我，回复文件名和编号。'
class Online(Trial):
    sealed=False
    def compose(self,*args):
        return self.docker('compose','--env-file',os.devnull,'-p',self.project,'-f','deploy/enterprise16/compose.yaml','-f','deploy/enterprise16/dsh16.yaml',*(['-f','deploy/enterprise16/sealed16.yaml'] if self.sealed else []),'-f','-',*args,stdin=self.overlay)
    def test(self,p,port):
        services={'server':dict(image='weyai-de16-server:workspace-p0-check',environment=dict(DE_SLOTS='http://worker1:8080')),'worker1':dict(image='weyai-de16-worker:p0group'),'member':dict(image='weyai-de16-server:workspace-p0-check')}
        self.overlay=json.dumps(dict(services=services))
        self.up();self.admin=self.env['DE_BOOTSTRAP_TOKEN'];self.admin=self.api('createTenant',name='Synthetic',adminName='Admin')['token']
        dep=self.api('createDepartment',name='Sales')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
        owner=self.api('me');self.owner=owner['member'];self.compose('down')
        url='https://host.docker.internal:'+str(port)+'/v1'
        self.env.update(DE_MODEL_REMOTE_TENANT=owner['tenant'],DE_MODEL_REMOTE_NAME=MODEL,DE_MODEL_REMOTE_URL=url,DE_ALLOW_EXTERNAL_MODEL=url,DE_REMOTE_SECRET_PATH=(p/'relay').as_posix(),DE_SLOT_WRAP_PATH=(p/'wrap').as_posix())
        services['worker1'].update(environment=dict(SSL_CERT_FILE='/qa.pem'),volumes=[(p/'cert.pem').as_posix()+':/qa.pem:ro'])
        self.sealed=True;self.overlay=json.dumps(dict(services=services));self.up()
        print('sealed stack ready',flush=True)
        check('openai/'+MODEL in self.api('state')['dshWorkspaceModels'],'catalog')
        self.key=self.api('onboard',owner=self.owner,name='Lin',role='Sales',modelName='openai/'+MODEL,plugins=['tool-fs'],limit=6,dshWorkspace=True)['id']
        def inspect():
            row=self.api('inspect',id=self.key)
            check(row['sealed'] and row['dshWorkspace'] and row['plugins']==['tool-fs'] and row['provider']=='openai','binding')
            return row
        check(inspect()['used']==0,'clean budget');print('PASS sealed workspace grant',flush=True)
        self.compose('stop','server');self.offline()
        mid=self.api('send',employee=self.key,text=TASK,file=dict(name='编号.txt',mime='text/plain',dataBase64=base64.b64encode(self.value.encode()).decode()))['id']
        check(re.fullmatch(r'm-[a-zA-Z0-9_-]+',mid),'origin');self.source=mid+'.txt'
        end=time.monotonic()+165
        while time.monotonic()<end:
            rows=self.api('history',employee=self.key)['rows'];replies=[r for r in rows if r['quote']==mid and r['author']==self.key]
            if any(not r['files'] for r in replies):break
            time.sleep(1)
        self.offline();self.up();s=inspect();print('usage',s['used'],s['tokens'],'error',s.get('errorCode'),flush=True)
        files=[r for r in replies if r['files']==['交付.md']];check(len(files)==1 and len(replies)==2,'quoted attachment and reply')
        check(any(self.value in r['body'] and '交付.md' in r['body'] for r in replies),'answer')
        doc=self.api('download',employee=self.key,mid=files[0]['id'],index=0);data=base64.b64decode(doc['data'],validate=True)
        check(data==self.value.encode() and doc['name']=='交付.md','original bytes')
        check(s['used']==len(self.events) and s['tokens']['missing']==0 and self.actions==['read','write'],'tokens or tools')
        print('PASS',MODEL,mid,files[0]['id'],hashlib.sha256(data).hexdigest(),self.actions,flush=True)
        check(self.api('retire',id=self.key)['status']=='retired','retire')
    def project_request(self,b):
        check(b['model']==MODEL and b['stream'] and len(self.events)<6,'scope')
        tools=[t for t in b['tools'] if t['function']['name'] in ('read','write')]
        check(len(tools)==2 and self.source and any(TASK in str(m['content']) and self.source in str(m['content']) for m in b['messages'] if m['role']=='user'),'task')
        messages=[dict(role='user',content=TASK+' 本条附件在工作区：'+self.source)]
        for m in b['messages']:
            if m['role']=='assistant' and m.get('tool_calls'):
                for call in m['tool_calls']:
                    f=call['function'];args=json.loads(f['arguments']);name=f['name'];target=args.get('path',args.get('file_path',''))
                    check(name in ('read','write') and target in (self.source,'交付.md','./'+self.source,'./交付.md'),'path')
                messages.append(dict(role='assistant',content=None,tool_calls=m['tool_calls']))
            if m['role']=='tool':
                text=m['content'];check(isinstance(text,str) and len(text)<1500,'size')
                text=text.replace('/data/employee/files/','');check(not re.search(r'/(proc|etc|data|opt|app|run)/',text),'private')
                messages.append(dict(role='tool',tool_call_id=m['tool_call_id'],content=text))
        return dict(messages=messages,tools=tools,stream=True,store=False,max_tokens=512,stream_options={'include_usage':True})

def main():
    path,key=lp._config(ROOT);check(lp._PIN==MODEL,'model')
    t=Online(None);t.actions=[];t.source=None;t.value=secrets.token_hex(6)
    relay=secrets.token_hex(32)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            try:
                check(self.path=='/v1/chat/completions' and secrets.compare_digest(self.headers.get('Authorization',''),'Bearer '+relay),'auth')
                b=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                body=t.project_request(b);t.events.append(1)
                _,kind,data=ep.send((lp._HOST,443,path,key,MODEL),body)
                check(kind=='text/event-stream','SSE')
                for line in data.splitlines():
                    if line.startswith(b'data: {'):
                        for choice in json.loads(line[6:]).get('choices',[]):
                            for call in choice.get('delta',{}).get('tool_calls',[]):
                                name=call.get('function',{}).get('name')
                                if name:t.actions.append(name)
                print('request',len(t.events),'calls',t.actions,flush=True)
                self.send_response(200);self.send_header('Content-Type',kind);self.end_headers();self.wfile.write(data)
            except Exception as exc:
                print('relay failure',type(exc).__name__,str(exc) if type(exc) is RuntimeError and str(exc) in ('path','task','size','private','auth','scope') else '',flush=True);self.send_error(502)
    with tempfile.TemporaryDirectory() as td,HTTPServer(('127.0.0.1',0),Handler) as srv:
        p=Path(td);(p/'relay').write_text(relay);(p/'wrap').write_bytes(secrets.token_bytes(32))
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=host.docker.internal','-addext','subjectAltName=DNS:host.docker.internal','-keyout','key.pem','-out','cert.pem'],cwd=p,check=True,stderr=subprocess.PIPE)
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(p/'cert.pem',p/'key.pem');srv.socket=tls.wrap_socket(srv.socket,server_side=True)
        threading.Thread(target=srv.serve_forever,daemon=True).start();print(t.project,flush=True)
        try:t.test(p,srv.server_port)
        finally:
            srv.shutdown();t.compose('down','-v');check(not any(t.docker(*cmd,'--filter','label=com.docker.compose.project='+t.project) for cmd in [('ps','-aq'),('network','ls','-q'),('volume','ls','-q')]),'cleanup');print('cleanup verified',t.project)
if __name__=='__main__':main()
