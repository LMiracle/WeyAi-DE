"""One first DM on a local pilot seat. No shell actions, group replies, tools or implicit redelivery.
The supervisor supplies a fresh pairing code and endpoint references via stdin, never a human auth token.
Run from the verified, non-writable release tree. Private deployments require a TLS adapter.
"""
import hashlib,http.client,json,os,re,socket,sys,tempfile,time
from pathlib import Path

class Gate(Exception):pass

def need(x,code):
    if not x:raise Gate(code)

def handle(x):return isinstance(x,str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}',x) is not None

def text_ok(s):return isinstance(s,str) and 0<len(s.encode())<=4096 and not s.startswith('-') and not any(ord(c)<32 or ord(c)==127 for c in s)

def emit(event,**fields):print(json.dumps(dict(event=event,**fields),ensure_ascii=True),flush=True)

def secret_frame():
    row=sys.stdin.buffer.readline(8193);need(0<len(row)<=8192 and row.endswith(b'\n'),'BOOTSTRAP_FRAME');v=json.loads(row);need(type(v) is dict,'BOOTSTRAP_FRAME');return v

class Loopback:
    def __init__(self,base,org):
        m=re.fullmatch(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})',base) if isinstance(base,str) else None
        need(m and int(m[1])<=65535 and handle(org),'LOCAL_ENDPOINT');self.port=int(m[1]);self.org=org
    def open(self,path,token=None,body=None,stream=False):
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=50 if stream else 12)
        headers={'x-company-id':self.org};data=None
        if token:headers['authorization']='Bearer '+token
        if body is not None:headers['content-type']='application/json';data=json.dumps(body).encode()
        try:
            c.request('POST' if data is not None else 'GET',path,body=data,headers=headers);res=c.getresponse();need(res.status==200,'IM_HTTP_'+str(res.status))
            if stream:
                need(res.getheader('Content-Type','').split(';')[0]=='text/event-stream','IM_STREAM');return c,res
            raw=res.read(1048577);need(len(raw)<=1048576,'IM_LIMIT');return json.loads(raw)
        finally:
            if not stream or sys.exc_info()[0] is not None:c.close()

def frames(response):
    name=None;data=[];size=0;deadline=time.monotonic()+85
    while time.monotonic()<deadline:
        line=response.readline(16385);need(0<len(line)<=16384,'STREAM_FRAME');line=line.rstrip(b'\r\n');size+=len(line);need(size<=65536,'STREAM_FRAME')
        if not line:
            if name and data:yield name,json.loads(b'\n'.join(data))
            name=None;data=[];size=0
        elif line.startswith(b'event:'):name=line[6:].strip().decode('ascii')
        elif line.startswith(b'data:'):data.append(line[5:].lstrip())
    raise Gate('WAKE_TIMEOUT')

def origin(org,employee,room,ctx,history):
    # The upstream wake identifies a room, not the origin id. Never treat arbitrary history as new work.
    need(handle(room) and type(ctx) is list and type(history) is list and len(ctx)==len(history)==1,'FIRST_DM_REQUIRED')
    a=ctx[0];b=history[0];need(a.get('company_id')==org and a.get('conversation_id')==room and a.get('conversation_kind')=='direct' and a.get('author_kind')=='human' and a.get('kind')=='text','ORIGIN_SCOPE');k=('id','author_id','body','kind');need(all(a.get(x)==b.get(x) for x in k) and handle(a.get('id')) and handle(a.get('author_id')) and a['author_id']!=employee and text_ok(a.get('body')),'ORIGIN_MISMATCH');return a['id'],a['author_id'],a['body']

def recipient(employee,user,members,people,assigned):
    if not all(type(x) is list for x in (members,people,assigned)) or not handle(user) or user==employee:return False
    def count(rows,id,kind):return sum(1 for x in rows if x.get('id')==id and x.get('kind')==kind)
    return len(assigned)==1 and assigned[0].get('id')==employee and len(members)==2 and all(count(rows,id,kind)==1 for rows in (members,people) for id,kind in ((employee,'agent'),(user,'human')))

