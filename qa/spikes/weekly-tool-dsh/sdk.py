"""Read the real runtime's stdio JSON-RPC and two private diagnostic lanes, never log raw frames."""
import base64,json,queue,threading,time

class Gate(Exception):pass

def need(test,code):
    if not test:raise Gate(code)

def unique(pairs):
    out={}
    for k,v in pairs:need(k not in out,'DUPLICATE_FIELD');out[k]=v
    return out

def parse(data):return json.loads(data,object_pairs_hook=unique)

class SDK:
    def __init__(self,host,sid):
        self.host=host;self.proc=host.proc;self.q=queue.Queue();self.events=[];self.audits=[];self.wires=[];self.sid=sid;self.counter=0;self.replies={};self.pending=set()
        for stream,kind in [(self.proc.stdout,'sdk'),(self.proc.stderr,'local')]:threading.Thread(target=self.read,args=(stream,kind),daemon=True).start()
    def read(self,stream,kind):
        for line in stream:
            if kind=='sdk' or line.startswith((b'WEEKLY_WIRE ',b'DE_SALES_AUDIT ')):self.q.put((kind,line))
        if kind=='sdk':self.q.put(('eof',b''))
    def rpc(self,method,params):
        self.counter+=1;i=self.counter;self.pending.add(i);self.proc.stdin.write(json.dumps({'jsonrpc':'2.0','id':i,'method':method,'params':params}).encode()+b'\n');self.proc.stdin.flush();return i
    def wait(self,predicate,timeout=30):
        stop=time.monotonic()+timeout
        while not predicate():
            t=stop-time.monotonic();need(t>0,'SDK_TIMEOUT')
            try:k,line=self.q.get(timeout=t)
            except queue.Empty:raise Gate('SDK_TIMEOUT') from None
            need(k!='eof','SDK_EOF');need(len(line)<300000,'FRAME_SIZE')
            if k=='local':
                if line.startswith(b'DE_SALES_AUDIT '):
                    event=parse(line.split(b' ',1)[1]);need(event['sessionId']==self.sid,'AUDIT_SESSION');self.audits.append(event)
                else:
                    _,sid,n,enc=line.strip().split(b' ');need(sid.decode()==self.sid and int(n)==len(self.wires)+1,'WIRE_BINDING');self.wires.append(parse(base64.b64decode(enc,validate=True)))
                continue
            msg=parse(line);need(msg.get('jsonrpc')=='2.0','SDK_FRAME')
            if 'id' in msg:
                i=msg['id'];need(i in self.pending and 'result' in msg,'RPC_REFUSED');self.pending.remove(i);self.replies[i]=msg['result'];continue
            par=msg.get('params',{});need('sessionId' not in par or par['sessionId']==self.sid,'SDK_SESSION')
            if msg['method']=='session.event':need(par['sessionId']==self.sid,'SDK_SESSION');self.events.append(par['event'])
    def request(self,method,params):
        i=self.rpc(method,params);self.wait(lambda:i in self.replies);return self.replies.pop(i)
    def initialize(self):
        info=self.request('initialize',{'cwd':'/tmp/home','provider':'weyai','model':'deployment-chat','maxTokens':1024})['serverInfo'];need(info['name']=='deepseek-harness-sdk-runtime','SDK_IDENTITY');return info['name']
    def prompt(self,text):return self.rpc('session/prompt',{'sessionId':self.sid,'contentBlocks':[{'type':'text','text':text}]})
    def reply(self,n,data):
        p=self.host.out/(str(n)+'.part');p.write_bytes(data);p.replace(p.with_suffix('.sse'))
