"""Local test provider: select a tool from the incoming prompt; render only its returned values."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json,re,secrets,threading
QUESTIONS=('你好','汇总本周销售','再按区域拆开');HELLO='你好，我可以帮你查本周销售。';NAME='read_weekly_sales'

def amounts(d):
    assert set(d)=={'sales','refunds','net'} and all(type(v) is int for v in d.values())
    return '销售%d元，退款%d元，净额%d元'%(d['sales'],d['refunds'],d['net'])

def text(view,d):
    if view=='total':return '本周'+amounts(d)+'。'
    assert set(d)=={'华东','华南'};return '；'.join(k+'：'+amounts(d[k]) for k in ('华东','华南'))+'。'

def response(w,log):
    assert w['stream'] and len(w['tools'])==1 and w['tools'][0]['function']['name']==NAME
    m=w['messages'];last=m[-1]
    if last['role']=='tool':
        c=m[-2]['tool_calls'][0];assert c['id']==last['tool_call_id']==log[-1]['id'] and c['function']['name']==NAME
        result=json.loads(last['content']);ans=text(log[-1]['view'],result);log.append(dict(kind='answer',id=c['id'],result=result,answer=ans));return {'content':ans},'stop'
    # Inspect just user/assistant dialogue; ignore system descriptions and the SDK's runtime reminder.
    visible=json.dumps([x for x in m if x['role'] in ('user','assistant') and '<system-reminder>' not in str(x['content'])],ensure_ascii=False)
    if QUESTIONS[2] in visible:
        assert QUESTIONS[0] in visible and HELLO in visible and QUESTIONS[1] in visible and log[-1]['answer'] in visible;view='region'
    elif QUESTIONS[1] in visible:
        assert HELLO in visible and QUESTIONS[0] in visible and len(log)==1;view='total'
    else:
        assert QUESTIONS[0] in visible and not log;log.append(dict(kind='greeting'));return {'content':HELLO},'stop'
    cid='call_'+secrets.token_hex(10);log.append(dict(kind='call',view=view,id=cid));return {'tool_calls':[dict(index=0,id=cid,type='function',function=dict(name=NAME,arguments=json.dumps(dict(dataset='weekly-sales',view=view))))]},'tool_calls'

@contextmanager
def peer():
    log=[];errors=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_POST(self):
            try:
                n=int(self.headers['Content-Length']);assert self.path=='/v1/chat/completions' and 0<n<=131072 and self.headers.get('Authorization') in (None,'None') and not self.headers.get('x-api-key');delta,reason=response(json.loads(self.rfile.read(n)),log)
                stream=b''.join(b'data: '+json.dumps(dict(id='weekly',object='chat.completion.chunk',model='deployment-chat',choices=[dict(index=0,delta=d,finish_reason=r)])).encode()+b'\n\n' for d,r in ((dict(role='assistant',**delta),None),({},reason)))+b'data: [DONE]\n\n';self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(stream)));self.end_headers();self.wfile.write(stream)
            except Exception as e:
                errors.append(type(e).__name__);self.send_error(400)
    with HTTPServer(('127.0.0.1',0),Handler) as server:
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        try:yield server.server_port,log,errors
        finally:server.shutdown();t.join(3)
