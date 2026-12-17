"""Real DSH test: isolated container, only synthetic file data and public tool schemas leave host."""
import sys,os,json,secrets,subprocess,base64,re
from pathlib import Path
ROOT=Path('/') if '--child' in sys.argv else Path(__file__).resolve().parents[3]
MODEL='gpt-6.2-sol'
TASK='请先调用 read 读取 note.txt，再调用 write 创建 result.txt，content 为刚读到的原文。成功后停止调用并回复原文。'

def child():
    sys.path.insert(0,'/app/runtime16')
    from runtime16 import Runtime,config
    from http.server import HTTPServer,BaseHTTPRequestHandler
    import threading
    work=Path('/tmp/job');work.mkdir();value=secrets.token_hex(6);(work/'note.txt').write_text(value)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,format,*args):pass
        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            print(json.dumps(body),flush=True)
            packet=base64.b64decode(input(),validate=True)
            self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers();self.wfile.write(packet)
    with HTTPServer(('127.0.0.1',0),Handler) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        r=Runtime(Path('/tmp/home'),work,config('你是小夏，使用中文回答。','http://127.0.0.1:'+str(server.server_port)+'/v1',MODEL,['tool-fs']),MODEL)
        try:
            answer=r.prompt('de-'+secrets.token_hex(12),TASK)
            calls=[d['name'] for _,kind,d in r.events if kind=='tool/call']
            result=work/'result.txt'
            report=dict(runtime=r.info['name'],calls=calls,errors=sum(bool(d['message'].get('isError')) for _,k,d in r.events if k=='tool/result'),original=(work/'note.txt').read_text()==value,file=result.is_file() and result.read_bytes()==value.encode(),reply=value in answer)
            r.rpc('shutdown',{});print(json.dumps(dict(report=report)),flush=True)
        finally:r.close()

def main():
    sys.path[:0]=[str(ROOT/'demo'),str(ROOT/'qa/spikes/server-model')]
    import live_provider as lp,live_endpoint as ep
    path,key=lp._config(ROOT);assert lp._PIN==MODEL
    cmd=['docker','run','--rm','-i','--network=none','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges','--tmpfs','/tmp:mode=1777,noexec,size=256m','--pids-limit=128','-v',str(Path(__file__).resolve())+':/probe.py:ro','--entrypoint','/usr/bin/python3','weyai-de16-worker:dsh','-B','/probe.py','--child']
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as p:
        try:
            assert p.stdout and p.stdin
            count=0
            for line in p.stdout:
                body=json.loads(line)
                if 'report' in body:
                    result=body['report'];print(result,flush=True)
                    assert p.wait(15)==0 and all(result[k] for k in ('original','file','reply')) and 'read' in result['calls'] and 'write' in result['calls']
                    print('PASS',MODEL,count);return
                assert count<5 and body['model']==MODEL and body['stream']
                tools=[t for t in body['tools'] if t['function']['name'] in ('read','write','edit')]
                assert {'read','write'}<={t['function']['name'] for t in tools}
                messages=[dict(role='user',content=TASK)]
                for row in body['messages']:
                    if row['role']=='assistant' and row.get('tool_calls'):
                        messages.append(dict(role='assistant',content=None,tool_calls=row['tool_calls']))
                    if row['role']=='tool':
                        text=row['content'];assert isinstance(text,str) and len(text)<1600 and '/proc/' not in text and '/data/' not in text
                        messages.append(dict(role='tool',tool_call_id=row['tool_call_id'],content=text.replace('/tmp/job/','')))
                count+=1;print('request',count,'tools',[t['function']['name'] for t in tools],'messages',len(messages),flush=True)
                status,kind,data=ep.send((lp._HOST,443,path,key,MODEL),dict(messages=messages,tools=tools,stream=True,store=False,max_tokens=768,stream_options={'include_usage':True}))
                assert kind=='text/event-stream',kind
                for chunk in data.splitlines():
                    if chunk.startswith(b'data: {'):
                        usage=json.loads(chunk[6:]).get('usage')
                        if usage:print('tokens',usage.get('prompt_tokens'),usage.get('completion_tokens'),flush=True)
                p.stdin.write(base64.b64encode(data)+b'\n');p.stdin.flush()
            raise RuntimeError('DSH_EXIT')
        finally:
            p.stdin.close()
            if p.poll() is None:
                try:p.wait(8)
                except subprocess.TimeoutExpired:p.kill()
if __name__=='__main__':child() if '--child' in sys.argv else main()
