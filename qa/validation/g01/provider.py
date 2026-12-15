"""G-01 offline model peer. A provider per employee; counts are incoming HTTP requests, not planned turns."""
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import secrets
from threading import Thread

HELLO='你好，我是销售。'
TOOL='read_weekly_sales'

def digest(value):
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

@contextmanager
def peer(employee,*,split=False,on_tool_result=None):
    log=[]; pending={}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_): pass
        def do_POST(self):
            entry={'kind':'rejected'}; log.append(entry)
            try:
                assert self.path=='/v1/chat/completions' and self.headers.get('Authorization') in (None,'None') and not self.headers.get('x-api-key')
                n=int(self.headers['Content-Length']);assert 0<n<=131072
                body=json.loads(self.rfile.read(n));m=body['messages'];assert body['stream'] is True and body['model']=='deployment-chat'
                last=m[-1];question=next(x['content'] for x in reversed(m) if x['role']=='user');assert isinstance(question,str)
                if not split and last['role']=='user' and employee=='A-sales' and question=='你好':
                    entry.update(kind='greeting');delta={'content':HELLO};stop='stop'
                elif last['role']=='user' and ((employee=='A-finance' and question.rstrip('。') in ('请核对本周退款','帮我核对本周退款')) or (split and employee=='A-sales' and question.rstrip('。')=='请统计本周销售')):
                    assert not pending and [v['function']['name'] for v in body['tools']]==[TOOL]
                    cid='call_'+secrets.token_hex(12);pending[cid]=question;entry.update(kind='call',id=cid)
                    if split:entry['clause']=question
                    delta={'tool_calls':[dict(index=0,id=cid,type='function',function={'name':TOOL,'arguments':json.dumps({'dataset':'weekly-sales','view':'total'})})]};stop='tool_calls'
                else:
                    assert (split or employee=='A-finance') and last['role']=='tool';cid=last['tool_call_id'];assert pending.pop(cid)==question and m[-2]['tool_calls'][0]['id']==cid
                    result=json.loads(last['content']);answer=f"本周退款{result['refunds']}元。"
                    if split:
                        metric,label=('sales','销售额') if employee=='A-sales' else ('refunds','退款额');answer=f'本周{label}{result[metric]}元。'
                    entry.update(kind='answer',id=cid,result_sha256=digest(result),answer=answer);delta={'content':answer};stop='stop'
                    # Fixture-only barrier after validated tool_call_id + result, before HTTP headers.
                    if on_tool_result is not None:on_tool_result(dict(entry))
                chunks=[dict(id='group',object='chat.completion.chunk',model=body['model'],choices=[dict(index=0,delta=d,finish_reason=r)]) for d,r in ((dict(role='assistant',**delta),None),({},stop))]
                out=b''.join(b'data: '+json.dumps(x).encode()+b'\n\n' for x in chunks)+b'data: [DONE]\n\n';self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(out)));self.end_headers();self.wfile.write(out)
            except Exception: self.send_error(400)
    with HTTPServer(('127.0.0.1',0),Handler) as s:
        t=Thread(target=s.serve_forever,daemon=True);t.start()
        try:yield s.server_port,log
        finally:s.shutdown();t.join(3)