def run(mode,seat):
    active=seat/'active';m=json.loads((active/'manifest.json').read_bytes());t=m['target'];org=t['tenant'];emp=t['employee'];need(handle(org) and handle(emp) and t['host']==socket.gethostname(),'TARGET');boot=secret_frame();need(set(boot)=={'im_base','pair_code','model_ref','model_base'} and boot['model_ref']=='A-sales/chat','BOOTSTRAP');api=Loopback(boot['im_base'],org);need(isinstance(boot['model_base'],str) and boot['model_base'].endswith('/v1'),'MODEL_ENDPOINT');model=Loopback(boot['model_base'][:-3],org);need(model.port!=api.port,'ENDPOINT_COLLISION')
    p=api.open('/api/computers/pair',body={'code':boot['pair_code'],'hostName':t['host'],'engines':['claude']});need(p.get('companyId')==org and handle(p.get('computerId')),'PAIR_SCOPE');device=p['deviceToken'];need(isinstance(device,str) and device,'PAIR_CREDENTIAL');emit('paired',company=p['companyId'],computer=p['computerId']);need(secret_frame()=={'activate':True},'ACTIVATE')
    assigned=lambda:api.open('/api/computers/me/agents',device)
    need([a['id'] for a in assigned()]==[emp],'ASSIGNMENT');jwt=api.open('/api/agents/'+emp+'/runtime-token',device,{})['token'];need(jwt and jwt!=device,'EMPLOYEE_CREDENTIAL')
    def cli(argv):
        r=api.open('/runtime/cli',jwt,{'argv':argv});need(r.get('ok') is True and r.get('exitCode')==0,'EMPLOYEE_CLI');return r
    def rows(verb,*args):return json.loads(cli([verb,*args,'--json'])['text'])
    who=rows('whoami');need(who.get('id')==emp and who.get('kind')=='agent','WHOAMI');sock,res=api.open('/runtime/wake-stream',jwt,stream=True)
    try:
        events=frames(res);event,hello=next(events);need(event=='ready' and hello.get('agentId')==emp,'STREAM_IDENTITY');emit('online',tenant=p['companyId'],employee=who['id'],kind=who['kind'],computer=p['computerId'])
        if mode=='--identity-only':return
        event,wake=next((name,x) for name,x in events if name=='wake' and x.get('kind')=='wake' and x.get('reason')=='message.new');room=wake['conversationId'];need(handle(room),'ROOM')
        def fresh():
            current=origin(org,emp,room,api.open('/runtime/context',jwt,{'conversationIds':[room]})['rows'],rows('messages',room));need(recipient(emp,current[1],rows('members',room),rows('participants'),assigned()),'RECIPIENT');return current
        mid,user,text=fresh();emit('input',room=room,origin=mid,author=user,body_sha256=hashlib.sha256(text.encode()).hexdigest())
        # No IM token, pairing code, response target or human auth is given to the model.
        sys.path.insert(0,str(Path(__file__).resolve().parent));from engine import answer
        with tempfile.TemporaryDirectory(prefix='de-first-',dir=os.environ['HOME']) as home:
            draft,proof=answer(active,Path(home),boot['model_base'],m['config']['soul']+'\n'+m['config']['rules'],org,emp,room,text)
        need(text_ok(draft) and fresh()==(mid,user,text),'REPLY_SCOPE');r=cli(['reply',room,draft,'--quote',mid]);effects=r.get('sideEffects');need(type(effects) is list and len(effects)==1,'POST_UNKNOWN');s=effects[0];need([s.get(k) for k in ('event','command','medium','companyId','conversationId','authorId','quotedMessageId')]==['message.posted','reply','chat',org,room,emp,mid] and handle(s.get('messageId')) and s['messageId']!=mid,'POST_UNKNOWN');emit('posted',room=room,origin=mid,reply=s['messageId'],author=emp,body_sha256=hashlib.sha256(draft.encode()).hexdigest(),engine={k:proof[k] for k in ('runtime_name','cli_version','session','message_id','finish','sdk_exit') if k in proof})
    finally:res.close();sock.close()

if __name__=='__main__':
    try:
        need(len(sys.argv)==2 and sys.argv[1] in ('--identity-only','--first-dm'),'MODE');run(sys.argv[1],Path(__file__).resolve().parents[1])
    except Exception as e:
        emit('failure',code=str(e) if isinstance(e,Gate) and re.fullmatch(r'[A-Z0-9_]{1,60}',str(e)) else type(e).__name__);sys.exit(2)
