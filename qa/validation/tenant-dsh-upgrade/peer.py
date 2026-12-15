from contextlib import contextmanager
from http.server import HTTPServer,BaseHTTPRequestHandler
from threading import Thread
import json,base64,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tenant-runtime'));import scenario as rt
need=rt.need;enc=rt.encode
@contextmanager
def peer(calls,name,raw):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            calls.append('attempt')
            try:
                n=int(self.headers['Content-Length']);need(self.path=='/v1/chat/completions' and len(calls)==1 and 0<n<=131072,'UNEXPECTED_MODEL');data=self.rfile.read(n);v=json.loads(data);summary=dict(model_matches=v.get('model')=='file-read-pilot',stream=v.get('stream') is True,tool_definitions=len(v.get('tools') or []),functions=len(v.get('functions') or []),question_seen=b'Confirm test file.' in data,file_name_seen=name.encode() in data,raw_seen=raw in data,raw_base64_seen=base64.b64encode(raw) in data);rt.emit('observation',dict(seed_packet=summary));need(summary['model_matches'] and summary['stream'] and summary['question_seen'] and not summary['raw_seen'] and not summary['raw_base64_seen'],'PACKET');body=b''.join(b'data: '+enc(dict(id='file-a08',model='file-read-pilot',object='chat.completion.chunk',choices=[dict(index=0,delta=delta,finish_reason=reason)]))+b'\n\n' for delta,reason in ((dict(role='assistant',content='FILE_OK'),None),({},'stop')))+b'data: [DONE]\n\n';self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body);calls[0]='accepted'
            except Exception:self.send_error(400)
    with HTTPServer(('127.0.0.1',0),Handler) as s:
        th=Thread(target=s.serve_forever,daemon=True);th.start()
        try:yield s.server_port
        finally:s.shutdown();th.join(4);need(not th.is_alive(),'MODEL_STOP')

