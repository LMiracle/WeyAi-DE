"""Disposable RC6 TLS peers. Log synthetic probe IDs only; never log message bodies or keys."""
import hashlib,json,re,ssl,sys
from pathlib import Path
from http.server import ThreadingHTTPServer
from model_fixture import Fixture

class Peer(Fixture):
    def audit(self,label):
        with open('/tmp/events','a') as log:print(self.client_address[0],label,file=log)

    def do_GET(self):self.dispatch(None)
    def do_POST(self):
        size=int(self.headers.get('Content-Length','0'))
        if not 0<size<=1048576:return self.send_error(400)
        self.dispatch(json.loads(self.rfile.read(size)))

    def dispatch(self,data):
        actual=hashlib.sha256(self.headers.get('Authorization','').encode()).hexdigest()
        expected=2 if len(sys.argv)==3 and Path('/tmp/rotated').exists() else 1
        if actual!=sys.argv[expected]:
            self.audit('denied');return self.send_error(401)
        host=self.headers.get('Host','').split(':')[0]
        if host=='kb.weytoken.com' and self.path=='/agent/v1/me' and data is None:
            self.audit('identity');result=dict(org=dict(org_id='OrgQA',status='active',engine_status='ready'),user=dict(user_id='AccountQA'))
        elif host=='kb.weytoken.com' and self.path=='/agent/v1/search' and data==dict(query='如何复位？',library_ids=['manual'],top_k=3):
            self.audit('manual');result=dict(libraries_searched=1,results=[dict(library_id='manual',document_id='doc1',document_name='操作手册',matched_on='content',content='复位请按蓝色按钮',score=.96)])
        elif host=='fixture.invalid' and self.path=='/v1/chat/completions' and data.get('model')=='gpt-6.2-sol':
            user=json.dumps(data['messages'],ensure_ascii=False)
            hits=re.findall(r'NODE-PROBE ([a-f0-9]{16}-(?:before|during|after|rotated|cold))',user)
            label=hits[-1] if hits else 'other'
            self.audit(label if data.get('stream') else 'aux')
            msg=dict(role='assistant',content='已核对 '+label)
            usage=dict(prompt_tokens=5,completion_tokens=3,total_tokens=8)
            head=dict(id='chatcmpl-rc60',model=data['model'],created=1)
            if data.get('stream'):
                packets=[dict(head,object='chat.completion.chunk',choices=[dict(index=0,delta=msg,finish_reason=None)]),dict(head,object='chat.completion.chunk',choices=[dict(index=0,delta={},finish_reason='stop')],usage=usage)]
                return self.reply((''.join('data: '+json.dumps(x)+'\n\n' for x in packets)+'data: [DONE]\n\n').encode(),'text/event-stream')
            result=dict(head,object='chat.completion',choices=[dict(index=0,message=msg,finish_reason='stop')],usage=usage)
        elif host=='fixture.invalid' and self.path=='/v1/embeddings':
            self.audit('embedding');texts=data['input'];result=dict(data=[dict(index=i,embedding=[1.0]+[0.0]*1023) for i in range(len(texts) if isinstance(texts,list) else 1)])
        else:self.audit('unexpected');return self.send_error(403)
        self.reply(json.dumps(result).encode(),'application/json')

if __name__=='__main__':
    server=ThreadingHTTPServer(('0.0.0.0',443),Peer)
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain('/cert','/key')
    server.socket=ctx.wrap_socket(server.socket,server_side=True);server.serve_forever()
