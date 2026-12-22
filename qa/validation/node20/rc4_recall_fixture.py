"""Bounded beta.3 fixture. Only the random token in an actual memory block may answer the follow-up."""
import sys,re,json,threading
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
from model_fixture import Fixture,ThreadingHTTPServer

class Recall(Fixture):
    def do_POST(self):
        size=int(self.headers.get('Content-Length','0'))
        if not 0<size<=4194304:return self.send_error(400)
        if self.path=='/v1/embeddings':return super().do_POST()
        if self.path!='/v1/chat/completions':return self.send_error(404)
        req=json.loads(self.rfile.read(size));messages=req['messages'];assert req['stream']
        serialized=[json.dumps(m,ensure_ascii=False) for m in messages]
        if 'DE51-HOLD-REPLY' in serialized[-1] and not Path('/tmp/qa51-active').exists():
            Path('/tmp/qa51-active').touch();threading.Event().wait(12)
        hits=[s for s in serialized if re.search('HT[A-F0-9]{12}',s)]
        recall=len(hits)==1 and 'memos_context' in hits[0] and not re.search('HT[A-F0-9]{12}',serialized[-1])
        if recall:answer=re.findall('HT[A-F0-9]{12}',hits[0])[0]
        elif '请只回复代号' in serialized[-1] and hits:
            # Same SDK conversation can retain the earlier user message too.
            answer=re.findall('HT[A-F0-9]{12}',hits[0])[0]
        elif len(hits)==1 and '请记住' in hits[0]:answer='已记录'
        else:answer='未读取到记忆'
        with open('/tmp/qa-calls','a') as f:print('recall' if recall else 'seed' if answer=='已记录' else 'missing',file=f)
        common=dict(id='chatcmpl-memory',model=req['model'],object='chat.completion.chunk',created=1)
        packets=[dict(common,choices=[dict(index=0,delta=dict(role='assistant',content=answer),finish_reason=None)]),dict(common,choices=[dict(index=0,delta={},finish_reason='stop')],usage=dict(prompt_tokens=5,completion_tokens=3,total_tokens=8))]
        self.reply((''.join('data: '+json.dumps(p)+'\n\n' for p in packets)+'data: [DONE]\n\n').encode(),'text/event-stream')

if __name__=='__main__':ThreadingHTTPServer(('0.0.0.0',11434),Recall).serve_forever()